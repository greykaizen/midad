"""MIDAD Pack Compiler: compiles Ayah (MAR1+MAG1+MAS1) and Mushaf (MAP1+MAG1) packs."""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

import uharfbuzz as hb

from .codec_writer import (
    MagCutLigature,
    MagGlyphEntry,
    MapGlyphPlacement,
    MapLine,
    MapLine2,
    MapMarginalia,
    MapWord,
    MapWord2,
    MarAyahEntry,
    MarAyahEntry2,
    MarGlyphStep,
    MarUniqueWord,
    MarUniqueWord2,
    compute_commands_bbox,
    encode_mag1,
    encode_map1,
    encode_map2,
    encode_mar1,
    encode_mar2,
    encode_mas1,
)
from .font_catalog import ASSETS_DIR, FONTS_BY_ID, KHUSHU_QURAN_CORE_DB, REPO_ROOT, FontSpec
from .ligature_cutter import split_ligature_commands
from .qvp_reader import decode_qvp
from .skyline_solver import (
    compile_qvo2_pack,
    compute_line_16slice_skyline,
    compute_optical_protrusion_fu,
    extract_page_marginalia,
    repair_line_word_positions,
)
from .v2_packer import (
    compile_shared_script_tables,
    compute_word_elasticity,
    convert_glyphs_to_mag2,
)

def _load_nav_ranges() -> list[tuple[str, int, int, int]]:
    if not KHUSHU_QURAN_CORE_DB.exists():
        return []
    qdb = sqlite3.connect(KHUSHU_QURAN_CORE_DB)
    try:
        return [
            (str(k), int(u), int(sq or 0), int(aid))
            for k, u, sq, aid in qdb.execute(
                "SELECT kind, unit_no, sub_quarter, start_ayah_id FROM quran_navigation_ranges"
            )
        ]
    except Exception:
        return []
    finally:
        qdb.close()

TOKEN_TYPE_CODE = {
    "word": 0,
    "ayah_marker": 1,
    "waqf_sign": 2,
    "sajdah": 3,
    "rub_el_hizb": 4,
}

LINE_TYPE_CODE = {
    "ayah": 0,
    "surah_name": 1,
    "basmallah": 2,
}


def _is_base_letter(ch: str) -> bool:
    o = ord(ch)
    return (0x0621 <= o <= 0x064A) or o in (0x0671, 0x06CC, 0x06A9, 0x06BE)


def _make_draw_funcs() -> hb.DrawFuncs:
    pen = hb.DrawFuncs()
    # Convert font-space Y-up directly to screen/page Y-down (-y)
    pen.set_move_to_func(lambda x, y, c: c.append(("M", float(x), -float(y))))
    pen.set_line_to_func(lambda x, y, c: c.append(("L", float(x), -float(y))))
    pen.set_quadratic_to_func(lambda cx, cy, x, y, c: c.append(("Q", float(cx), -float(cy), float(x), -float(y))))
    pen.set_cubic_to_func(
        lambda c1x, c1y, c2x, c2y, x, y, c: c.append(
            ("C", float(c1x), -float(c1y), float(c2x), -float(c2y), float(x), -float(y))
        )
    )
    pen.set_close_path_func(lambda c: c.append(("Z",)))
    return pen


class GlyphPool:
    """Deduplicates (native_gid, variant_tag) outlines across a pack."""

    def __init__(self, hb_font: hb.Font, tilt_deg: float = 0.0) -> None:
        self.hb_font = hb_font
        self.upem = float(hb_font.face.upem)
        self.pen = _make_draw_funcs()
        self.tilt_deg = tilt_deg
        self.index_by_key: dict[tuple[int, int], int] = {}
        self.entries: list[MagGlyphEntry] = []
        self.cut_index_by_key: dict[tuple[int, int], MagCutLigature] = {}
        self.cut_list: list[MagCutLigature] = []
        self._current_variant = 100

    def set_variant(self, sclx: int) -> None:
        if sclx != self._current_variant:
            self._current_variant = sclx
            if sclx != 100:
                self.hb_font.set_variations({"SCLX": float(sclx)})
            else:
                try:
                    self.hb_font.set_variations({"SCLX": 100.0})
                except Exception:
                    pass

    def intern(self, gid: int, variant_tag: int = 100) -> int:
        key = (gid, variant_tag)
        existing = self.index_by_key.get(key)
        if existing is not None:
            return existing
        cmds: list[tuple] = []
        self.hb_font.draw_glyph(gid, self.pen, cmds)
        bb = compute_commands_bbox(cmds)
        idx = len(self.entries)
        self.entries.append(MagGlyphEntry(gid, variant_tag, cmds, bb))
        self.index_by_key[key] = idx
        return idx

    def intern_commands(self, native_gid: int, variant_tag: int, cmds: list[tuple]) -> int:
        key = (native_gid, variant_tag)
        existing = self.index_by_key.get(key)
        if existing is not None:
            return existing
        bb = compute_commands_bbox(cmds)
        idx = len(self.entries)
        self.entries.append(MagGlyphEntry(native_gid, variant_tag, cmds, bb))
        self.index_by_key[key] = idx
        return idx

    def intern_entry_scaled(self, base_idx: int, scale_x: float) -> tuple[int, float]:
        if abs(scale_x - 1.0) < 0.005:
            return base_idx, 1.0
        base_entry = self.entries[base_idx]
        if base_entry.variant_tag >= 2000:
            return base_idx, scale_x
        sx_pct = max(30, min(99, int(round(scale_x * 100.0))))
        # Pack (sclx_variant, sx_pct) inside uint16 (< 65535): max = 10000 + 195*100 + 99 = 29599
        vtag = 10000 + ((base_entry.variant_tag % 200) * 100) + sx_pct
        key = (base_entry.native_gid, vtag)
        sx = sx_pct / 100.0
        existing = self.index_by_key.get(key)
        if existing is not None:
            return existing, sx
        scaled_cmds = _transform_cmds(base_entry.commands, sx, 0.0, 0.0, 1.0, 0.0, 0.0)
        return self.intern_commands(base_entry.native_gid, vtag, scaled_cmds), sx

    def intern_uniform_scaled(self, gid: int, scale_xy: float) -> int:
        vtag = 2000 + int(round(scale_xy * 1000))
        key = (gid, vtag)
        existing = self.index_by_key.get(key)
        if existing is not None:
            return existing
        base_idx = self.intern(gid, 100)
        s = (vtag - 2000) / 1000.0
        scaled_cmds = _transform_cmds(self.entries[base_idx].commands, s, 0.0, 0.0, s, 0.0, 0.0)
        return self.intern_commands(gid, vtag, scaled_cmds)

    def ensure_cut(self, glyph_idx: int, letter_count: int) -> None:
        if letter_count <= 1:
            return
        key = (glyph_idx, letter_count)
        if key in self.cut_index_by_key:
            return
        entry = self.entries[glyph_idx]
        if not entry.commands:
            return
        pieces = split_ligature_commands(entry.commands, letter_count, tilt_deg=self.tilt_deg)
        if len(pieces) > 1:
            cl = MagCutLigature(glyph_idx, [p.commands for p in pieces])
            self.cut_index_by_key[key] = cl
            self.cut_list.append(cl)


AYAH_MARKER_U06DD_LTR_FONTS = frozenset(
    {
        "dk_madina_v2",
        "dk_old_madina",
        "amiri_quran",
        "amiri_quran_colored",
        "scheherazade_clean",
        "noto_naskh_clean",
        "noto_nastaliq_clean",
        "al_qalam_taj",
    }
)
NATIVE_ROSETTE_FONTS = frozenset(
    {
        "uthmani_hafs",
        "uthmani_hafs_v18",
        "kfgqpc_nastaleeq",
        "lpmq_indonesia",
        "kfgqpc_warsh",
        "kfgqpc_qaloon",
        "kfgqpc_douri",
        "kfgqpc_shuba",
    }
)
_ARABIC_TO_EXT_INDIC = str.maketrans("٠١٢٣٤٥٦٧٨٩0123456789", "۰۱۲۳۴۵۶۷۸۹۰۱۲۳۴۵۶۷۸۹")
_WESTERN_TO_ARABIC_INDIC = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
_EMPTY_ROSETTE_CACHE: dict[str, tuple[float, list[tuple]]] = {}


def _prepare_shape_input(text: str, token_type: str, font_id: str) -> tuple[str, str | None, bool]:
    """Return (shaped_text, forced_direction_or_None, allow_ligature_cut)."""
    cleaned = text.replace("\u200b", "").replace("\ufeff", "")
    if token_type != "ayah_marker":
        if font_id == "me_quran":
            return cleaned.replace("\u065e", "\u064c"), None, (token_type == "word")
        if font_id == "lpmq_indonesia":
            return cleaned.replace("\u065e", "\u064c").replace("\u06e1", "\u0652"), None, (token_type == "word")
        return cleaned, None, (token_type == "word")
    digits = cleaned.replace("\u06dd", "").strip()
    if not digits:
        return cleaned, None, False
    if font_id in ("indopak_nastaleeq", "al_qalam_taj"):
        return "\u06dd" + digits.translate(_ARABIC_TO_EXT_INDIC), "ltr", False
    if font_id == "dk_indopak":
        return (cleaned if cleaned.startswith("\u06dd") else "\u06dd" + digits), None, False
    if font_id in AYAH_MARKER_U06DD_LTR_FONTS:
        return "\u06dd" + digits, "ltr", False
    if font_id in NATIVE_ROSETTE_FONTS:
        return digits, None, False
    return digits, "ltr", False


def _shape_indopak_multi_rosette(
    hb_font: hb.Font,
    pool: GlyphPool,
    digits: str,
    variant_tag: int,
) -> tuple[float, tuple[float, float, float, float], list[MarGlyphStep]] | None:
    """Synthesize centered uni06DD + scaled Urdu digits for indopak_nastaleeq >=2-digit ayah markers.
    QUL's indopak-nastaleeq v4.2.1 TTF left multi-digit rosette glyphs (glyph739/740) empty!
    """
    rosette_gid = hb_font.get_nominal_glyph(0x06DD)
    if not rosette_gid:
        return None
    r_idx = pool.intern(rosette_gid, variant_tag)
    r_adv = float(hb_font.get_glyph_h_advance(rosette_gid))
    r_bb = pool.entries[r_idx].bbox

    urdu = digits.translate(_ARABIC_TO_EXT_INDIC)
    dbuf = hb.Buffer()
    dbuf.add_str(urdu)
    dbuf.direction = "ltr"
    dbuf.script = "arab"
    dbuf.language = "ar"
    hb.shape(hb_font, dbuf)
    d_infos = dbuf.glyph_infos or ()
    d_poss = dbuf.glyph_positions or ()
    if not d_infos:
        return None

    scale_xy = 0.62 if len(urdu) == 2 else 0.46
    raw_adv = sum(float(p.x_advance) for p in d_poss)
    scaled_tot_w = raw_adv * scale_xy

    # Inside uni06DD (x in [77..1321], interior circle center around x=699, y_up=285)
    cx = 699.0
    cy_up = 285.0
    start_x = cx - 0.5 * scaled_tot_w

    steps = [
        MarGlyphStep(
            glyph_idx=r_idx,
            x_advance=r_adv,
            x_offset=0.0,
            y_offset=0.0,
            char_start=0,
            char_end=len(digits),
            flags=0,
            cluster_letter_count=1,
        )
    ]

    cur_dx = 0.0
    for dinfo, dpos in zip(d_infos, d_poss):
        dg_idx = pool.intern_uniform_scaled(dinfo.codepoint, scale_xy)
        dgb = pool.entries[dg_idx].bbox
        # Y center of scaled digit in font-Y-up space (-Y_down)
        d_cy_up = -0.5 * (dgb[1] + dgb[3]) if dgb[3] > dgb[1] else 0.0
        xo = (start_x + cur_dx + float(dpos.x_offset) * scale_xy) - r_adv
        yo = cy_up - d_cy_up + float(dpos.y_offset) * scale_xy
        steps.append(
            MarGlyphStep(
                glyph_idx=dg_idx,
                x_advance=0.0,
                x_offset=xo,
                y_offset=yo,
                char_start=min(dinfo.cluster, len(digits) - 1),
                char_end=min(dinfo.cluster + 1, len(digits)),
                flags=0,
                cluster_letter_count=1,
            )
        )
        cur_dx += float(dpos.x_advance) * scale_xy

    return r_adv, r_bb, steps


def _shape_kfgqpc_taha_rosette(
    hb_font: hb.Font,
    pool: GlyphPool,
    digits: str,
    variant_tag: int,
    use_ext_indic: bool = False,
) -> tuple[float, tuple[float, float, float, float], list[MarGlyphStep]] | None:
    """Borrow circular uni06DD frame from UthmanicHafs1Ver18 (UPEM 2048) and center Taha Arabic digits inside it."""
    if "v18" not in _EMPTY_ROSETTE_CACHE:
        v18_path = FONTS_BY_ID["uthmani_hafs_v18"].resolved_path()
        if not v18_path.exists():
            return None
        vf = hb.Font(hb.Face(hb.Blob.from_file_path(str(v18_path))))
        rgid = vf.get_nominal_glyph(0x06DD)
        if not rgid:
            return None
        rcmds: list[tuple] = []
        vf.draw_glyph(rgid, _make_draw_funcs(), rcmds)
        _EMPTY_ROSETTE_CACHE["v18"] = (float(vf.get_glyph_h_advance(rgid)), rcmds)
    r_adv, r_cmds = _EMPTY_ROSETTE_CACHE["v18"]
    upem_scale = pool.upem / 2048.0
    if abs(upem_scale - 1.0) > 1e-3:
        r_adv = r_adv * upem_scale
        r_cmds = _transform_cmds(r_cmds, upem_scale, 0.0, 0.0, upem_scale, 0.0, 0.0)
    r_idx = pool.intern_commands(990600, variant_tag, r_cmds)
    r_bb = pool.entries[r_idx].bbox

    ar_digits = digits.translate(_ARABIC_TO_EXT_INDIC if use_ext_indic else _WESTERN_TO_ARABIC_INDIC)
    dbuf = hb.Buffer()
    dbuf.add_str(ar_digits)
    dbuf.direction = "ltr"
    dbuf.script = "arab"
    dbuf.language = "ar"
    hb.shape(hb_font, dbuf)
    d_infos = dbuf.glyph_infos or ()
    d_poss = dbuf.glyph_positions or ()
    if not d_infos:
        return None

    scale_xy = 0.56 if len(ar_digits) == 1 else (0.46 if len(ar_digits) == 2 else 0.36)
    raw_adv = sum(float(p.x_advance) for p in d_poss)
    scaled_tot_w = raw_adv * scale_xy
    cx = 0.5 * (r_bb[0] + r_bb[2])
    cy_up = -0.5 * (r_bb[1] + r_bb[3])
    start_x = cx - 0.5 * scaled_tot_w

    steps = [
        MarGlyphStep(
            glyph_idx=r_idx,
            x_advance=r_adv,
            x_offset=0.0,
            y_offset=0.0,
            char_start=0,
            char_end=len(digits),
            flags=0,
            cluster_letter_count=1,
        )
    ]
    cur_dx = 0.0
    for dinfo, dpos in zip(d_infos, d_poss):
        dg_idx = pool.intern_uniform_scaled(dinfo.codepoint, scale_xy)
        dgb = pool.entries[dg_idx].bbox
        d_cy_up = -0.5 * (dgb[1] + dgb[3]) if dgb[3] > dgb[1] else 0.0
        xo = (start_x + cur_dx + float(dpos.x_offset) * scale_xy) - r_adv
        yo = cy_up - d_cy_up + float(dpos.y_offset) * scale_xy
        steps.append(
            MarGlyphStep(
                glyph_idx=dg_idx,
                x_advance=0.0,
                x_offset=xo,
                y_offset=yo,
                char_start=min(dinfo.cluster, len(digits) - 1),
                char_end=min(dinfo.cluster + 1, len(digits)),
                flags=0,
                cluster_letter_count=1,
            )
        )
        cur_dx += float(dpos.x_advance) * scale_xy
    return r_adv, r_bb, steps


def _load_colr_info(font_path: Path) -> tuple | None:
    from fontTools.ttLib import TTFont

    tt = TTFont(font_path)
    if "COLR" not in tt or "CPAL" not in tt:
        return None
    colr_tbl = tt["COLR"]
    if not hasattr(colr_tbl, "ColorLayers"):
        return None
    palettes = tt["CPAL"].palettes
    return tt, colr_tbl.ColorLayers, (palettes[0] if palettes else [])


def _borrow_v18_glyph(cp: int, target_upem: float, cache_key: str) -> tuple[float, list[tuple]]:
    if cache_key not in _EMPTY_ROSETTE_CACHE:
        v18_path = FONTS_BY_ID["uthmani_hafs_v18"].resolved_path()
        if not v18_path.exists():
            return 0.0, []
        vf = hb.Font(hb.Face(hb.Blob.from_file_path(str(v18_path))))
        ogid = vf.get_nominal_glyph(cp)
        if not ogid:
            return 0.0, []
        ocmds: list[tuple] = []
        vf.draw_glyph(ogid, _make_draw_funcs(), ocmds)
        _EMPTY_ROSETTE_CACHE[cache_key] = (float(vf.get_glyph_h_advance(ogid)), ocmds)
    adv, cmds = _EMPTY_ROSETTE_CACHE[cache_key]
    s = target_upem / 2048.0
    if abs(s - 1.0) > 1e-3:
        return adv * s, _transform_cmds(cmds, s, 0.0, 0.0, s, 0.0, 0.0)
    return adv, cmds


def _shape_word_steps(
    hb_font: hb.Font,
    pool: GlyphPool,
    text: str,
    variant_tag: int = 100,
    allow_ligature_cut: bool = True,
    token_type: str = "word",
    font_id: str = "",
    colr_info: tuple | None = None,
) -> tuple[float, tuple[float, float, float, float], list[MarGlyphStep]]:
    if font_id == "indopak_nastaleeq" and token_type == "ayah_marker":
        clean_digits = text.replace("\u06dd", "").strip()
        if len(clean_digits) >= 2:
            fixed = _shape_indopak_multi_rosette(hb_font, pool, clean_digits, variant_tag)
            if fixed is not None:
                return fixed
    if font_id in ("kfgqpc_uthman_taha", "pdms_saleem", "noor_e_huda") and token_type == "ayah_marker":
        clean_digits = text.replace("\u06dd", "").strip()
        if clean_digits:
            fixed = _shape_kfgqpc_taha_rosette(
                hb_font, pool, clean_digits, variant_tag, use_ext_indic=(font_id in ("pdms_saleem", "noor_e_huda"))
            )
            if fixed is not None:
                return fixed

    shaped_text, forced_dir, allow_cut = _prepare_shape_input(text, token_type, font_id)
    if not allow_ligature_cut:
        allow_cut = False
    orig_idx_map: list[int] | None = None
    if token_type != "ayah_marker":
        orig_idx_map = [i_ch for i_ch, ch in enumerate(text) if ch not in ("\u200b", "\ufeff")]
        orig_idx_map.append(len(text))

    buf = hb.Buffer()
    buf.add_str(shaped_text)
    if forced_dir is not None:
        buf.direction = forced_dir
        buf.script = "arab"
        buf.language = "ar"
    else:
        buf.guess_segment_properties()
    hb.shape(hb_font, buf)

    infos = buf.glyph_infos or ()
    poss = buf.glyph_positions or ()
    distinct_clusters = sorted({i.cluster for i in infos})
    cluster_end_map: dict[int, int] = {}
    for idx, c in enumerate(distinct_clusters):
        cluster_end_map[c] = distinct_clusters[idx + 1] if idx + 1 < len(distinct_clusters) else len(shaped_text)

    steps: list[MarGlyphStep] = []
    pen_x = 0.0
    min_x, min_y = float("inf"), float("inf")
    max_x, max_y = float("-inf"), float("-inf")

    for info, pos in zip(infos, poss):
        gid = info.codepoint
        cs = info.cluster
        ce = cluster_end_map.get(cs, len(shaped_text))
        cluster_slice = shaped_text[cs:ce]
        if orig_idx_map is not None and cs < len(orig_idx_map) and ce < len(orig_idx_map):
            orig_cs = orig_idx_map[cs]
            orig_ce = orig_idx_map[ce]
        else:
            orig_cs = min(cs, len(text))
            orig_ce = min(ce, len(text))
        x_adv = float(pos.x_advance)

        # LPMQ Isep Misbah lacks U+0671 (Alef Wasla); borrow cleanly scaled glyph from v18
        if font_id == "lpmq_indonesia" and gid == 0 and "\u0671" in cluster_slice:
            o_adv, o_cmds = _borrow_v18_glyph(0x0671, pool.upem, "v18_0671")
            if o_cmds:
                g_idx = pool.intern_commands(990671, variant_tag, o_cmds)
                g_entry = pool.entries[g_idx]
                if x_adv <= 0.0:
                    x_adv = o_adv
                base_letters = sum(1 for ch in cluster_slice if _is_base_letter(ch))
                gx = pen_x + float(pos.x_offset)
                gy = -float(pos.y_offset)
                gb = g_entry.bbox
                if gb[2] > gb[0] and gb[3] > gb[1]:
                    min_x, min_y = min(min_x, gx + gb[0]), min(min_y, gy + gb[1])
                    max_x, max_y = max(max_x, gx + gb[2]), max(max_y, gy + gb[3])
                steps.append(
                    MarGlyphStep(
                        glyph_idx=g_idx,
                        x_advance=x_adv,
                        x_offset=float(pos.x_offset),
                        y_offset=float(pos.y_offset),
                        char_start=orig_cs,
                        char_end=orig_ce,
                        flags=0,
                        cluster_letter_count=max(1, base_letters),
                    )
                )
                pen_x += x_adv
                continue

        # COLR layer expansion (e.g. Amiri Quran Colored) preserving per-layer CPAL color rule IDs
        if colr_info is not None and gid != 0:
            tt_f, colr_layers, cpal_pal = colr_info
            gname = tt_f.getGlyphName(gid)
            layers = colr_layers.get(gname)
            if layers:
                base_letters = sum(1 for ch in cluster_slice if _is_base_letter(ch))
                is_mark = base_letters == 0 and x_adv == 0 and token_type != "ayah_marker"
                for li, lay in enumerate(layers):
                    lgid = tt_f.getGlyphID(lay.name)
                    lg_idx = pool.intern(lgid, variant_tag)
                    lg_entry = pool.entries[lg_idx]
                    if lay.colorID == 0xFFFF or lay.colorID >= len(cpal_pal):
                        rid = 0
                    else:
                        c = cpal_pal[lay.colorID]
                        rid = _cpal_rgb_to_rule(c.red, c.green, c.blue, is_marker=(token_type == "ayah_marker"))
                    lxa = x_adv if li == len(layers) - 1 else 0.0
                    gx = pen_x + float(pos.x_offset)
                    gy = -float(pos.y_offset)
                    gb = lg_entry.bbox
                    if gb[2] > gb[0] and gb[3] > gb[1]:
                        min_x, min_y = min(min_x, gx + gb[0]), min(min_y, gy + gb[1])
                        max_x, max_y = max(max_x, gx + gb[2]), max(max_y, gy + gb[3])
                    lflags = (1 if is_mark else 0) | ((rid & 0x0F) << 4)
                    steps.append(
                        MarGlyphStep(
                            glyph_idx=lg_idx,
                            x_advance=lxa,
                            x_offset=float(pos.x_offset),
                            y_offset=float(pos.y_offset),
                            char_start=orig_cs,
                            char_end=orig_ce,
                            flags=lflags,
                            cluster_letter_count=max(1, base_letters),
                        )
                    )
                pen_x += x_adv
                continue

        g_idx = pool.intern(gid, variant_tag)
        g_entry = pool.entries[g_idx]
        if font_id == "lpmq_indonesia" and not g_entry.commands:
            for ch_m, (cp_m, pseudo_m, shift_y_ratio) in (
                ("\u06e5", (0x06E5, 990605, 0.0)),
                ("\u06e6", (0x06E6, 990606, 0.0)),
                ("\u06ed", (0x06ED, 990613, -0.58)),
            ):
                if ch_m not in cluster_slice:
                    continue
                o_adv, o_cmds = _borrow_v18_glyph(cp_m, pool.upem, f"v18_{cp_m:04x}")
                if o_cmds:
                    if shift_y_ratio != 0.0:
                        dy_shift = shift_y_ratio * pool.upem
                        o_cmds = [
                            (cmd[0], *(v + dy_shift if idx_p % 2 == 1 else v for idx_p, v in enumerate(cmd[1:])))
                            if len(cmd) > 1
                            else cmd
                            for cmd in o_cmds
                        ]
                    g_idx = pool.intern_commands(pseudo_m, variant_tag, o_cmds)
                    g_entry = pool.entries[g_idx]
                    if x_adv <= 0.0 and ch_m in ("\u06e5", "\u06e6"):
                        x_adv = o_adv
                break
        if font_id == "kfgqpc_uthman_taha" and not g_entry.commands:
            for ch_mark, (cp_mark, pseudo_gid) in (("\u06de", (0x06DE, 990601)), ("\u06e9", (0x06E9, 990602))):
                if ch_mark not in cluster_slice:
                    continue
                cache_k = f"v18_{cp_mark:04x}"
                if cache_k not in _EMPTY_ROSETTE_CACHE:
                    v18_path = FONTS_BY_ID["uthmani_hafs_v18"].resolved_path()
                    if v18_path.exists():
                        vf = hb.Font(hb.Face(hb.Blob.from_file_path(str(v18_path))))
                        ogid = vf.get_nominal_glyph(cp_mark)
                        if ogid:
                            ocmds: list[tuple] = []
                            vf.draw_glyph(ogid, _make_draw_funcs(), ocmds)
                            _EMPTY_ROSETTE_CACHE[cache_k] = (float(vf.get_glyph_h_advance(ogid)), ocmds)
                if cache_k in _EMPTY_ROSETTE_CACHE:
                    o_adv, o_cmds = _EMPTY_ROSETTE_CACHE[cache_k]
                    g_idx = pool.intern_commands(pseudo_gid, variant_tag, o_cmds)
                    g_entry = pool.entries[g_idx]
                    if x_adv <= 0.0:
                        x_adv = o_adv
                break
        base_letters = sum(1 for ch in cluster_slice if _is_base_letter(ch))
        is_mark = base_letters == 0 and x_adv == 0 and token_type != "ayah_marker"
        is_lig = allow_cut and base_letters > 1

        if is_lig:
            pool.ensure_cut(g_idx, base_letters)

        gx = pen_x + float(pos.x_offset)
        gy = -float(pos.y_offset)
        gb = g_entry.bbox
        if gb[2] > gb[0] and gb[3] > gb[1]:
            min_x = min(min_x, gx + gb[0])
            min_y = min(min_y, gy + gb[1])
            max_x = max(max_x, gx + gb[2])
            max_y = max(max_y, gy + gb[3])

        flags = (1 if is_mark else 0) | (2 if is_lig else 0)
        steps.append(
            MarGlyphStep(
                glyph_idx=g_idx,
                x_advance=x_adv,
                x_offset=float(pos.x_offset),
                y_offset=float(pos.y_offset),
                char_start=orig_cs,
                char_end=orig_ce,
                flags=flags,
                cluster_letter_count=max(1, base_letters),
            )
        )
        pen_x += x_adv

    if min_x == float("inf"):
        tight = (0.0, 0.0, pen_x, 0.0)
    else:
        tight = (min_x, min_y, max_x, max_y)
    return pen_x, tight, steps


def compile_ayah_pack(font_id: str, out_dir: Path | None = None) -> dict:
    """Compile Ayah mode pack (glyphs.midad, runs.midad, spans.midad, meta.json) for one font."""
    spec: FontSpec = FONTS_BY_ID[font_id]
    if out_dir is None:
        out_dir = REPO_ROOT / "packs" / "ayah" / font_id
    out_dir.mkdir(parents=True, exist_ok=True)

    db = sqlite3.connect(ASSETS_DIR / "s0_canonical.db")
    script_row = db.execute(
        "SELECT display_name, word_count, text_sha256 FROM scripts WHERE script_code=?",
        (spec.script_code,),
    ).fetchone()
    if not script_row:
        raise RuntimeError(f"Script {spec.script_code} missing from s0_canonical.db")
    script_name, word_count, text_sha256 = script_row

    blob = hb.Blob.from_file_path(str(spec.resolved_path()))
    face = hb.Face(blob)
    hb_font = hb.Font(face)
    upem = float(face.upem)
    extents = hb_font.get_font_extents("rtl")
    ascender = float(extents.ascender)
    descender = float(extents.descender)

    tilt = 35.0 if spec.tradition == "indopak" else 0.0
    pool = GlyphPool(hb_font, tilt_deg=tilt)
    colr_info = _load_colr_info(spec.resolved_path()) if spec.supports_tajweed else None
    quant = 10  # 0.1 font-unit resolution

    # Deduplicate words by exact string & preserve Waqf codes
    rows = db.execute(
        "SELECT surah_no, ayah_no, word_index, token_type, text, COALESCE(waqf_code, 0) "
        "FROM words WHERE script_code=? ORDER BY ayah_id, word_index",
        (spec.script_code,),
    ).fetchall()

    unique_idx_by_key: dict[tuple[str, str], int] = {}
    unique_words2: list[MarUniqueWord2] = []
    glyph_hints: dict[int, tuple[str, bool]] = {}
    ayah_map2: dict[tuple[int, int], list[tuple[int, int, int]]] = {}

    for surah_no, ayah_no, _wi, ttype_str, text, waqf_code in rows:
        key = (ttype_str, text)
        u_idx = unique_idx_by_key.get(key)
        if u_idx is None:
            adv, tight, steps = _shape_word_steps(
                hb_font, pool, text, token_type=ttype_str, font_id=font_id, colr_info=colr_info
            )
            for st in steps:
                glyph_hints.setdefault(st.glyph_idx, (ttype_str, (st.flags & 1) != 0))
            u_idx = len(unique_words2)
            unique_words2.append(
                MarUniqueWord2(
                    text=text,
                    advance=adv,
                    tight_box=tight,
                    steps=steps,
                    elasticity=compute_word_elasticity(text) if ttype_str == "word" else 0,
                )
            )
            unique_idx_by_key[key] = u_idx
        tcode = TOKEN_TYPE_CODE.get(ttype_str, 0)
        ayah_map2.setdefault((surah_no, ayah_no), []).append((u_idx, tcode, int(waqf_code)))

    ayahs2 = [MarAyahEntry2(s, a, toks) for (s, a), toks in sorted(ayah_map2.items())]

    atoms, glyphs2, _cuts2, mag_bytes = convert_glyphs_to_mag2(
        pool.entries,
        pool.cut_list,
        quant=quant,
        upem=upem,
        ascender=ascender,
        descender=descender,
        hb_font=hb_font,
        has_sclx_axis=(font_id == "dk_madina_v2"),
        glyph_token_hints=glyph_hints,
        compress=True,
    )
    mar_bytes = encode_mar2(
        quant,
        font_id,
        spec.script_code,
        text_sha256,
        unique_words2,
        ayahs2,
        use_shared_strings=False,
        has_elasticity=True,
        compress=True,
    )

    (out_dir / "glyphs.midad").write_bytes(mag_bytes)
    (out_dir / "runs.midad").write_bytes(mar_bytes)

    # Spans (Tajweed) if supported
    span_rows = db.execute(
        "SELECT word_key, char_start, char_end, rule_id FROM tajweed_spans WHERE script_code=?",
        (spec.script_code,),
    ).fetchall()
    span_groups_map: dict[tuple[int, int, int], list[tuple[int, int, int]]] = {}
    for wk, cs, ce, rid in span_rows:
        s_s, a_s, w_s = wk.split(":")
        span_groups_map.setdefault((int(s_s), int(a_s), int(w_s)), []).append((cs, ce, rid))
    span_groups = [(s, a, wp, sp) for (s, a, wp), sp in sorted(span_groups_map.items())]
    mas_bytes = encode_mas1(spec.script_code, text_sha256, span_groups)
    (out_dir / "spans.midad").write_bytes(mas_bytes)

    sclx_cnt = sum(1 for g in glyphs2 if g.sclx_deltas is not None)
    meta = {
        "format": "MIDAD2",
        "kind": "ayah",
        "fontId": font_id,
        "displayName": spec.display_name,
        "tradition": spec.tradition,
        "scriptCode": spec.script_code,
        "scriptName": script_name,
        "licenseId": spec.license_id,
        "riwayah": spec.riwayah,
        "redistributable": spec.redistributable,
        "scaleMultiplier": spec.scale_multiplier,
        "lineHeightMultiplier": spec.line_height_multiplier,
        "supportsTajweed": spec.supports_tajweed and (len(span_groups) > 0 or colr_info is not None),
        "unitsPerEm": upem,
        "ascender": ascender,
        "descender": descender,
        "uniqueWordCount": len(unique_words2),
        "uniqueGlyphCount": len(pool.entries),
        "atomCount": len(atoms),
        "sclxMorphCount": sclx_cnt,
        "cutLigatureCount": len(pool.cut_list),
        "tajweedGroupCount": len(span_groups),
        "textSha256": text_sha256,
        "sizes": {
            "glyphsBytes": len(mag_bytes),
            "runsBytes": len(mar_bytes),
            "spansBytes": len(mas_bytes),
        },
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    db.close()
    return meta


def _measure_word_advances_at_sclx(
    hb_font: hb.Font,
    words: list[tuple[str, str]],
    sclx: float,
    font_id: str,
) -> tuple[float, list[float]]:
    hb_font.set_variations({"SCLX": sclx})
    advs: list[float] = []
    for tt, w in words:
        shaped_text, forced_dir, _ = _prepare_shape_input(w, tt, font_id)
        buf = hb.Buffer()
        buf.add_str(shaped_text)
        if forced_dir is not None:
            buf.direction = forced_dir
            buf.script = "arab"
            buf.language = "ar"
        else:
            buf.guess_segment_properties()
        hb.shape(hb_font, buf)
        advs.append(float(sum(p.x_advance for p in buf.glyph_positions)))
    return sum(advs), advs


def compile_mushaf_pack(
    edition_id: str,
    mushaf_code: str,
    font_id: str,
    page_range: range | None = None,
    out_dir: Path | None = None,
) -> dict:
    """Compile a Mushaf Pack (glyphs.midad + pages/pNNN.mpage + spans.midad + meta.json)."""
    spec: FontSpec = FONTS_BY_ID[font_id]
    if out_dir is None:
        out_dir = REPO_ROOT / "packs" / "mushaf" / edition_id
    pages_dir = out_dir / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)

    db = sqlite3.connect(ASSETS_DIR / "s0_canonical.db")
    text_sha256 = db.execute(
        "SELECT text_sha256 FROM scripts WHERE script_code=?", (spec.script_code,)
    ).fetchone()[0]
    ayah_facts = {
        r[0]: (r[1], r[2])
        for r in db.execute("SELECT ayah_id, juz_no, hizb_no FROM ayahs")
    }

    # Build ordered word lookup for the script
    words_by_coord: dict[tuple[int, int], tuple[str, str]] = {}
    waqf_by_coord: dict[tuple[int, int], int] = {}
    ayah_ordered_words: dict[int, list[tuple[int, str, str]]] = {}
    for aid, wi, tt, txt, wq in db.execute(
        "SELECT ayah_id, word_index, token_type, text, COALESCE(waqf_code, 0) FROM words WHERE script_code=? ORDER BY ayah_id, word_index",
        (spec.script_code,),
    ):
        words_by_coord[(aid, wi)] = (tt, txt)
        waqf_by_coord[(aid, wi)] = int(wq)
        ayah_ordered_words.setdefault(aid, []).append((wi, tt, txt))
    nav_ranges = _load_nav_ranges()
    colr_info = _load_colr_info(spec.resolved_path()) if spec.supports_tajweed else None

    blob = hb.Blob.from_file_path(str(spec.resolved_path()))
    face = hb.Face(blob)
    hb_font = hb.Font(face)
    upem = float(face.upem)
    extents = hb_font.get_font_extents("rtl")
    ascender = float(extents.ascender)
    descender = float(extents.descender)

    has_sclx = font_id == "dk_madina_v2"
    tilt = 35.0 if spec.tradition == "indopak" else 0.0
    pool = GlyphPool(hb_font, tilt_deg=tilt)
    quant = 10

    # Collect all mushaf lines grouped by page
    all_lines = db.execute(
        "SELECT page_number, line_number, line_type, is_centered, "
        "start_ayah_id, start_word_index, end_ayah_id, end_word_index, surah_no "
        "FROM mushaf_lines WHERE mushaf_code=? ORDER BY page_number, line_number",
        (mushaf_code,),
    ).fetchall()

    pages_map: dict[int, list[tuple]] = {}
    for row in all_lines:
        pages_map.setdefault(row[0], []).append(row)

    # Determine canonical Mushaf design width & nominal line height in font units
    nominal_word_gap = 0.22 * upem
    overhang_pad = 0.14 * upem
    line_pitch = (ascender - descender) * (1.28 if spec.tradition != "indopak" else 1.38)
    sample_widths: list[float] = []
    # Base shape cache shared across sampling & page emission so overhang-aware widths match
    base_word_cache: dict[tuple[str, str], tuple[float, tuple[float, float, float, float], list[MarGlyphStep]]] = {}

    def _pair_gaps_fu(shaped_list: list[tuple[float, tuple[float, float, float, float], list[MarGlyphStep]]], base_g: float) -> list[float]:
        gaps_out: list[float] = []
        for idx_p in range(len(shaped_list) - 1):
            a_adv, a_bb, _ = shaped_list[idx_p]
            b_adv, b_bb, _ = shaped_list[idx_p + 1]
            left_ov = max(0.0, -a_bb[0])
            right_ov = max(0.0, b_bb[2] - b_adv)
            gaps_out.append(max(base_g, left_ov + right_ov + overhang_pad))
        return gaps_out

    for pno in sorted(pages_map.keys())[2:60]:
        for row in pages_map[pno]:
            if row[2] != "ayah" or row[3]:
                continue
            sa, sw, ea, ew = row[4], row[5], row[6], row[7]
            if sa is None or ea is None:
                continue
            lwords = _slice_line_words(ayah_ordered_words, sa, sw or 0, ea, ew)
            if len(lwords) < 5:
                continue
            if has_sclx:
                tot, _ = _measure_word_advances_at_sclx(
                    hb_font, [(w[2], w[3]) for w in lwords], 100.0, font_id
                )
                sample_widths.append(tot + max(0, len(lwords) - 1) * nominal_word_gap)
            else:
                sw_list = []
                for _, _, tt, wt in lwords:
                    kw = (tt, wt)
                    c = base_word_cache.get(kw)
                    if c is None:
                        c = _shape_word_steps(hb_font, pool, wt, variant_tag=100, token_type=tt, font_id=font_id)
                        base_word_cache[kw] = c
                    sw_list.append(c)
                pg = _pair_gaps_fu(sw_list, nominal_word_gap)
                r0 = max(0.0, sw_list[0][1][2] - sw_list[0][0])
                lN = max(0.0, -sw_list[-1][1][0])
                sample_widths.append(r0 + sum(x[0] for x in sw_list) + sum(pg) + lN)

    # Reject anomalous non-wrapped outlier lines (> 26 em) when estimating target page line width
    normal_widths = [w for w in sample_widths if w <= 26.0 * upem]
    widths_for_target = sorted(normal_widths if normal_widths else sample_widths)
    target_width_fu = widths_for_target[int(len(widths_for_target) * 0.96)] if widths_for_target else (13.0 * upem)
    margin_x = 0.6 * upem
    margin_y = 0.8 * upem
    page_width = target_width_fu + 2 * margin_x

    selected_pages = sorted(pages_map.keys())
    if page_range is not None:
        selected_pages = [p for p in selected_pages if p in page_range]
    selected_set = set(selected_pages)
    for old_f in pages_dir.glob("p*.mpage"):
        p_id = int(old_f.stem[1:]) if old_f.stem[1:].isdigit() else -1
        if p_id not in selected_set:
            old_f.unlink()
    mushaf_uwords2: list[MarUniqueWord2] = []
    mushaf_uword_map: dict[tuple[str, str, int, int], int] = {}
    mushaf_ayah_map: dict[tuple[int, int], list[tuple[int, int, int]]] = {}
    glyph_hints: dict[int, tuple[str, bool]] = {}

    for pno in selected_pages:
        raw_lines = pages_map[pno]
        n_lines = len(raw_lines)
        page_height = max(15, n_lines) * line_pitch + 2 * margin_y
        # Center short pages (pages 1 & 2 have 8 lines) vertically
        y_start = margin_y + max(0.0, (page_height - 2 * margin_y - n_lines * line_pitch) * 0.5)

        map_lines2: list[MapLine2] = []
        map_words2: list[MapWord2] = []
        page_ayah_pairs: list[tuple[int, int]] = []

        for l_idx, row in enumerate(raw_lines):
            _, line_no, ltype_str, is_cent_int, sa, sw, ea, ew, sno = row
            ltype = LINE_TYPE_CODE.get(ltype_str, 0)
            is_centered = bool(is_cent_int) or (pno == 1)
            baseline_y = y_start + l_idx * line_pitch + ascender

            if ltype != 0 or sa is None or ea is None:
                it, ib = baseline_y - ascender, baseline_y - descender
                map_lines2.append(
                    MapLine2(
                        line_number=line_no,
                        line_type=ltype,
                        is_centered=True,
                        surah_no=sno or 0,
                        juz_no=0,
                        hizb_no=0,
                        ink_top=it,
                        ink_bottom=ib,
                        content_left=margin_x,
                        content_right=page_width - margin_x,
                        first_word_idx=len(map_words2),
                        word_count=0,
                        top_skyline=[it] * 16,
                        bottom_skyline=[ib] * 16,
                    )
                )
                continue

            lwords = _slice_line_words(ayah_ordered_words, sa, sw or 0, ea, ew)
            if not lwords:
                continue
            juz_no, hizb_no = ayah_facts.get(sa, (0, 0))
            for aid_w, _, _, _ in lwords:
                page_ayah_pairs.append((aid_w // 1000, aid_w % 1000))

            variant_tag = 100
            word_pairs = [(w[2], w[3]) for w in lwords]
            if has_sclx and not is_centered and len(lwords) >= 2:
                lo_s, hi_s = 70.0, 195.0
                for _ in range(7):
                    mid_s = 0.5 * (lo_s + hi_s)
                    tot_adv, _ = _measure_word_advances_at_sclx(hb_font, word_pairs, mid_s, font_id)
                    tot_w = tot_adv + (len(lwords) - 1) * nominal_word_gap
                    if tot_w < target_width_fu:
                        lo_s = mid_s
                    else:
                        hi_s = mid_s
                variant_tag = int(round((0.5 * (lo_s + hi_s)) / 5.0) * 5)
                variant_tag = max(70, min(195, variant_tag))
                pool.set_variant(variant_tag)
            else:
                pool.set_variant(100)

            shaped_words: list[tuple[float, tuple[float, float, float, float], list[MarGlyphStep]]] = []
            for ttype_w, wt in word_pairs:
                if not has_sclx:
                    key_w = (ttype_w, wt)
                    cached = base_word_cache.get(key_w)
                    if cached is None:
                        cached = _shape_word_steps(
                            hb_font, pool, wt, variant_tag=100, token_type=ttype_w, font_id=font_id, colr_info=colr_info
                        )
                        base_word_cache[key_w] = cached
                    shaped_words.append(cached)
                else:
                    shaped_words.append(
                        _shape_word_steps(
                            hb_font, pool, wt, variant_tag=variant_tag, token_type=ttype_w, font_id=font_id, colr_info=colr_info
                        )
                    )

            sum_adv = sum(s[0] for s in shaped_words)
            n_gaps = max(0, len(lwords) - 1)
            first_r_ov = max(0.0, shaped_words[0][1][2] - shaped_words[0][0]) if shaped_words else 0.0
            last_l_ov = max(0.0, -shaped_words[-1][1][0]) if shaped_words else 0.0
            last_prot = (
                compute_optical_protrusion_fu(lwords[-1][3], TOKEN_TYPE_CODE.get(lwords[-1][2], 0), shaped_words[-1][1])
                if (not is_centered and len(lwords) >= 2)
                else 0.0
            )
            req_gaps = _pair_gaps_fu(shaped_words, nominal_word_gap)
            natural_w = first_r_ov + sum_adv + sum(req_gaps) + last_l_ov - last_prot

            if is_centered or len(lwords) <= 1:
                pair_gaps = req_gaps
                scale_x = min(1.0, target_width_fu / natural_w) if natural_w > target_width_fu else 1.0
                line_total_w = natural_w * scale_x
                right_x = page_width * 0.5 + line_total_w * 0.5 - first_r_ov * scale_x
            else:
                fill_ratio = natural_w / target_width_fu
                if fill_ratio >= 0.65 and natural_w <= target_width_fu:
                    extra_per_gap = min(0.35 * upem, (target_width_fu - natural_w) / n_gaps)
                    pair_gaps = [g + extra_per_gap for g in req_gaps]
                    scale_x = 1.0
                elif natural_w > target_width_fu:
                    min_req_gaps = _pair_gaps_fu(shaped_words, 0.08 * upem)
                    min_w = first_r_ov + sum_adv + sum(min_req_gaps) + last_l_ov - last_prot
                    if min_w <= target_width_fu and n_gaps > 0:
                        extra_per_gap = (target_width_fu - min_w) / n_gaps
                        pair_gaps = [g + extra_per_gap for g in min_req_gaps]
                        scale_x = 1.0
                    else:
                        pair_gaps = min_req_gaps
                        scale_x = target_width_fu / max(1.0, min_w)
                else:
                    pair_gaps = req_gaps
                    scale_x = 1.0
                right_x = page_width - margin_x - first_r_ov * scale_x

            first_word_idx = len(map_words2)
            cur_right = right_x
            line_word_boxes: list[tuple[float, float, float, float]] = []
            prelim_entries: list[tuple[int, int, int, int, float, int, tuple[float, float, float, float], int]] = []
            scale_x_pct = int(round(scale_x * 100)) if scale_x < 0.995 else 100

            for w_pos_in_line, ((aid, wi, ttype_str, wt), (_w_adv, _wtight, w_steps)) in enumerate(zip(lwords, shaped_words)):
                tcode = TOKEN_TYPE_CODE.get(ttype_str, 0)
                wq = waqf_by_coord.get((aid, wi), 0)
                vkey = (ttype_str, wt, variant_tag, scale_x_pct)
                vidx = mushaf_uword_map.get(vkey)
                if vidx is None:
                    vsteps: list[MarGlyphStep] = []
                    pen_lx = 0.0
                    min_bx, min_by = float("inf"), float("inf")
                    max_bx, max_by = float("-inf"), float("-inf")
                    for st in w_steps:
                        g_entry_base = pool.entries[st.glyph_idx]
                        if scale_x < 0.995 and g_entry_base.variant_tag < 2000:
                            actual_g_idx, eff_sx = pool.intern_entry_scaled(st.glyph_idx, scale_x)
                            if (st.flags & 2) != 0:
                                pool.ensure_cut(actual_g_idx, st.cluster_letter_count)
                        else:
                            actual_g_idx = st.glyph_idx
                            eff_sx = 1.0 if g_entry_base.variant_tag >= 1000 else scale_x
                        glyph_hints.setdefault(actual_g_idx, (ttype_str, (st.flags & 1) != 0))
                        xa_s = st.x_advance * (eff_sx if scale_x < 0.995 else scale_x)
                        xo_s = st.x_offset * scale_x
                        gx_l = pen_lx + xo_s
                        gy_l = -st.y_offset
                        gb = pool.entries[actual_g_idx].bbox
                        if gb[2] > gb[0] and gb[3] > gb[1]:
                            min_bx, min_by = min(min_bx, gx_l + gb[0]), min(min_by, gy_l + gb[1])
                            max_bx, max_by = max(max_bx, gx_l + gb[2]), max(max_by, gy_l + gb[3])
                        vsteps.append(
                            MarGlyphStep(
                                glyph_idx=actual_g_idx,
                                x_advance=xa_s,
                                x_offset=xo_s,
                                y_offset=st.y_offset,
                                char_start=st.char_start,
                                char_end=st.char_end,
                                flags=st.flags,
                                cluster_letter_count=st.cluster_letter_count,
                            )
                        )
                        pen_lx += xa_s
                    tight_v = (min_bx, min_by, max_bx, max_by) if min_bx != float("inf") else (0.0, -ascender, pen_lx, -descender)
                    vidx = len(mushaf_uwords2)
                    mushaf_uwords2.append(
                        MarUniqueWord2(
                            text=wt,
                            advance=pen_lx,
                            tight_box=tight_v,
                            steps=vsteps,
                            elasticity=compute_word_elasticity(wt) if ttype_str == "word" else 0,
                        )
                    )
                    mushaf_uword_map[vkey] = vidx

                uw_v = mushaf_uwords2[vidx]
                word_left_x = cur_right - uw_v.advance
                wb_x0 = word_left_x + uw_v.tight_box[0]
                wb_y0 = baseline_y + uw_v.tight_box[1]
                wb_x1 = word_left_x + uw_v.tight_box[2]
                wb_y1 = baseline_y + uw_v.tight_box[3]
                line_word_boxes.append((wb_x0, wb_y0, wb_x1, wb_y1))
                prelim_entries.append((aid // 1000, aid % 1000, wi + 1, tcode, word_left_x, vidx, (wb_x0, wb_y0, wb_x1, wb_y1), wq))
                gap_here = pair_gaps[w_pos_in_line] if w_pos_in_line < len(pair_gaps) else nominal_word_gap
                cur_right = word_left_x - gap_here * scale_x

            dx_repairs = repair_line_word_positions(line_word_boxes, 0.04 * upem)
            shifted_boxes: list[tuple[float, float, float, float]] = []
            for (s_w, a_w, wp_w, tcode, wl_x, vidx, wb, wq), dx_rep in zip(prelim_entries, dx_repairs):
                nx_wl = wl_x + dx_rep
                nwb = (wb[0] + dx_rep, wb[1], wb[2] + dx_rep, wb[3])
                shifted_boxes.append(nwb)
                map_words2.append(
                    MapWord2(
                        surah_no=s_w,
                        ayah_no=a_w,
                        word_pos=wp_w,
                        token_type=tcode,
                        waqf_code=wq,
                        x=nx_wl,
                        y=baseline_y,
                        word_variant_idx=vidx,
                        scale_x_permille=1000,
                    )
                )

            if shifted_boxes:
                line_ink_top = min(b[1] for b in shifted_boxes)
                line_ink_bottom = max(b[3] for b in shifted_boxes)
                line_c_left = min(b[0] for b in shifted_boxes)
                line_c_right = max(b[2] for b in shifted_boxes)
                top_sky, bot_sky = compute_line_16slice_skyline(
                    shifted_boxes, line_c_left, line_c_right, line_ink_top, line_ink_bottom
                )
            else:
                line_ink_top = baseline_y - ascender
                line_ink_bottom = baseline_y - descender
                line_c_left = margin_x
                line_c_right = page_width - margin_x
                top_sky, bot_sky = [line_ink_top] * 16, [line_ink_bottom] * 16

            map_lines2.append(
                MapLine2(
                    line_number=line_no,
                    line_type=ltype,
                    is_centered=is_centered,
                    surah_no=sno or (lwords[0][0] // 1000),
                    juz_no=juz_no,
                    hizb_no=hizb_no,
                    ink_top=line_ink_top,
                    ink_bottom=line_ink_bottom,
                    content_left=line_c_left,
                    content_right=line_c_right,
                    first_word_idx=first_word_idx,
                    word_count=len(lwords),
                    top_skyline=top_sky,
                    bottom_skyline=bot_sky,
                )
            )

        page_marg = extract_page_marginalia(page_ayah_pairs, nav_ranges)
        mpage_bytes = encode_map2(
            quant, pno, page_width, page_height, map_lines2, map_words2, [], page_marg,
            word_ref_mode=True, compress=True,
        )
        (pages_dir / f"p{pno:03d}.mpage").write_bytes(mpage_bytes)

    for aid, wi, tt, txt in db.execute(
        "SELECT ayah_id, word_index, token_type, text FROM words WHERE script_code=? ORDER BY ayah_id, word_index",
        (spec.script_code,),
    ):
        vkey = (tt, txt, 100, 100)
        vidx = mushaf_uword_map.get(vkey)
        if vidx is None:
            adv, tight, steps = _shape_word_steps(
                hb_font, pool, txt, token_type=tt, font_id=font_id, colr_info=colr_info
            )
            for st in steps:
                glyph_hints.setdefault(st.glyph_idx, (tt, (st.flags & 1) != 0))
            vidx = len(mushaf_uwords2)
            mushaf_uwords2.append(
                MarUniqueWord2(txt, adv, tight, steps, elasticity=compute_word_elasticity(txt) if tt == "word" else 0)
            )
            mushaf_uword_map[vkey] = vidx
        mushaf_ayah_map.setdefault((aid // 1000, aid % 1000), []).append(
            (vidx, TOKEN_TYPE_CODE.get(tt, 0), waqf_by_coord.get((aid, wi), 0))
        )
    mushaf_ayahs2 = [MarAyahEntry2(s, a, tks) for (s, a), tks in sorted(mushaf_ayah_map.items())]

    pool.set_variant(100)
    atoms, _g2s, _c2s, mag_bytes = convert_glyphs_to_mag2(
        pool.entries,
        pool.cut_list,
        quant=quant,
        upem=upem,
        ascender=ascender,
        descender=descender,
        hb_font=hb_font,
        has_sclx_axis=has_sclx,
        glyph_token_hints=glyph_hints,
        compress=True,
    )
    mar_bytes = encode_mar2(
        quant, font_id, spec.script_code, text_sha256, mushaf_uwords2, mushaf_ayahs2,
        use_shared_strings=False, has_elasticity=True, compress=True,
    )
    (out_dir / "glyphs.midad").write_bytes(mag_bytes)
    (out_dir / "runs.midad").write_bytes(mar_bytes)

    # Also write spans.midad for Mushaf Tajweed overlay
    span_rows = db.execute(
        "SELECT word_key, char_start, char_end, rule_id FROM tajweed_spans WHERE script_code=?",
        (spec.script_code,),
    ).fetchall()
    span_groups_map: dict[tuple[int, int, int], list[tuple[int, int, int]]] = {}
    for wk, cs, ce, rid in span_rows:
        s_s, a_s, w_s = wk.split(":")
        span_groups_map.setdefault((int(s_s), int(a_s), int(w_s)), []).append((cs, ce, rid))
    span_groups = [(s, a, wp, sp) for (s, a, wp), sp in sorted(span_groups_map.items())]
    mas_bytes = encode_mas1(spec.script_code, text_sha256, span_groups)
    (out_dir / "spans.midad").write_bytes(mas_bytes)

    total_pages_bytes = sum(f.stat().st_size for f in pages_dir.glob("*.mpage"))
    meta = {
        "format": "MIDAD2",
        "kind": "mushaf",
        "wordRefMode": True,
        "editionId": edition_id,
        "mushafCode": mushaf_code,
        "fontId": font_id,
        "displayName": spec.display_name,
        "tradition": spec.tradition,
        "scriptCode": spec.script_code,
        "riwayah": spec.riwayah,
        "redistributable": spec.redistributable,
        "pageCount": len(selected_pages),
        "unitsPerEm": upem,
        "ascender": ascender,
        "descender": descender,
        "ruledLines": spec.tradition == "indopak",
        "uniqueGlyphCount": len(pool.entries),
        "atomCount": len(atoms),
        "cutLigatureCount": len(pool.cut_list),
        "supportsTajweed": spec.supports_tajweed and (len(span_groups) > 0 or colr_info is not None),
        "textSha256": text_sha256,
        "sizes": {
            "glyphsBytes": len(mag_bytes),
            "runsBytes": len(mar_bytes),
            "pagesBytes": total_pages_bytes,
            "spansBytes": len(mas_bytes),
        },
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    db.close()
    return meta


def _cmd_signature(cmds: list[tuple], quant: int) -> bytes:
    parts = [str(len(cmds))]
    for cmd in cmds:
        parts.append(cmd[0])
        for v in cmd[1:]:
            parts.append(str(int(round(v * quant))))
    return ";".join(parts).encode("ascii")


def _intern_dedup_glyph(
    glyph_entries: list[MagGlyphEntry],
    glyph_index_by_sig: dict[bytes, int],
    cmds: list[tuple],
    quant: int,
    native_gid: int,
) -> tuple[int, tuple[float, float, float, float]]:
    bb = compute_commands_bbox(cmds)
    local_cmds = _translate_cmds(cmds, -bb[0], -bb[1])
    local_bb = (0.0, 0.0, bb[2] - bb[0], bb[3] - bb[1])
    sig = _cmd_signature(local_cmds, quant)
    existing = glyph_index_by_sig.get(sig)
    if existing is None:
        existing = len(glyph_entries)
        glyph_entries.append(MagGlyphEntry(native_gid, 100, local_cmds, local_bb))
        glyph_index_by_sig[sig] = existing
    return existing, bb


def _resolve_qvp_path_cmds(qpage, qp) -> list[tuple]:
    if qp.glyph_instance_idx is not None:
        inst = qpage.glyph_instances[qp.glyph_instance_idx]
        a, b, c, d, e, f = inst.matrix
        src_cmds = qpage.glyph_outlines[inst.glyph_index]
        return _transform_cmds(src_cmds, a, b, c, d, e, f)
    return qp.commands


def compile_qvp_class_a_sample(page_numbers: list[int], out_dir: Path | None = None) -> dict:
    """Convert downloaded Class A QVP1 pages (quran.ws Madani 1441H) into MIDAD1 MAP1+MAG1."""
    if out_dir is None:
        out_dir = REPO_ROOT / "packs" / "mushaf" / "madani_1441"
    pages_dir = out_dir / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)

    db = sqlite3.connect(ASSETS_DIR / "s0_canonical.db")
    text_sha256 = db.execute("SELECT text_sha256 FROM scripts WHERE script_code='uthmani'").fetchone()[0]
    ayah_facts = {r[0]: (r[1], r[2]) for r in db.execute("SELECT ayah_id, juz_no, hizb_no FROM ayahs")}

    quant = 100
    glyph_entries: list[MagGlyphEntry] = []
    glyph_index_by_sig: dict[bytes, int] = {}
    glyph_hints: dict[int, tuple[str, bool]] = {}
    nav_ranges = _load_nav_ranges()

    page_numbers_set = set(page_numbers)
    for old_f in pages_dir.glob("p*.mpage"):
        p_id = int(old_f.stem[1:]) if old_f.stem[1:].isdigit() else -1
        if p_id not in page_numbers_set:
            old_f.unlink()
    for pno in page_numbers:
        full_p = ASSETS_DIR / "qvp_external" / "full_pages" / f"{pno:03d}.qvp"
        qvp_path = full_p if full_p.exists() else (ASSETS_DIR / "qvp_external" / f"{pno:03d}.qvp")
        if not qvp_path.exists():
            continue
        qpage = decode_qvp(qvp_path.read_bytes())

        # Compute baseline Y centers for each QVP line from its words so ayah rosettes (kind=0) attach accurately
        line_y_ranges: list[tuple[float, float]] = []
        for qline in qpage.lines:
            l_words = qpage.words[qline.first_word : qline.first_word + qline.word_count]
            ys_min, ys_max = float("inf"), float("-inf")
            for qw in l_words:
                for qp in qpage.paths[qw.first_path : qw.first_path + qw.path_count]:
                    cmds = _resolve_qvp_path_cmds(qpage, qp)
                    bb = compute_commands_bbox(cmds)
                    if bb[3] > bb[1]:
                        ys_min = min(ys_min, bb[1])
                        ys_max = max(ys_max, bb[3])
            line_y_ranges.append((ys_min, ys_max) if ys_min != float("inf") else (0.0, 0.0))

        # Assign decorations to lines
        dec_words_by_line: dict[int, list] = {}
        dec_meta_by_line: dict[int, list] = {}
        for dec in qpage.decorations:
            target_line = dec.line_index
            if dec.kind == 0:
                # Ayah marker (rosette + digits): find line whose word ends (dec.surah, dec.ayah) or closest vertical band
                dec_bbs = [compute_commands_bbox(_resolve_qvp_path_cmds(qpage, qpage.paths[i])) for i in range(dec.first_path, dec.first_path + dec.path_count)]
                ymid = 0.5 * (min(b[1] for b in dec_bbs) + max(b[3] for b in dec_bbs)) if dec_bbs else 0.0
                best_l = None
                best_dist = float("inf")
                for li, ql in enumerate(qpage.lines):
                    l_words = qpage.words[ql.first_word : ql.first_word + ql.word_count]
                    if any(w.surah == dec.surah and w.ayah == dec.ayah for w in l_words):
                        y0, y1 = line_y_ranges[li]
                        if y1 > y0:
                            d = abs(ymid - 0.5 * (y0 + y1))
                            if d < best_dist:
                                best_dist = d
                                best_l = li
                if best_l is None:
                    best_l = 0
                dec_words_by_line.setdefault(best_l, []).append(dec)
            else:
                li = target_line if target_line is not None else 0
                dec_meta_by_line.setdefault(li, []).append(dec)
                dec_words_by_line.setdefault(li, []).append(dec)

        map_lines2: list[MapLine2] = []
        map_words2: list[MapWord2] = []
        map_glyphs: list[MapGlyphPlacement] = []
        page_ayah_pairs: list[tuple[int, int]] = []

        for l_idx, qline in enumerate(qpage.lines):
            line_words = qpage.words[qline.first_word : qline.first_word + qline.word_count]
            line_decs = dec_words_by_line.get(l_idx, [])
            first_w_idx = len(map_words2)
            l_top, l_bot = float("inf"), float("-inf")
            l_left, l_right = float("inf"), float("-inf")
            line_word_boxes: list[tuple[float, float, float, float]] = []

            def emit_token_paths(
                surah_n: int,
                ayah_n: int,
                w_pos: int,
                tok_type: int,
                text_val: str,
                path_slice,
            ) -> None:
                nonlocal l_top, l_bot, l_left, l_right
                first_g_idx = len(map_glyphs)
                w_min_x, w_min_y = float("inf"), float("inf")
                w_max_x, w_max_y = float("-inf"), float("-inf")
                for qp in path_slice:
                    cmds = _resolve_qvp_path_cmds(qpage, qp)
                    m_idx, bb = _intern_dedup_glyph(glyph_entries, glyph_index_by_sig, cmds, quant, len(glyph_entries))
                    tt_s = "ayah_marker" if tok_type == 1 else ("rub_el_hizb" if tok_type == 4 else "word")
                    glyph_hints.setdefault(m_idx, (tt_s, qp.kind == 1))
                    if bb[2] > bb[0] and bb[3] > bb[1]:
                        w_min_x = min(w_min_x, bb[0])
                        w_min_y = min(w_min_y, bb[1])
                        w_max_x = max(w_max_x, bb[2])
                        w_max_y = max(w_max_y, bb[3])
                    map_glyphs.append(
                        MapGlyphPlacement(
                            glyph_idx=m_idx,
                            x=bb[0],
                            y=bb[1],
                            char_start=0,
                            char_end=len(text_val),
                            flags=1 if qp.kind == 1 else 0,
                        )
                    )
                if w_min_x == float("inf"):
                    w_min_x, w_min_y, w_max_x, w_max_y = 0.0, 0.0, 0.0, 0.0
                l_top = min(l_top, w_min_y)
                l_bot = max(l_bot, w_max_y)
                l_left = min(l_left, w_min_x)
                l_right = max(l_right, w_max_x)
                line_word_boxes.append((w_min_x, w_min_y, w_max_x, w_max_y))
                if surah_n > 0 and ayah_n > 0:
                    page_ayah_pairs.append((surah_n, ayah_n))
                map_words2.append(
                    MapWord2(
                        surah_no=surah_n,
                        ayah_no=ayah_n,
                        word_pos=w_pos,
                        token_type=tok_type,
                        waqf_code=0,
                        x=w_min_x,
                        y=w_max_y,
                        advance=w_max_x - w_min_x,
                        box=(w_min_x, w_min_y, w_max_x, w_max_y),
                        first_glyph_idx=first_g_idx,
                        glyph_count=len(map_glyphs) - first_g_idx,
                        text=text_val,
                    )
                )

            # Collect normal words + kind=0 ayah markers interleaved in RTL / vertical-x order
            ayah_markers_for_ayah = {
                (d.surah, d.ayah): d for d in line_decs if d.kind == 0
            }
            emitted_markers: set[tuple[int, int]] = set()
            for idx_w, qw in enumerate(line_words):
                emit_token_paths(
                    qw.surah,
                    qw.ayah,
                    qw.word,
                    0,
                    qw.text or "",
                    qpage.paths[qw.first_path : qw.first_path + qw.path_count],
                )
                key = (qw.surah, qw.ayah)
                is_last_of_ayah_on_line = (
                    idx_w + 1 == len(line_words)
                    or line_words[idx_w + 1].surah != qw.surah
                    or line_words[idx_w + 1].ayah != qw.ayah
                )
                if is_last_of_ayah_on_line and key in ayah_markers_for_ayah and key not in emitted_markers:
                    dec = ayah_markers_for_ayah[key]
                    emitted_markers.add(key)
                    emit_token_paths(
                        dec.surah,
                        dec.ayah,
                        qw.word + 1,
                        TOKEN_TYPE_CODE["ayah_marker"],
                        str(dec.ayah),
                        qpage.paths[dec.first_path : dec.first_path + dec.path_count],
                    )

            for dec in line_decs:
                if dec.kind == 0 and (dec.surah, dec.ayah) not in emitted_markers:
                    emit_token_paths(
                        dec.surah,
                        dec.ayah,
                        999,
                        TOKEN_TYPE_CODE["ayah_marker"],
                        str(dec.ayah),
                        qpage.paths[dec.first_path : dec.first_path + dec.path_count],
                    )
                elif dec.kind != 0:
                    tok = TOKEN_TYPE_CODE["rub_el_hizb"] if dec.kind == 3 else 0
                    emit_token_paths(
                        dec.surah,
                        dec.ayah,
                        0,
                        tok,
                        dec.text or "",
                        qpage.paths[dec.first_path : dec.first_path + dec.path_count],
                    )

            decs = dec_meta_by_line.get(l_idx, [])
            ltype = 0
            surah_no = line_words[0].surah if line_words else 0
            for dec in decs:
                if dec.kind == 1:
                    ltype = 1
                    surah_no = dec.surah
                elif dec.kind == 2 and ltype == 0:
                    ltype = 2
                    surah_no = dec.surah
            juz_no, hizb_no = (0, 0)
            if line_words:
                juz_no, hizb_no = ayah_facts.get(line_words[0].surah * 1000 + line_words[0].ayah, (0, 0))
            if l_top == float("inf"):
                l_top = l_idx * 30.0
                l_bot = l_top + 25.0
                l_left, l_right = 20.0, qpage.width - 20.0

            if line_word_boxes:
                top_s, bot_s = compute_line_16slice_skyline(line_word_boxes, l_left, l_right, l_top, l_bot)
            else:
                top_s, bot_s = [l_top] * 16, [l_bot] * 16

            map_lines2.append(
                MapLine2(
                    line_number=qline.line_number + 1,
                    line_type=ltype,
                    is_centered=(pno <= 2 or ltype != 0),
                    surah_no=surah_no,
                    juz_no=juz_no,
                    hizb_no=hizb_no,
                    ink_top=l_top,
                    ink_bottom=l_bot,
                    content_left=l_left,
                    content_right=l_right,
                    first_word_idx=first_w_idx,
                    word_count=len(map_words2) - first_w_idx,
                    top_skyline=top_s,
                    bottom_skyline=bot_s,
                )
            )

        page_marg = extract_page_marginalia(page_ayah_pairs, nav_ranges)
        (pages_dir / f"p{pno:03d}.mpage").write_bytes(
            encode_map2(quant, pno, qpage.width, qpage.height, map_lines2, map_words2, map_glyphs, page_marg, word_ref_mode=False, compress=True)
        )

    atoms, _g2, _c2, mag_bytes = convert_glyphs_to_mag2(
        glyph_entries, [], quant=quant, upem=32.0, ascender=26.0, descender=-10.0,
        glyph_token_hints=glyph_hints, compress=True,
    )
    (out_dir / "glyphs.midad").write_bytes(mag_bytes)
    total_pages_bytes = sum(f.stat().st_size for f in pages_dir.glob("*.mpage"))
    meta = {
        "format": "MIDAD2",
        "kind": "mushaf",
        "editionId": "madani_1441",
        "mushafCode": "qpc",
        "fontId": "madani_1441",
        "displayName": "Madani 1441H Artwork (KFGQPC / quran.ws)",
        "tradition": "uthmani",
        "scriptCode": "uthmani",
        "pageCount": len(page_numbers),
        "unitsPerEm": 32.0,
        "ascender": 26.0,
        "descender": -10.0,
        "ruledLines": False,
        "uniqueGlyphCount": len(glyph_entries),
        "atomCount": len(atoms),
        "textSha256": text_sha256,
        "sizes": {
            "glyphsBytes": len(mag_bytes),
            "pagesBytes": total_pages_bytes,
        },
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    db.close()
    return meta


def _cpal_rgb_to_rule(r: int, g: int, b: int, is_marker: bool = False) -> int:
    hex6 = (r << 16) | (g << 8) | b
    if is_marker and hex6 == 0xFF0080:
        return 12  # rosette magenta ring/accent
    return {
        0x000000: 0,
        0x040000: 0,
        0xA5A5A5: 10,
        0xA3A5A5: 10,
        0x9FA5A5: 10,
        0xB50000: 5,
        0xF40000: 5,
        0xFF7B00: 3,
        0xCE9E00: 6,
        0x09B000: 1,
        0x3F48E6: 2,
        0x2FADFF: 2,
        0x2CA4AB: 7,
        0xFF0080: 4,
        0xD8E9D8: 11,
        0xCC3333: 5,
        0x00A550: 1,
        0xEE9933: 6,
        0x336699: 2,
    }.get(hex6, 0)


def compile_kfqpc_mushaf(
    edition_id: str = "kfqpc_v1",
    page_range: range | list[int] | None = None,
    out_dir: Path | None = None,
) -> dict:
    """Compile Class C KFGQPC V1 (1405H) or V4 (1441H Color Tajweed) into MIDAD1 MAP1+MAG1 + shared Ayah runs."""
    import subprocess
    import tempfile
    from fontTools.ttLib import TTFont

    is_v4 = edition_id == "kfqpc_v4"
    spec = FONTS_BY_ID[edition_id]
    src_path = spec.resolved_path()
    if out_dir is None:
        out_dir = REPO_ROOT / "packs" / "mushaf" / edition_id
    pages_dir = out_dir / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)

    db = sqlite3.connect(ASSETS_DIR / "s0_canonical.db")
    pua_script = spec.script_code  # kfqpc_v1 or kfqpc_v2
    layout_code = "kfqpc_v1" if not is_v4 else "qpc"
    text_sha256 = db.execute(
        "SELECT text_sha256 FROM scripts WHERE script_code=?", (pua_script,)
    ).fetchone()[0]
    readable_sha256 = db.execute(
        "SELECT text_sha256 FROM scripts WHERE script_code='uthmani'"
    ).fetchone()[0]
    ayah_facts = {r[0]: (r[1], r[2]) for r in db.execute("SELECT ayah_id, juz_no, hizb_no FROM ayahs")}

    readable_by_coord: dict[tuple[int, int], tuple[str, str]] = {}
    for aid, wi, rtt, rtxt in db.execute(
        "SELECT ayah_id, word_index, token_type, text FROM words WHERE script_code='uthmani'"
    ):
        readable_by_coord[(aid, wi)] = (rtt, rtxt)

    ayah_ordered_words: dict[int, list[tuple[int, str, str]]] = {}
    for aid, wi, tt, txt in db.execute(
        "SELECT ayah_id, word_index, token_type, text FROM words WHERE script_code=? ORDER BY ayah_id, word_index",
        (pua_script,),
    ):
        ayah_ordered_words.setdefault(aid, []).append((wi, tt, txt))

    all_lines = db.execute(
        "SELECT page_number, line_number, line_type, is_centered, "
        "start_ayah_id, start_word_index, end_ayah_id, end_word_index, surah_no "
        "FROM mushaf_lines WHERE mushaf_code=? ORDER BY page_number, line_number",
        (layout_code,),
    ).fetchall()
    pages_map: dict[int, list[tuple]] = {}
    for row in all_lines:
        pages_map.setdefault(row[0], []).append(row)

    selected_pages = sorted(pages_map.keys())
    if page_range is not None:
        page_set = set(page_range)
        selected_pages = [p for p in selected_pages if p in page_set]

    upem = 2500.0 if is_v4 else 2048.0
    ascender = 2700.0 if is_v4 else 2541.0
    descender = -1400.0 if is_v4 else -1378.0
    quant = 2 if is_v4 else 1
    pen = _make_draw_funcs()
    nominal_word_gap = (0.045 * upem) if is_v4 else (0.16 * upem)

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        if is_v4:
            extract_pages = sorted(set(selected_pages) | set(range(3, 30)))
            members = " ".join(f"qpc_page_{p:03d}.ttf" for p in extract_pages)
            subprocess.run(
                f"zstd -dc {src_path} | tar -xf - -C {tmp_path} {members}",
                shell=True,
                check=True,
            )
            def page_ttf(pno: int) -> Path:
                return tmp_path / f"qpc_page_{pno:03d}.ttf"
        else:
            def page_ttf(pno: int) -> Path:
                return src_path / f"qpc_page_{pno}.TTF"

        # Sample target width from real KFGQPC pages 3..30
        sample_widths: list[float] = []
        for pno in range(3, 30):
            ttf_path = page_ttf(pno)
            if not ttf_path.exists():
                continue
            hb_f = hb.Font(hb.Face(hb.Blob.from_file_path(str(ttf_path))))
            for row in pages_map.get(pno, []):
                if row[2] != "ayah" or row[3]:
                    continue
                sa, sw, ea, ew = row[4], row[5], row[6], row[7]
                if sa is None or ea is None:
                    continue
                lwords = _slice_line_words(ayah_ordered_words, sa, sw or 0, ea, ew)
                if len(lwords) < 5:
                    continue
                tot_adv = 0.0
                for _, _, _, wt in lwords:
                    b = hb.Buffer(); b.add_str(wt); b.guess_segment_properties(); hb.shape(hb_f, b)
                    tot_adv += sum(float(p.x_advance) for p in b.glyph_positions)
                sample_widths.append(tot_adv + max(0, len(lwords) - 1) * nominal_word_gap)

        sample_widths.sort()
        target_width_fu = sample_widths[int(len(sample_widths) * 0.96)] if sample_widths else 26000.0
        margin_x = 0.55 * upem
        margin_y = 0.75 * upem
        page_width = target_width_fu + 2 * margin_x
        line_pitch = (ascender - descender) * 1.15

        glyph_entries: list[MagGlyphEntry] = []
        glyph_idx_by_sig: dict[bytes, int] = {}

        def intern_kfqpc_glyph(hb_f: hb.Font, gid: int, scale_x: float, pno: int) -> int:
            raw_cmds: list[tuple] = []
            hb_f.draw_glyph(gid, pen, raw_cmds)
            if abs(scale_x - 1.0) >= 0.005:
                raw_cmds = _transform_cmds(raw_cmds, scale_x, 0.0, 0.0, 1.0, 0.0, 0.0)
            sig = _cmd_signature(raw_cmds, quant)
            existing = glyph_idx_by_sig.get(sig)
            if existing is None:
                existing = len(glyph_entries)
                vtag = 100 if abs(scale_x - 1.0) < 0.005 else (1000 + int(round(scale_x * 1000)))
                glyph_entries.append(MagGlyphEntry((pno << 16) | gid, vtag, raw_cmds, compute_commands_bbox(raw_cmds)))
                glyph_idx_by_sig[sig] = existing
            return existing

        page_ayah_bounds: dict[int, tuple[int, int]] = {}
        surah_page_bounds: dict[int, list[int]] = {}
        v4_span_groups_map: dict[tuple[int, int, int], list[tuple[int, int, int]]] = {}
        all_ayah_tokens: dict[tuple[int, int], list[tuple[int, str]]] = {}
        nav_ranges = _load_nav_ranges()
        glyph_hints: dict[int, tuple[str, bool]] = {}
        selected_set = set(selected_pages)
        for old_f in pages_dir.glob("p*.mpage"):
            p_id = int(old_f.stem[1:]) if old_f.stem[1:].isdigit() else -1
            if p_id not in selected_set:
                old_f.unlink()
        for old_g in pages_dir.glob("p*.glyphs.midad"):
            p_id = int(old_g.stem.split(".")[0][1:]) if old_g.stem.split(".")[0][1:].isdigit() else -1
            if p_id not in selected_set:
                old_g.unlink()

        for pno in selected_pages:
            ttf_path = page_ttf(pno)
            if not ttf_path.exists():
                raise FileNotFoundError(f"Missing KFGQPC page font: {ttf_path}")
            hb_f = hb.Font(hb.Face(hb.Blob.from_file_path(str(ttf_path))))
            tt_f = TTFont(ttf_path) if is_v4 else None
            colr_layers = tt_f["COLR"].ColorLayers if (is_v4 and tt_f and "COLR" in tt_f) else {}
            cpal_pal = tt_f["CPAL"].palettes[0] if (is_v4 and tt_f and "CPAL" in tt_f) else []
            ext = hb_f.get_font_extents("rtl")
            p_asc = float(ext.ascender) if ext.ascender else ascender
            p_desc = float(ext.descender) if ext.descender else descender

            raw_lines = pages_map[pno]
            n_lines = len(raw_lines)
            page_height = max(15, n_lines) * line_pitch + 2 * margin_y
            y_start = margin_y + max(0.0, (page_height - 2 * margin_y - n_lines * line_pitch) * 0.5)

            map_lines2: list[MapLine2] = []
            map_words2: list[MapWord2] = []
            map_glyphs: list[MapGlyphPlacement] = []
            page_ayah_pairs: list[tuple[int, int]] = []

            for l_idx, row in enumerate(raw_lines):
                _, line_no, ltype_str, is_cent_int, sa, sw, ea, ew, sno = row
                ltype = LINE_TYPE_CODE.get(ltype_str, 0)
                is_centered = bool(is_cent_int) or (is_v4 and pno <= 2)
                baseline_y = y_start + l_idx * line_pitch + p_asc

                if ltype != 0 or sa is None or ea is None:
                    it, ib = baseline_y - p_asc, baseline_y - p_desc
                    map_lines2.append(
                        MapLine2(
                            line_number=line_no,
                            line_type=ltype,
                            is_centered=True,
                            surah_no=sno or 0,
                            juz_no=0,
                            hizb_no=0,
                            ink_top=it,
                            ink_bottom=ib,
                            content_left=margin_x,
                            content_right=page_width - margin_x,
                            first_word_idx=len(map_words2),
                            word_count=0,
                            top_skyline=[it] * 16,
                            bottom_skyline=[ib] * 16,
                        )
                    )
                    continue

                lwords = _slice_line_words(ayah_ordered_words, sa, sw or 0, ea, ew)
                if not lwords:
                    continue
                juz_no, hizb_no = ayah_facts.get(sa, (0, 0))

                shaped: list[tuple[float, list[tuple[int, float, float, float, int]]]] = []
                for _, _, ttype_str, wt in lwords:
                    b = hb.Buffer(); b.add_str(wt); b.guess_segment_properties(); hb.shape(hb_f, b)
                    steps_word: list[tuple[int, float, float, float, int]] = []
                    for info, pos in zip(b.glyph_infos, b.glyph_positions):
                        gid = info.codepoint
                        xa, xo, yo = float(pos.x_advance), float(pos.x_offset), float(pos.y_offset)
                        if is_v4 and tt_f is not None:
                            gname = tt_f.getGlyphName(gid)
                            layers = colr_layers.get(gname)
                            if layers:
                                for li, lay in enumerate(layers):
                                    lgid = tt_f.getGlyphID(lay.name)
                                    if lay.colorID == 0xFFFF or lay.colorID >= len(cpal_pal):
                                        rid = 0
                                    else:
                                        c = cpal_pal[lay.colorID]
                                        rid = _cpal_rgb_to_rule(c.red, c.green, c.blue, is_marker=(ttype_str == "ayah_marker"))
                                    lxa = xa if li == len(layers) - 1 else 0.0
                                    steps_word.append((lgid, lxa, xo, yo, rid))
                                continue
                        steps_word.append((gid, xa, xo, yo, 0))
                    shaped.append((sum(s[1] for s in steps_word), steps_word))

                sum_adv = sum(s[0] for s in shaped)
                n_gaps = max(0, len(lwords) - 1)
                natural_w = sum_adv + n_gaps * nominal_word_gap
                if is_centered or len(lwords) <= 1:
                    gap = nominal_word_gap
                    scale_x = min(1.0, target_width_fu / natural_w) if natural_w > target_width_fu else 1.0
                    right_x = page_width * 0.5 + (natural_w * scale_x) * 0.5
                else:
                    if natural_w <= target_width_fu and (natural_w / target_width_fu) >= 0.65:
                        gap = min(0.55 * upem, (target_width_fu - sum_adv) / n_gaps)
                        scale_x = 1.0
                    elif natural_w > target_width_fu:
                        min_gap = (0.025 * upem) if is_v4 else (0.06 * upem)
                        if sum_adv + n_gaps * min_gap <= target_width_fu:
                            gap = (target_width_fu - sum_adv) / n_gaps
                            scale_x = 1.0
                        else:
                            gap = min_gap
                            scale_x = target_width_fu / (sum_adv + n_gaps * gap)
                    else:
                        gap = nominal_word_gap
                        scale_x = 1.0
                    right_x = page_width - margin_x

                first_word_idx = len(map_words2)
                cur_right = right_x
                line_top, line_bot = float("inf"), float("-inf")
                line_left, line_right = float("inf"), float("-inf")
                line_word_boxes: list[tuple[float, float, float, float]] = []

                for (aid, wi, ttype_str, wt), (w_adv, w_steps) in zip(lwords, shaped):
                    readable_type, readable_txt = readable_by_coord.get((aid, wi), (ttype_str, wt))
                    scaled_adv = w_adv * scale_x
                    word_left_x = cur_right - scaled_adv
                    first_g_idx = len(map_glyphs)
                    pen_x = word_left_x
                    w_x0, w_y0, w_x1, w_y1 = float("inf"), float("inf"), float("-inf"), float("-inf")

                    mar_steps: list[MarGlyphStep] = []
                    m_x0, m_y0, m_x1, m_y1 = float("inf"), float("inf"), float("-inf"), float("-inf")
                    m_pen_x = 0.0
                    word_layer_spans: list[tuple[int, int, int]] = []

                    for layer_k, (gid, xa, xo, yo, rid) in enumerate(w_steps):
                        g_idx = intern_kfqpc_glyph(hb_f, gid, scale_x, pno)
                        g_unscaled_idx = g_idx if abs(scale_x - 1.0) < 0.005 else intern_kfqpc_glyph(hb_f, gid, 1.0, pno)

                        gx = pen_x + xo * scale_x
                        gy = baseline_y - yo
                        gb = glyph_entries[g_idx].bbox
                        if gb[2] > gb[0] and gb[3] > gb[1]:
                            w_x0 = min(w_x0, gx + gb[0])
                            w_y0 = min(w_y0, gy + gb[1])
                            w_x1 = max(w_x1, gx + gb[2])
                            w_y1 = max(w_y1, gy + gb[3])

                        ub = glyph_entries[g_unscaled_idx].bbox
                        mx = m_pen_x + xo
                        my = -yo
                        if ub[2] > ub[0] and ub[3] > ub[1]:
                            m_x0 = min(m_x0, mx + ub[0])
                            m_y0 = min(m_y0, my + ub[1])
                            m_x1 = max(m_x1, mx + ub[2])
                            m_y1 = max(m_y1, my + ub[3])

                        cs, ce = layer_k, layer_k + 1
                        if rid != 0:
                            word_layer_spans.append((cs, ce, rid))

                        map_glyphs.append(
                            MapGlyphPlacement(
                                glyph_idx=g_idx,
                                x=gx,
                                y=gy,
                                char_start=cs,
                                char_end=ce,
                                flags=0,
                                cluster_letter_count=1,
                            )
                        )
                        mar_steps.append(
                            MarGlyphStep(
                                glyph_idx=g_unscaled_idx,
                                x_advance=xa,
                                x_offset=xo,
                                y_offset=yo,
                                char_start=cs,
                                char_end=ce,
                                flags=0,
                                cluster_letter_count=1,
                            )
                        )
                        pen_x += xa * scale_x
                        m_pen_x += xa

                    sno_w, ano_w, wpos_w = aid // 1000, aid % 1000, wi + 1
                    if word_layer_spans:
                        v4_span_groups_map[(sno_w, ano_w, wpos_w)] = word_layer_spans

                    tcode = TOKEN_TYPE_CODE.get(readable_type, 0)
                    all_ayah_tokens.setdefault((sno_w, ano_w), []).append((wpos_w, readable_txt))
                    akey = sno_w * 1000 + ano_w
                    if pno not in page_ayah_bounds:
                        page_ayah_bounds[pno] = (akey, akey)
                    else:
                        lo_a, hi_a = page_ayah_bounds[pno]
                        page_ayah_bounds[pno] = (min(lo_a, akey), max(hi_a, akey))
                    if sno_w not in surah_page_bounds:
                        surah_page_bounds[sno_w] = [pno, pno]
                    else:
                        surah_page_bounds[sno_w][0] = min(surah_page_bounds[sno_w][0], pno)
                        surah_page_bounds[sno_w][1] = max(surah_page_bounds[sno_w][1], pno)

                    w_box = (
                        (word_left_x, baseline_y - p_asc, word_left_x + scaled_adv, baseline_y - p_desc)
                        if w_x0 == float("inf")
                        else (w_x0, w_y0, w_x1, w_y1)
                    )
                    line_top = min(line_top, w_box[1])
                    line_bot = max(line_bot, w_box[3])
                    line_left = min(line_left, w_box[0])
                    line_right = max(line_right, w_box[2])
                    line_word_boxes.append(w_box)
                    page_ayah_pairs.append((sno_w, ano_w))
                    for gl_idx_loop in range(first_g_idx, len(map_glyphs)):
                        gidx_gl = map_glyphs[gl_idx_loop].glyph_idx
                        glyph_hints.setdefault(gidx_gl, ("ayah_marker" if tcode == 1 else "word", False))
                    map_words2.append(
                        MapWord2(
                            surah_no=sno_w,
                            ayah_no=ano_w,
                            word_pos=wpos_w,
                            token_type=tcode,
                            waqf_code=0,
                            x=word_left_x,
                            y=baseline_y,
                            advance=scaled_adv,
                            box=w_box,
                            first_glyph_idx=first_g_idx,
                            glyph_count=len(w_steps),
                            text=readable_txt,
                        )
                    )
                    cur_right = word_left_x - gap * scale_x

                lit_top = line_top if line_top != float("inf") else baseline_y - p_asc
                lit_bot = line_bot if line_bot != float("-inf") else baseline_y - p_desc
                lit_left = line_left if line_left != float("inf") else margin_x
                lit_right = line_right if line_right != float("-inf") else page_width - margin_x
                top_sky, bot_sky = (
                    compute_line_16slice_skyline(line_word_boxes, lit_left, lit_right, lit_top, lit_bot)
                    if line_word_boxes
                    else ([lit_top] * 16, [lit_bot] * 16)
                )
                map_lines2.append(
                    MapLine2(
                        line_number=line_no,
                        line_type=ltype,
                        is_centered=is_centered,
                        surah_no=sno or (lwords[0][0] // 1000),
                        juz_no=juz_no,
                        hizb_no=hizb_no,
                        ink_top=lit_top,
                        ink_bottom=lit_bot,
                        content_left=lit_left,
                        content_right=lit_right,
                        first_word_idx=first_word_idx,
                        word_count=len(lwords),
                        top_skyline=top_sky,
                        bottom_skyline=bot_sky,
                    )
                )

            local_glyphs: list[MagGlyphEntry] = []
            local_hints: dict[int, tuple[str, bool]] = {}
            local_remap: dict[int, int] = {}
            local_map_glyphs: list[MapGlyphPlacement] = []
            for gl in map_glyphs:
                lidx = local_remap.get(gl.glyph_idx)
                if lidx is None:
                    lidx = len(local_glyphs)
                    local_remap[gl.glyph_idx] = lidx
                    local_glyphs.append(glyph_entries[gl.glyph_idx])
                    local_hints[lidx] = glyph_hints.get(gl.glyph_idx, ("word", False))
                local_map_glyphs.append(
                    MapGlyphPlacement(
                        glyph_idx=lidx,
                        x=gl.x,
                        y=gl.y,
                        char_start=gl.char_start,
                        char_end=gl.char_end,
                        flags=gl.flags,
                        cluster_letter_count=gl.cluster_letter_count,
                    )
                )

            page_marg = extract_page_marginalia(page_ayah_pairs, nav_ranges)
            (pages_dir / f"p{pno:03d}.mpage").write_bytes(
                encode_map2(quant, pno, page_width, page_height, map_lines2, map_words2, local_map_glyphs, page_marg, word_ref_mode=False, compress=True)
            )
            _, _, _, p_mag2_bytes = convert_glyphs_to_mag2(
                local_glyphs, [], quant=quant, upem=upem, ascender=ascender, descender=descender,
                glyph_token_hints=local_hints, compress=True,
            )
            (pages_dir / f"p{pno:03d}.glyphs.midad").write_bytes(p_mag2_bytes)

        legacy_mag = out_dir / "glyphs.midad"
        if legacy_mag.exists():
            legacy_mag.unlink()

        mas_bytes = b""
        if is_v4 and v4_span_groups_map:
            span_groups = [(s, a, wp, sp) for (s, a, wp), sp in sorted(v4_span_groups_map.items())]
            mas_bytes = encode_mas1(pua_script, text_sha256, span_groups)
            (out_dir / "spans.midad").write_bytes(mas_bytes)

        page_index = {
            "editionId": edition_id,
            "surahPages": {str(k): v for k, v in sorted(surah_page_bounds.items())},
            "pageAyahBounds": {str(pno): [lo, hi] for pno, (lo, hi) in sorted(page_ayah_bounds.items())},
        }
        (out_dir / "page_index.json").write_text(json.dumps(page_index, separators=(",", ":")))

        total_pages_bytes = sum(f.stat().st_size for f in pages_dir.glob("*.mpage"))
        total_page_glyphs_bytes = sum(f.stat().st_size for f in pages_dir.glob("*.glyphs.midad"))
        meta = {
            "format": "MIDAD2",
            "kind": "mushaf",
            "editionId": edition_id,
            "mushafCode": layout_code,
            "fontId": edition_id,
            "displayName": spec.display_name,
            "tradition": "uthmani",
            "scriptCode": pua_script,
            "pagedGlyphs": True,
            "pageCount": len(selected_pages),
            "unitsPerEm": upem,
            "ascender": ascender,
            "descender": descender,
            "ruledLines": False,
            "uniqueGlyphCount": len(glyph_entries),
            "cutLigatureCount": 0,
            "supportsTajweed": bool(is_v4),
            "textSha256": text_sha256,
            "sizes": {
                "glyphsBytes": total_page_glyphs_bytes,
                "pagesBytes": total_pages_bytes,
                "spansBytes": len(mas_bytes),
            },
        }
        (out_dir / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))

        ayah_out = REPO_ROOT / "packs" / "ayah" / edition_id
        if page_range is None:
            ayah_out.mkdir(parents=True, exist_ok=True)
            for ob in ("glyphs.midad", "runs.midad"):
                if (ayah_out / ob).exists():
                    (ayah_out / ob).unlink()
            ayah_mas_bytes = (
                encode_mas1("uthmani", readable_sha256, [(s, a, wp, sp) for (s, a, wp), sp in sorted(v4_span_groups_map.items())])
                if (is_v4 and v4_span_groups_map)
                else b""
            )
            if ayah_mas_bytes:
                (ayah_out / "spans.midad").write_bytes(ayah_mas_bytes)
            ayah_meta = {
                "format": "MIDAD1",
                "kind": "ayah",
                "fontId": edition_id,
                "displayName": spec.display_name,
                "tradition": "uthmani",
                "scriptCode": "uthmani",
                "sharedGlyphsMushaf": edition_id,
                "pagedGlyphs": True,
                "unitsPerEm": upem,
                "ascender": ascender,
                "descender": descender,
                "ayahCount": len(all_ayah_tokens),
                "uniqueWordCount": sum(len(v) for v in all_ayah_tokens.values()),
                "uniqueGlyphCount": len(glyph_entries),
                "cutLigatureCount": 0,
                "supportsTajweed": bool(is_v4),
                "scaleMultiplier": spec.scale_multiplier,
                "lineHeightMultiplier": spec.line_height_multiplier,
                "textSha256": readable_sha256,
                "sizes": {
                    "glyphsBytes": 0,
                    "runsBytes": 0,
                    "spansBytes": len(ayah_mas_bytes),
                },
            }
            (ayah_out / "meta.json").write_text(json.dumps(ayah_meta, indent=2, ensure_ascii=False))

    db.close()
    return meta


def compile_kfqpc_v1_mushaf(
    edition_id: str = "kfqpc_v1",
    page_range: range | list[int] | None = None,
    out_dir: Path | None = None,
) -> dict:
    return compile_kfqpc_mushaf(edition_id=edition_id, page_range=page_range, out_dir=out_dir)


def compile_ornaments_pack(out_dir: Path | None = None) -> dict:
    """Compile QuranApp decorative fonts (quran_common.ttf, suracon.ttf) into a shared MAG1 ornament pack."""
    if out_dir is None:
        out_dir = REPO_ROOT / "packs" / "ornaments"
    out_dir.mkdir(parents=True, exist_ok=True)

    glyphs_json_path = REPO_ROOT.parent / "khushu-data-api" / "archive" / "inventory" / "quran_metadata" / "quran_glyphs.json"
    glyphs_json = json.loads(glyphs_json_path.read_text()) if glyphs_json_path.exists() else {}

    qc_path = FONTS_BY_ID["quran_common"].resolved_path()
    sc_path = FONTS_BY_ID["suracon"].resolved_path()
    qc_font = hb.Font(hb.Face(hb.Blob.from_file_path(str(qc_path))))
    sc_font = hb.Font(hb.Face(hb.Blob.from_file_path(str(sc_path))))
    qc_upem = float(qc_font.face.upem)
    sc_upem = float(sc_font.face.upem)
    ext = qc_font.get_font_extents("rtl")
    pen = _make_draw_funcs()
    quant = 10

    entries: list[MagGlyphEntry] = []

    def add_char(hb_f: hb.Font, cp: int, font_upem: float, tag: int) -> int | None:
        gid = hb_f.get_nominal_glyph(cp)
        if gid is None or gid == 0:
            return None
        cmds: list[tuple] = []
        hb_f.draw_glyph(gid, pen, cmds)
        # Normalize suracon glyphs into quran_common UPEM if needed
        if abs(font_upem - qc_upem) > 1.0:
            s = qc_upem / font_upem
            cmds = _transform_cmds(cmds, s, 0.0, 0.0, s, 0.0, 0.0)
        idx = len(entries)
        entries.append(MagGlyphEntry((tag << 20) | cp, 100, cmds, compute_commands_bbox(cmds)))
        return idx

    bismillah_idx = add_char(qc_font, 0xFDFD, qc_upem, 1)
    title_frames = [
        idx for cp in range(0xE000, 0xE007)
        if (idx := add_char(qc_font, cp, qc_upem, 1)) is not None
    ]
    meccan_idx = add_char(qc_font, 0xE073, qc_upem, 1)
    medinan_idx = add_char(qc_font, 0xE075, qc_upem, 1)
    juz_icons: dict[str, int] = {}
    for j in range(1, 31):
        idx = add_char(qc_font, 0xE900 + (j - 1), qc_upem, 1)
        if idx is not None:
            juz_icons[str(j)] = idx

    surah_prefix_cp = 0xE903
    ch_meta = glyphs_json.get("chapter_icon", {})
    if "prefix" in ch_meta and ch_meta["prefix"]:
        surah_prefix_cp = ord(ch_meta["prefix"][0])
    surah_prefix_idx = add_char(sc_font, surah_prefix_cp, sc_upem, 2)

    surah_icons: dict[str, int] = {}
    by_surah = ch_meta.get("by_surah", {})
    for sno in range(1, 115):
        s_info = by_surah.get(str(sno))
        cp = ord(s_info["glyph"][0]) if s_info and s_info.get("glyph") else (0xE903 + sno)
        idx = add_char(sc_font, cp, sc_upem, 2)
        if idx is not None:
            surah_icons[str(sno)] = idx

    atoms, _g2, _c2, mag_bytes = convert_glyphs_to_mag2(
        entries, [], quant=quant, upem=qc_upem, ascender=float(ext.ascender), descender=float(ext.descender),
        glyph_token_hints={i: ("rub_el_hizb", False) for i in range(len(entries))}, compress=True,
    )
    (out_dir / "glyphs.midad").write_bytes(mag_bytes)
    qvo2_meta = compile_qvo2_pack(out_dir)
    index = {
        "format": "MIDAD2",
        "kind": "ornaments",
        "unitsPerEm": qc_upem,
        "ascender": float(ext.ascender),
        "descender": float(ext.descender),
        "bismillahGlyphIdx": bismillah_idx,
        "titleFrameGlyphIdx": title_frames[0] if title_frames else None,
        "titleFrameVariants": title_frames,
        "meccanGlyphIdx": meccan_idx,
        "medinanGlyphIdx": medinan_idx,
        "juzGlyphs": juz_icons,
        "surahPrefixGlyphIdx": surah_prefix_idx,
        "surahGlyphs": surah_icons,
        "uniqueGlyphCount": len(entries),
        "atomCount": len(atoms),
        "chromeQvo2": qvo2_meta,
        "sizes": {"glyphsBytes": len(mag_bytes), "qvo2Bytes": qvo2_meta["qvo2Bytes"]},
    }
    (out_dir / "index.json").write_text(json.dumps(index, indent=2))
    return index


def _transform_cmds(cmds: list[tuple], a: float, b: float, c: float, d: float, e: float, f: float) -> list[tuple]:
    out: list[tuple] = []
    def tx(x: float, y: float) -> tuple[float, float]:
        return (a * x + c * y + e, b * x + d * y + f)
    for cmd in cmds:
        op = cmd[0]
        if op in ("M", "L"):
            out.append((op, *tx(cmd[1], cmd[2])))
        elif op == "Q":
            out.append(("Q", *tx(cmd[1], cmd[2]), *tx(cmd[3], cmd[4])))
        elif op == "C":
            out.append(("C", *tx(cmd[1], cmd[2]), *tx(cmd[3], cmd[4]), *tx(cmd[5], cmd[6])))
        else:
            out.append(("Z",))
    return out


def _translate_cmds(cmds: list[tuple], dx: float, dy: float) -> list[tuple]:
    return _transform_cmds(cmds, 1.0, 0.0, 0.0, 1.0, dx, dy)


def _slice_line_words(
    ayah_ordered_words: dict[int, list[tuple[int, str, str]]],
    sa: int,
    sw: int,
    ea: int,
    ew: int | None,
) -> list[tuple[int, int, str, str]]:
    out: list[tuple[int, int, str, str]] = []
    for aid in sorted(k for k in ayah_ordered_words if sa <= k <= ea):
        for wi, tt, txt in ayah_ordered_words[aid]:
            if aid == sa and wi < sw:
                continue
            if aid == ea and ew is not None and wi > ew:
                continue
            out.append((aid, wi, tt, txt))
    return out


ALL_AYAH_FONTS = (
    "uthmani_hafs",
    "uthmani_hafs_v18",
    "dk_madina_v2",
    "dk_old_madina",
    "amiri_quran",
    "amiri_quran_colored",
    "me_quran",
    "dk_indopak",
    "indopak_nastaleeq",
    "kfgqpc_nastaleeq",
    "pdms_saleem",
    "al_qalam_taj",
    "noor_e_huda",
    "lpmq_indonesia",
    "noto_nastaliq_clean",
    "kfgqpc_uthman_taha",
    "scheherazade_clean",
    "noto_naskh_clean",
    "kfgqpc_warsh",
    "kfgqpc_qaloon",
    "kfgqpc_douri",
    "kfgqpc_shuba",
)

CORE_MUSHAFS = (
    ("dk_madina_v2", "qpc", "dk_madina_v2"),
    ("dk_old_madina", "qpc", "dk_old_madina"),
    ("uthmani_hafs", "qpc", "uthmani_hafs"),
    ("uthmani_hafs_v18", "qpc", "uthmani_hafs_v18"),
    ("indopak_13_dk", "indopak_13", "dk_indopak"),
    ("indopak_15_dk", "indopak_15", "dk_indopak"),
    ("indopak_16_dk", "indopak_16", "dk_indopak"),
    ("indopak_15_nastaleeq", "indopak_15", "indopak_nastaleeq"),
    ("madinah_warsh", "warsh_kfgqpc", "kfgqpc_warsh"),
    ("madinah_qaloon", "qaloon_kfgqpc", "kfgqpc_qaloon"),
    ("madinah_douri", "douri_kfgqpc", "kfgqpc_douri"),
    ("madinah_shuba", "shouba_kfgqpc", "kfgqpc_shuba"),
)


def write_pack_catalog() -> dict:
    packs_dir = REPO_ROOT / "packs"
    ayah_packs = []
    for meta_file in sorted((packs_dir / "ayah").glob("*/meta.json")):
        ayah_packs.append(json.loads(meta_file.read_text()))
    mushaf_packs = []
    for meta_file in sorted((packs_dir / "mushaf").glob("*/meta.json")):
        mushaf_packs.append(json.loads(meta_file.read_text()))
    orn_file = packs_dir / "ornaments" / "index.json"
    ornaments = json.loads(orn_file.read_text()) if orn_file.exists() else None
    study_file = packs_dir / "study" / "index.json"
    study = json.loads(study_file.read_text()) if study_file.exists() else None
    cat = {
        "format": "MIDAD2",
        "ayah": ayah_packs,
        "mushaf": mushaf_packs,
        "ornaments": ornaments,
        "study": study,
        "palettes": "palettes.json" if (packs_dir / "palettes.json").exists() else None,
    }
    (packs_dir / "catalog.json").write_text(json.dumps(cat, indent=2, ensure_ascii=False))
    return cat


def main() -> None:
    parser = argparse.ArgumentParser(description="Compile MIDAD2 Quran vector packs")
    parser.add_argument(
        "--mode",
        choices=("sample", "full", "ornaments", "kfqpc_sample"),
        default="sample",
        help="Compilation profile",
    )
    args = parser.parse_args()

    sc_res = compile_shared_script_tables()
    print(f"  Scripts [MST1]: {len(sc_res)} scripts, {sum(v['bytes'] for v in sc_res.values()) // 1024}KB")
    oi = compile_ornaments_pack()
    print(f"  Ornaments: glyphs={oi['uniqueGlyphCount']} mag2={oi['sizes']['glyphsBytes']//1024}KB qvo2={oi['sizes']['qvo2Bytes']//1024}KB")
    if args.mode == "ornaments":
        write_pack_catalog()
        return

    print("Compiling Ayah packs (MAG2 + MAR2)...")
    for fid in ALL_AYAH_FONTS:
        m = compile_ayah_pack(fid)
        print(
            f"  Ayah [{fid:20s}]: glyphs={m['uniqueGlyphCount']:4d} atoms={m['atomCount']:4d} "
            f"sclx={m['sclxMorphCount']:3d} cuts={m['cutLigatureCount']:3d} "
            f"mag={m['sizes']['glyphsBytes']//1024}KB mar={m['sizes']['runsBytes']//1024}KB"
        )

    pages = None if args.mode == "full" else [1, 2, 3, 42, 604]
    if args.mode in ("sample", "full"):
        print(f"Compiling Mushaf packs ({'ALL PAGES' if pages is None else f'sample {pages}'})...")
        for eid, mcode, fid in CORE_MUSHAFS:
            mm = compile_mushaf_pack(eid, mcode, fid, page_range=pages)
            print(
                f"  Mushaf [{eid:22s}]: pages={mm['pageCount']:3d} glyphs={mm['uniqueGlyphCount']:5d} atoms={mm['atomCount']:4d} "
                f"mag={mm['sizes']['glyphsBytes']//1024}KB pages={mm['sizes']['pagesBytes']//1024}KB"
            )
        km = compile_kfqpc_mushaf("kfqpc_v1", page_range=pages)
        print(
            f"  Mushaf [{'kfqpc_v1':22s}]: pages={km['pageCount']:3d} glyphs={km['uniqueGlyphCount']:5d} "
            f"mag={km['sizes']['glyphsBytes']//1024}KB pages={km['sizes']['pagesBytes']//1024}KB"
        )
        km4 = compile_kfqpc_mushaf("kfqpc_v4", page_range=pages)
        print(
            f"  Mushaf [{'kfqpc_v4':22s}]: pages={km4['pageCount']:3d} glyphs={km4['uniqueGlyphCount']:5d} "
            f"mag={km4['sizes']['glyphsBytes']//1024}KB pages={km4['sizes']['pagesBytes']//1024}KB spans={km4['sizes']['spansBytes']//1024}KB"
        )
        qvp_pages = list(range(1, 605)) if args.mode == "full" else [1, 2, 3, 42, 604]
        cm = compile_qvp_class_a_sample(qvp_pages)
        print(f"  Class A [madani_1441]: pages={cm['pageCount']} glyphs={cm['uniqueGlyphCount']} atoms={cm['atomCount']} mag={cm['sizes']['glyphsBytes']//1024}KB")
    elif args.mode == "kfqpc_sample":
        km = compile_kfqpc_mushaf("kfqpc_v1", page_range=[1, 2, 3, 42, 604])
        km4 = compile_kfqpc_mushaf("kfqpc_v4", page_range=[1, 2, 3, 42, 604])
        print(f"  Mushaf [kfqpc_v1]: pages={km['pageCount']} glyphs={km['uniqueGlyphCount']}")
        print(f"  Mushaf [kfqpc_v4]: pages={km4['pageCount']} glyphs={km4['uniqueGlyphCount']}")

    write_pack_catalog()


if __name__ == "__main__":
    main()
