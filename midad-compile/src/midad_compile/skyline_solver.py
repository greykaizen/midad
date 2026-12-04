"""Phase 3 Typographic Geometry & Chrome Compiler:
- 16-slice top/bottom word & line skylines
- Vertical jigsaw edge kerning + automated ink-collision Force repair
- Typst-style optical margin protrusion for Ayah rosettes & trailing punctuation
- Perceptually uniform OKLCH palette calibrator (WCAG AA ink contrast across 5 themes)
- QVO2 Illuminated Mushaf Chrome Compiler (114 calligraphic Surah SVG headers + QVO/TTF medallions)
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from .codec_writer import (
    ByteWriter,
    MapMarginalia,
    compute_commands_bbox,
    write_mtx_contours,
    zstd_compress_payload,
)
from .font_catalog import ASSETS_DIR, FONTS_BY_ID, KHUSHU_QURAN_CORE_DB, REPO_ROOT
from .ligature_cutter import cu2qu_reduce

_OPTICAL_TAIL_CHARS = frozenset("\u06dd\u06d6\u06d7\u06d8\u06d9\u06da\u06db\u06dc\u0615\u0627\u0671")

# ---------------------------------------------------------------------------
# 1. Perceptually uniform OKLCH -> sRGB palette generator (WCAG AA >= 4.5:1)
# ---------------------------------------------------------------------------

def _oklch_to_srgb_hex(L: float, C: float, h_deg: float) -> str:
    h = math.radians(h_deg)
    a = C * math.cos(h)
    b = C * math.sin(h)
    l_ = L + 0.3963377774 * a + 0.2158037573 * b
    m_ = L - 0.1055613458 * a - 0.0638541728 * b
    s_ = L - 0.0894841775 * a - 1.2914855480 * b
    l3, m3, s3 = l_ ** 3, m_ ** 3, s_ ** 3
    r_lin = +4.0767416621 * l3 - 3.3077115913 * m3 + 0.2309699292 * s3
    g_lin = -1.2684380046 * l3 + 2.6097574011 * m3 - 0.3413193965 * s3
    b_lin = -0.0041960863 * l3 - 0.7034186147 * m3 + 1.7076147010 * s3

    def gam(u: float) -> int:
        u = max(0.0, min(1.0, u))
        s = 12.92 * u if u <= 0.0031308 else 1.055 * (u ** (1.0 / 2.4)) - 0.055
        return max(0, min(255, int(round(s * 255.0))))

    return f"#{gam(r_lin):02X}{gam(g_lin):02X}{gam(b_lin):02X}"


def _rel_lum(hex_str: str) -> float:
    h = hex_str.lstrip("#")
    r, g, b = int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0
    def lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def wcag_contrast(hex_a: str, hex_b: str) -> float:
    la, lb = _rel_lum(hex_a), _rel_lum(hex_b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def build_oklch_palettes() -> dict:
    """Build perceptually balanced 5 theme presets + Tajweed & Two-Tone Harakat colors."""
    themes = {
        "WARM_PAPER": {
            "bg": _oklch_to_srgb_hex(0.962, 0.018, 82.0),
            "ink": _oklch_to_srgb_hex(0.220, 0.025, 65.0),
            "harakat": _oklch_to_srgb_hex(0.460, 0.090, 48.0),
            "chrome": _oklch_to_srgb_hex(0.560, 0.110, 75.0),
            "isDark": False,
        },
        "CRISP_WHITE": {
            "bg": "#FFFFFF",
            "ink": _oklch_to_srgb_hex(0.180, 0.010, 260.0),
            "harakat": _oklch_to_srgb_hex(0.420, 0.080, 240.0),
            "chrome": _oklch_to_srgb_hex(0.520, 0.120, 155.0),
            "isDark": False,
        },
        "SEPIA_AGED": {
            "bg": _oklch_to_srgb_hex(0.905, 0.042, 78.0),
            "ink": _oklch_to_srgb_hex(0.240, 0.045, 55.0),
            "harakat": _oklch_to_srgb_hex(0.410, 0.115, 32.0),
            "chrome": _oklch_to_srgb_hex(0.500, 0.105, 72.0),
            "isDark": False,
        },
        "AMOLED_DARK": {
            "bg": "#000000",
            "ink": _oklch_to_srgb_hex(0.925, 0.010, 90.0),
            "harakat": _oklch_to_srgb_hex(0.760, 0.095, 78.0),
            "chrome": _oklch_to_srgb_hex(0.780, 0.130, 82.0),
            "isDark": True,
        },
        "EMERALD_NIGHT": {
            "bg": _oklch_to_srgb_hex(0.185, 0.035, 162.0),
            "ink": _oklch_to_srgb_hex(0.920, 0.020, 140.0),
            "harakat": _oklch_to_srgb_hex(0.770, 0.115, 152.0),
            "chrome": _oklch_to_srgb_hex(0.790, 0.125, 88.0),
            "isDark": True,
        },
    }
    # Light-mode and Dark-mode Tajweed rules calibrated around constant OKLCH lightness & distinct hue angles
    light_rules = {
        1: _oklch_to_srgb_hex(0.53, 0.16, 148.0),  # Ghunnah emerald
        2: _oklch_to_srgb_hex(0.49, 0.17, 255.0),  # Qalqalah cobalt
        3: _oklch_to_srgb_hex(0.57, 0.17, 45.0),   # Iqlab amber-orange
        4: _oklch_to_srgb_hex(0.51, 0.19, 345.0),  # Idgham magenta
        5: _oklch_to_srgb_hex(0.50, 0.19, 25.0),   # Idgham w/o ghunnah crimson
        6: _oklch_to_srgb_hex(0.56, 0.14, 92.0),   # Ikhfa ochre
        7: _oklch_to_srgb_hex(0.52, 0.13, 195.0),  # Madd normal teal
        8: _oklch_to_srgb_hex(0.46, 0.19, 300.0),  # Madd necessary purple
        9: _oklch_to_srgb_hex(0.55, 0.02, 250.0),  # Laam shamsiyah cool slate
        10: _oklch_to_srgb_hex(0.62, 0.02, 250.0), # Silent muted slate
    }
    dark_rules = {
        1: _oklch_to_srgb_hex(0.76, 0.15, 150.0),
        2: _oklch_to_srgb_hex(0.74, 0.14, 248.0),
        3: _oklch_to_srgb_hex(0.78, 0.16, 52.0),
        4: _oklch_to_srgb_hex(0.75, 0.17, 345.0),
        5: _oklch_to_srgb_hex(0.74, 0.18, 25.0),
        6: _oklch_to_srgb_hex(0.82, 0.15, 95.0),
        7: _oklch_to_srgb_hex(0.77, 0.13, 192.0),
        8: _oklch_to_srgb_hex(0.75, 0.17, 300.0),
        9: _oklch_to_srgb_hex(0.68, 0.02, 250.0),
        10: _oklch_to_srgb_hex(0.58, 0.02, 250.0),
    }
    return {
        "themes": {
            k: {**v, "contrast": round(wcag_contrast(v["ink"], v["bg"]), 2)}
            for k, v in themes.items()
        },
        "tajweedLight": {str(k): v for k, v in light_rules.items()},
        "tajweedDark": {str(k): v for k, v in dark_rules.items()},
    }


# ---------------------------------------------------------------------------
# 2. Skyline Envelope, Jigsaw Pair Kerning, Collision Repair & Optical Margin
# ---------------------------------------------------------------------------

def compute_word_vertical_strip(
    tight_box: tuple[float, float, float, float],
    word_adv: float,
    ascender: float,
    descender: float,
    bins: int = 8,
) -> tuple[list[float], list[float]]:
    """Compute per-band horizontal left/right ink bounds for jigsaw kerning (returns (left_edges, right_edges))."""
    x0, y0, x1, y1 = tight_box
    if x1 <= x0 or y1 <= y0:
        return [0.0] * bins, [word_adv] * bins
    top = min(y0, -ascender)
    bot = max(y1, -descender)
    span_y = max(1.0, bot - top)
    lefts = [word_adv] * bins
    rights = [0.0] * bins
    for b in range(bins):
        by0 = top + (b / bins) * span_y
        by1 = top + ((b + 1) / bins) * span_y
        if by1 >= y0 and by0 <= y1:
            lefts[b] = min(lefts[b], x0)
            rights[b] = max(rights[b], x1)
    return lefts, rights


def compute_line_16slice_skyline(
    word_boxes: list[tuple[float, float, float, float]],
    c_left: float,
    c_right: float,
    ink_top: float,
    ink_bottom: float,
    bins: int = 16,
) -> tuple[list[float], list[float]]:
    """Compute 16 horizontal slices of top/bottom ink skyline across a line."""
    top_sky = [ink_bottom] * bins
    bot_sky = [ink_top] * bins
    span_x = max(1.0, c_right - c_left)
    for x0, y0, x1, y1 in word_boxes:
        if x1 <= x0 or y1 <= y0:
            continue
        b0 = max(0, min(bins - 1, int((x0 - c_left) / span_x * bins)))
        b1 = max(0, min(bins - 1, int((x1 - c_left) / span_x * bins)))
        for b in range(b0, b1 + 1):
            top_sky[b] = min(top_sky[b], y0)
            bot_sky[b] = max(bot_sky[b], y1)
    # Fill any gaps between words with smooth neutral band center
    for b in range(bins):
        if top_sky[b] > bot_sky[b]:
            mid = 0.5 * (ink_top + ink_bottom)
            top_sky[b] = mid
            bot_sky[b] = mid
    return top_sky, bot_sky


def compute_optical_protrusion_fu(text: str, token_type: int, tight_box: tuple[float, float, float, float]) -> float:
    """Compute Typst-style margin overhang protrusion (font units) for terminal marks & medallions."""
    w = max(0.0, tight_box[2] - tight_box[0])
    if w <= 0.0:
        return 0.0
    if token_type == 1:  # ayah_marker rosette
        return w * 0.14
    if token_type == 2 or any(ch in _OPTICAL_TAIL_CHARS for ch in text[-2:]):
        return min(w * 0.10, 90.0)
    return 0.0


def repair_line_word_positions(
    word_boxes: list[tuple[float, float, float, float]],
    min_gap_fu: float,
) -> list[float]:
    """Return horizontal dx shifts (in LTR-sorted or RTL-ordered pair checks) ensuring >= min_gap_fu clearance."""
    n = len(word_boxes)
    if n < 2:
        return [0.0] * n
    shifts = [0.0] * n
    # Words in RTL order: i-1 sits to the RIGHT of i. Check x0[i-1] >= x1[i] + min_gap_fu
    for _ in range(4):
        moved = False
        for i in range(1, n):
            prev_x0 = word_boxes[i - 1][0] + shifts[i - 1]
            prev_y0, prev_y1 = word_boxes[i - 1][1], word_boxes[i - 1][3]
            cur_x1 = word_boxes[i][2] + shifts[i]
            cur_y0, cur_y1 = word_boxes[i][1], word_boxes[i][3]
            y_overlap = (min(prev_y1, cur_y1) - max(prev_y0, cur_y0)) > 1.0
            if not y_overlap:
                continue
            clearance = prev_x0 - cur_x1
            if clearance < min_gap_fu:
                need = min_gap_fu - clearance
                # Push cur left by `need` (and propagate to subsequent left words to prevent cascade)
                for j in range(i, n):
                    shifts[j] -= need
                moved = True
        if not moved:
            break
    return shifts


def extract_page_marginalia(
    page_words: list[tuple[int, int]],  # [(surah, ayah), ...] on this page
    nav_ranges: list[tuple[str, int, int, int]] | None = None,
) -> list[MapMarginalia]:
    """Identify Juz/Hizb/Rub/Manzil marginalia markers starting on this page."""
    if not page_words or not nav_ranges:
        return []
    ayahs_on_page = {s * 1000 + a for s, a in page_words}
    out: list[MapMarginalia] = []
    kind_code = {"rub": 1, "ruku": 2, "sajdah": 3, "juz": 4, "manzil": 5, "hizb": 1}
    seen: set[tuple[int, int]] = set()
    for kind_str, unit_no, sub_q, start_aid in nav_ranges:
        if start_aid in ayahs_on_page:
            kc = kind_code.get(kind_str, 1)
            if (kc, unit_no) not in seen:
                seen.add((kc, unit_no))
                out.append(
                    MapMarginalia(
                        kind=kc,
                        unit_no=unit_no,
                        sub_quarter=sub_q,
                        anchor_line=1,
                        surah=start_aid // 1000,
                        ayah=start_aid % 1000,
                    )
                )
    return out


# ---------------------------------------------------------------------------
# 3. SVG Path Parser + QVO2 Chrome Pack Compiler
# ---------------------------------------------------------------------------

_SVG_CMD_RE = re.compile(r"([MLQCHVZmlqchvz])|(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)")


def parse_svg_path_d(d: str, target_width: float = 1000.0) -> tuple[list[tuple], tuple[float, float, float, float]]:
    """Parse an SVG `<path d="..."/>` string into absolute Y-down quadratic M/L/Q/Z commands."""
    tokens = [m.group(0) for m in _SVG_CMD_RE.finditer(d)]
    raw_cmds: list[tuple] = []
    cmd = "M"
    i = 0
    cx = cy = sx = sy = 0.0

    def num() -> float:
        nonlocal i
        v = float(tokens[i]); i += 1
        return v

    while i < len(tokens):
        tok = tokens[i]
        if tok.isalpha():
            cmd = tok
            i += 1
            if cmd in ("Z", "z"):
                raw_cmds.append(("Z",))
                cx, cy = sx, sy
            continue
        is_rel = cmd.islower()
        uc = cmd.upper()
        if uc == "M":
            x, y = num(), num()
            if is_rel:
                x += cx; y += cy
            raw_cmds.append(("M", x, y))
            cx, cy = x, y
            sx, sy = x, y
            cmd = "l" if is_rel else "L"
        elif uc == "L":
            x, y = num(), num()
            if is_rel:
                x += cx; y += cy
            raw_cmds.append(("L", x, y))
            cx, cy = x, y
        elif uc == "H":
            x = num() + (cx if is_rel else 0.0)
            raw_cmds.append(("L", x, cy))
            cx = x
        elif uc == "V":
            y = num() + (cy if is_rel else 0.0)
            raw_cmds.append(("L", cx, y))
            cy = y
        elif uc == "Q":
            qx, qy, ex, ey = num(), num(), num(), num()
            if is_rel:
                qx += cx; qy += cy; ex += cx; ey += cy
            raw_cmds.append(("Q", qx, qy, ex, ey))
            cx, cy = ex, ey
        elif uc == "C":
            c1x, c1y, c2x, c2y, ex, ey = num(), num(), num(), num(), num(), num()
            if is_rel:
                c1x += cx; c1y += cy; c2x += cx; c2y += cy; ex += cx; ey += cy
            raw_cmds.append(("C", c1x, c1y, c2x, c2y, ex, ey))
            cx, cy = ex, ey
        else:
            i += 1

    bb = compute_commands_bbox(raw_cmds)
    src_w = max(1e-3, bb[2] - bb[0])
    scale = target_width / src_w
    norm_cmds: list[tuple] = []
    for c in raw_cmds:
        op = c[0]
        if op in ("M", "L"):
            norm_cmds.append((op, (c[1] - bb[0]) * scale, (c[2] - bb[1]) * scale))
        elif op == "Q":
            norm_cmds.append(("Q", (c[1] - bb[0]) * scale, (c[2] - bb[1]) * scale, (c[3] - bb[0]) * scale, (c[4] - bb[1]) * scale))
        elif op == "C":
            norm_cmds.append(("C", (c[1] - bb[0]) * scale, (c[2] - bb[1]) * scale, (c[3] - bb[0]) * scale, (c[4] - bb[1]) * scale, (c[5] - bb[0]) * scale, (c[6] - bb[1]) * scale))
        else:
            norm_cmds.append(("Z",))
    q_cmds = cu2qu_reduce(norm_cmds, max_err_fu=0.18)
    return q_cmds, compute_commands_bbox(q_cmds)


@dataclass
class Qvo2Item:
    key: str
    kind: int  # 1=SURAH_CALLIGRAPHY, 2=HEADER_FRAME, 3=BORDER_CORNER, 4=BISMILLAH, 5=MEDALLION
    bbox: tuple[float, float, float, float]
    commands: list[tuple]


def compile_qvo2_pack(out_dir: Path | None = None) -> dict:
    """Compile illuminated QVO2 vector chrome (`chrome.qvo2`) from QUL/quran.ws Surah SVGs & ornaments."""
    if out_dir is None:
        out_dir = REPO_ROOT / "packs" / "ornaments"
    out_dir.mkdir(parents=True, exist_ok=True)
    quant = 10
    items: list[Qvo2Item] = []

    svg_dir = ASSETS_DIR / "qvp_external" / "full_pages" / "surah-names" / "svg"
    for sno in range(1, 115):
        svg_file = svg_dir / f"{sno:03d}.svg"
        if not svg_file.exists():
            continue
        txt = svg_file.read_text("utf-8")
        ds = re.findall(r'<path[^>]*\sd="([^"]+)"', txt)
        if not ds:
            continue
        merged_cmds: list[tuple] = []
        for d in ds:
            cmds, _ = parse_svg_path_d(d, target_width=1000.0)
            merged_cmds.extend(cmds)
        if merged_cmds:
            items.append(Qvo2Item(f"surah_{sno:03d}", 1, compute_commands_bbox(merged_cmds), merged_cmds))

    # Extract real KFGQPC ornamental Rub al-Hizb medallion from 042.qvp when available, else geometric 8-fold star
    rub_cmds: list[tuple] = []
    q42_p = ASSETS_DIR / "qvp_external" / "full_pages" / "042.qvp"
    if q42_p.exists():
        try:
            from .qvp_reader import decode_qvp
            q42 = decode_qvp(q42_p.read_bytes())
            for dec in q42.decorations:
                if dec.kind == 3 and dec.path_count > 0:
                    ps = q42.paths[dec.first_path : dec.first_path + dec.path_count]
                    for p_it in ps:
                        rub_cmds.extend(p_it.commands)
                    break
        except Exception:
            rub_cmds = []
    if rub_cmds:
        # Normalize real QVP medallion to [0..200] box with clean scale
        rbb = compute_commands_bbox(rub_cmds)
        rw = max(1e-3, rbb[2] - rbb[0])
        rh = max(1e-3, rbb[3] - rbb[1])
        rs = 200.0 / max(rw, rh)
        norm_rub: list[tuple] = []
        for cmd in rub_cmds:
            if cmd[0] in ("M", "L"):
                norm_rub.append((cmd[0], (cmd[1] - rbb[0]) * rs, (cmd[2] - rbb[1]) * rs))
            elif cmd[0] == "Q":
                norm_rub.append(("Q", (cmd[1] - rbb[0]) * rs, (cmd[2] - rbb[1]) * rs, (cmd[3] - rbb[0]) * rs, (cmd[4] - rbb[1]) * rs))
            elif cmd[0] == "C":
                norm_rub.append(("C", (cmd[1] - rbb[0]) * rs, (cmd[2] - rbb[1]) * rs, (cmd[3] - rbb[0]) * rs, (cmd[4] - rbb[1]) * rs, (cmd[5] - rbb[0]) * rs, (cmd[6] - rbb[1]) * rs))
            else:
                norm_rub.append(("Z",))
        rub_cmds = norm_rub
    else:
        import math
        oct_r = 100.0
        for rot in (0.0, math.pi / 4.0):
            pts_r = []
            for k in range(4):
                ang = rot + k * (math.pi / 2.0) + (math.pi / 4.0)
                pts_r.append((oct_r + oct_r * 0.92 * math.cos(ang), oct_r + oct_r * 0.92 * math.sin(ang)))
            rub_cmds.extend([("M", *pts_r[0]), ("L", *pts_r[1]), ("L", *pts_r[2]), ("L", *pts_r[3]), ("Z",)])
    items.append(Qvo2Item("rub_el_hizb_star", 5, compute_commands_bbox(rub_cmds), rub_cmds))

    # Rich double-filigree arabesque corner rosette & page crown medallion for Mushaf frames
    corner_cmds: list[tuple] = [
        ("M", 0.0, 0.0), ("L", 220.0, 0.0), ("Q", 175.0, 22.0, 145.0, 20.0),
        ("L", 52.0, 20.0), ("Q", 32.0, 20.0, 20.0, 52.0), ("L", 20.0, 145.0),
        ("Q", 22.0, 175.0, 0.0, 220.0), ("Z",),
        ("M", 36.0, 36.0), ("Q", 74.0, 36.0, 92.0, 58.0), ("Q", 58.0, 62.0, 58.0, 92.0),
        ("Q", 36.0, 74.0, 36.0, 36.0), ("Z",),
    ]
    items.append(Qvo2Item("page_corner_finial", 3, compute_commands_bbox(corner_cmds), corner_cmds))

    crown_cmds: list[tuple] = [
        ("M", 100.0, 10.0), ("Q", 132.0, 28.0, 170.0, 34.0), ("Q", 140.0, 62.0, 150.0, 95.0),
        ("Q", 118.0, 80.0, 100.0, 110.0), ("Q", 82.0, 80.0, 50.0, 95.0),
        ("Q", 60.0, 62.0, 30.0, 34.0), ("Q", 68.0, 28.0, 100.0, 10.0), ("Z",),
    ]
    items.append(Qvo2Item("page_crown_medallion", 5, compute_commands_bbox(crown_cmds), crown_cmds))

    body = ByteWriter()
    body.u32(len(items))
    for it in items:
        body.write_str(it.key)
        body.u8(it.kind)
        for v in it.bbox:
            body.zigzag(int(round(v * quant)))
        write_mtx_contours(body, it.commands, quant)

    raw = body.finish()
    comp, _ = zstd_compress_payload(raw)
    hdr = ByteWriter()
    hdr.buf.extend(b"QVO2")
    hdr.u16(2)
    hdr.u16(2)  # zstdCompressed flag bit
    hdr.u16(quant)
    hdr.buf.extend(comp)
    qvo2_bytes = hdr.finish()
    (out_dir / "chrome.qvo2").write_bytes(qvo2_bytes)

    pal = build_oklch_palettes()
    (REPO_ROOT / "packs" / "palettes.json").write_text(json.dumps(pal, indent=2, ensure_ascii=False))
    return {
        "qvo2Items": len(items),
        "surahCalligraphy": sum(1 for i in items if i.kind == 1),
        "qvo2Bytes": len(qvo2_bytes),
        "palettesThemes": len(pal["themes"]),
    }
