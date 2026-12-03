"""MIDAD v3 Pack Compiler & Upgrader (MAG3, MAR3, MAP3, MST2, MJUZ + JBIG2 MasterAtomPool).

Upgrades v2 vector packs into v3 SoA + curve-refitted + cross-page clustered packs and writes
compact 30-Juz streamable chunks (`MJUZ`) for Class A (`madani_1441`) & Class C (`kfqpc_v1`, `kfqpc_v4`).
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import time
from pathlib import Path

from .atom_clusterer import MasterAtomPool
from .codec_reader import (
    DecodedAtom,
    DecodedMag2,
    decode_mag_any,
    decode_map_any,
    decode_mar_any,
    decode_mst1,
)
from .codec_writer import (
    MagAtom,
    MagAtomRef,
    MagCutLigature,
    MagGlyph2Entry,
    MagSclxDeltas,
    MapGlyphPlacement,
    MapLine2,
    MapMarginalia,
    MapWord2,
    MarAyahEntry2,
    MarGlyphStep,
    MarUniqueWord2,
    compute_commands_bbox,
)
from .curve_refit import refit_outline_commands
from .font_catalog import ASSETS_DIR, REPO_ROOT
from .slug_packer import compile_slg1_for_pack_dir
from .v3_codec import (
    Mag3AtomRef,
    encode_mag3,
    encode_map3,
    encode_mar3,
    encode_mjuz,
    encode_mst2,
)

PACKS_DIR = REPO_ROOT / "packs"


def compile_shared_mst2_tables(packs_dir: Path = PACKS_DIR) -> dict[str, dict]:
    """Build MST2 shared script tables containing canonical UTF-8 strings + full Ayah token skeletons."""
    scripts_dir = packs_dir / "scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(ASSETS_DIR / "s0_canonical.db")
    out: dict[str, dict] = {}
    ttype_map = {"word": 0, "ayah_marker": 1, "waqf_sign": 2, "sajdah": 3, "rub_el_hizb": 4}

    for sc, sha in db.execute("SELECT script_code, text_sha256 FROM scripts ORDER BY script_code"):
        seen: dict[str, int] = {}
        uniq: list[str] = []
        for (txt,) in db.execute("SELECT DISTINCT text FROM words WHERE script_code=? ORDER BY text", (sc,)):
            if txt not in seen:
                seen[txt] = len(uniq)
                uniq.append(txt)

        # Collect canonical Ayah token sequence (stringIdx, tokenType, waqfCode) once per script
        by_ayah: dict[tuple[int, int], list[tuple[int, int, int]]] = {}
        for surah, ayah, tt, txt, wcode in db.execute(
            "SELECT surah_no, ayah_no, token_type, text, waqf_code FROM words WHERE script_code=? ORDER BY ayah_id, word_index",
            (sc,),
        ):
            by_ayah.setdefault((surah, ayah), []).append((seen[txt], ttype_map.get(tt, 0), int(wcode)))
        skel = [(s, a, toks) for (s, a), toks in sorted(by_ayah.items())]
        mst2_bytes = encode_mst2(sc, sha, uniq, skel, compress=True)
        (scripts_dir / f"{sc}.mst2").write_bytes(mst2_bytes)
        out[sc] = {"count": len(uniq), "ayahs": len(skel), "bytes": len(mst2_bytes)}
    db.close()
    return out


def _mag2_to_v3_inputs(
    mg: DecodedMag2,
    *,
    quant: int,
    upem: float,
    allow_refit: bool,
    refit_tol: float | None = None,
) -> tuple[list[MagAtom], list[MagGlyph2Entry], list[MagCutLigature]]:
    atoms_out: list[MagAtom] = []
    for a in mg.atoms:
        cmds = a.commands
        if allow_refit and cmds and len(cmds) > 8:
            cmds = refit_outline_commands(cmds, upem=upem, quant=quant, max_err_upm=refit_tol)
        atoms_out.append(MagAtom(a.kind, a.winding_meta, compute_commands_bbox(cmds) if cmds else a.bbox, cmds))

    glyphs_out: list[MagGlyph2Entry] = []
    for i, g in enumerate(mg.glyphs):
        refs = [MagAtomRef(ai, ox, oy, sh) for ai, ox, oy, sh in mg.glyph_atom_refs[i]]
        sd_raw = mg.sclx_deltas[i] if i < len(mg.sclx_deltas) else None
        sd = (
            MagSclxDeltas(sd_raw["adv50"], sd_raw["adv100"], sd_raw["adv200"], sd_raw["d50"], sd_raw["d200"])
            if sd_raw is not None
            else None
        )
        glyphs_out.append(MagGlyph2Entry(g.native_gid, g.variant_tag, g.bbox, refs, sd))

    cuts_out = [MagCutLigature(gi, [pc for _, pc in pcs]) for gi, pcs in mg.cut_ligatures]
    return atoms_out, glyphs_out, cuts_out


def _upgrade_mar_file(
    runs_path: Path,
    *,
    quant: int,
    mst2_by_script: dict[str, dict],
) -> tuple[bytes, int]:
    mr = decode_mar_any(runs_path.read_bytes())
    sc = mr["scriptCode"]
    mst2 = mst2_by_script.get(sc)
    str_to_idx = {s: i for i, s in enumerate(mst2["strings"])} if mst2 else {}
    can_share_str = bool(mst2) and all(u["text"] in str_to_idx for u in mr["uniqueWords"])

    uws: list[MarUniqueWord2] = []
    idx_by_str: dict[int, int] = {}
    for ui, u in enumerate(mr["uniqueWords"]):
        s_idx = str_to_idx[u["text"]] if can_share_str else u["string_idx"]
        if s_idx >= 0 and s_idx not in idx_by_str:
            idx_by_str[s_idx] = ui
        uws.append(
            MarUniqueWord2(
                text=u["text"],
                advance=u["advance"],
                tight_box=u["bbox"],
                steps=[
                    MarGlyphStep(
                        st["glyph_idx"],
                        st["x_advance"],
                        st["x_offset"],
                        st["y_offset"],
                        st["char_start"],
                        st["char_end"],
                        st["flags"],
                        st["cluster_letter_count"],
                    )
                    for st in u["steps"]
                ],
                string_idx=s_idx,
                elasticity=u["elasticity"],
                ss01_alt_idx=u["ss01_alt_idx"],
            )
        )

    ays = [MarAyahEntry2(a["surah"], a["ayah"], a["tokens"]) for a in mr["ayahs"]]
    # Safely omit redundant Ayah token stream only when MST2 skeleton reconstructs 1:1 identically!
    omit_skel = False
    if can_share_str and mst2 and mst2.get("skeleton") and len(mst2["skeleton"]) == len(ays):
        omit_skel = all(
            a["surah"] == s_no
            and a["ayah"] == a_no
            and len(a["tokens"]) == len(stoks)
            and all(
                tok[0] == idx_by_str.get(si, -1) and tok[1] == tt and tok[2] == wf
                for tok, (si, tt, wf) in zip(a["tokens"], stoks)
            )
            for a, (s_no, a_no, stoks) in zip(mr["ayahs"], mst2["skeleton"])
        )

    out_bytes = encode_mar3(
        quant,
        mr["fontId"],
        sc,
        mr["textSha256"],
        uws,
        ays,
        use_shared_strings=can_share_str,
        has_elasticity=True,
        omit_ayah_tokens=omit_skel,
        compress=True,
    )
    runs_path.write_bytes(out_bytes)
    return out_bytes, len(out_bytes)


def upgrade_class_b_pack_v3(pack_dir: Path, mst2_by_script: dict[str, dict], *, is_mushaf: bool) -> dict:
    """Upgrade a Class B Ayah or Mushaf pack cleanly in-place to v3 (MAG3 + MAR3 + MAP3)."""
    meta_path = pack_dir / "meta.json"
    meta = json.loads(meta_path.read_text())
    if meta.get("format") == "MIDAD3":
        return meta
    upem = float(meta["unitsPerEm"])
    mg = decode_mag_any((pack_dir / "glyphs.midad").read_bytes())
    has_sclx = any(sd is not None for sd in mg.sclx_deltas)
    quant = (5 if has_sclx else 4) if upem >= 900.0 else 40
    # Keep SCLX point counts untouched when morph deltas exist; prune smooth curves cleanly on all non-SCLX glyphs
    atoms_v3, glyphs_v3, cuts_v3 = _mag2_to_v3_inputs(
        mg, quant=quant, upem=upem, allow_refit=(not has_sclx), refit_tol=min(0.15, max(0.004, upem * 0.00015))
    )
    mag3_bytes = encode_mag3(
        quant, upem, mg.ascender, mg.descender, atoms_v3, glyphs_v3, cuts_v3, compress=True
    )
    (pack_dir / "glyphs.midad").write_bytes(mag3_bytes)
    meta.setdefault("sizes", {})["glyphsBytes"] = len(mag3_bytes)

    if (pack_dir / "runs.midad").exists():
        _, rb_len = _upgrade_mar_file(pack_dir / "runs.midad", quant=quant, mst2_by_script=mst2_by_script)
        meta["sizes"]["runsBytes"] = rb_len

    if is_mushaf and (pack_dir / "pages").exists():
        pages_bytes = 0
        for pf in sorted((pack_dir / "pages").glob("p*.mpage")):
            mp = decode_map_any(pf.read_bytes())
            w_ref = (mp["flags"] & 1) != 0
            lns = [
                MapLine2(
                    l["line_number"], l["line_type"], l["is_centered"], l["surah_no"], l["juz_no"], l["hizb_no"],
                    l["ink_top"], l["ink_bottom"], l["content_left"], l["content_right"],
                    l["first_word_idx"], l["word_count"], l["top_skyline"], l["bottom_skyline"],
                )
                for l in mp["lines"]
            ]
            wds = [
                MapWord2(
                    w["surah_no"], w["ayah_no"], w["word_pos"], w["token_type"], w["waqf_code"],
                    w["x"], w["y"],
                    word_variant_idx=w.get("word_variant_idx", 0),
                    scale_x_permille=int(round(w.get("scale_x", 1.0) * 1000)),
                    text=w.get("text", ""),
                    advance=w.get("advance", 0.0),
                    box=w.get("bbox", (0.0, 0.0, 0.0, 0.0)),
                    first_glyph_idx=w.get("first_glyph_idx", 0),
                    glyph_count=w.get("glyph_count", 0),
                )
                for w in mp["words"]
            ]
            gls = [] if w_ref else [
                MapGlyphPlacement(gl["glyph_idx"], gl["x"], gl["y"], gl["char_start"], gl["char_end"], gl["flags"], gl["cluster_letter_count"])
                for gl in mp["glyphs"]
            ]
            mgs = [MapMarginalia(m["kind"], m["unit_no"], m["sub_quarter"], m["anchor_line"], m["surah"], m["ayah"]) for m in mp["marginalia"]]
            mp3_b = encode_map3(quant, mp["pageNumber"], mp["pageWidth"], mp["pageHeight"], lns, wds, gls, mgs, word_ref_mode=w_ref, compress=True)
            pf.write_bytes(mp3_b)
            pages_bytes += len(mp3_b)
        meta["sizes"]["pagesBytes"] = pages_bytes

    if (pack_dir / "glyphs.slg1").exists():
        meta["sizes"]["slugBytes"] = int(compile_slg1_for_pack_dir(pack_dir))

    meta["format"] = "MIDAD3"
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    return meta


def _page_juz_index(mp: dict) -> int:
    for l in mp["lines"]:
        if l["juz_no"] > 0:
            return max(1, min(30, int(l["juz_no"])))
    pno = int(mp.get("pageNumber", 1))
    return max(1, min(30, 1 + (pno - 1) // 20))


def upgrade_paged_juz_mushaf_v3(edition_id: str, packs_dir: Path = PACKS_DIR) -> dict:
    """Upgrade heavy Class C (kfqpc_v1, kfqpc_v4) into master_atoms.midad + 30 Juz MJUZ chunks."""
    t0 = time.perf_counter()
    mdir = packs_dir / "mushaf" / edition_id
    meta_path = mdir / "meta.json"
    meta = json.loads(meta_path.read_text())
    if meta.get("format") == "MIDAD3" and meta.get("chunkMode") == "juz30":
        return meta
    upem = float(meta["unitsPerEm"])
    quant = 2 if edition_id == "kfqpc_v4" else 1
    tm_ratio = 0.0040 if edition_id == "kfqpc_v4" else 0.0065
    tb_ratio = 0.0020 if edition_id == "kfqpc_v4" else 0.0022

    pool = MasterAtomPool(upem=upem, quant=quant, tol_upm=upem * tm_ratio, max_bucket_scan=16)
    pages_dir = mdir / "pages"
    juz_buckets: dict[int, list[tuple[int, bytes, bytes]]] = {j: [] for j in range(1, 31)}
    total_raw_queries = 0

    page_list = sorted(pages_dir.glob("p*.mpage"))
    for p_idx, pf in enumerate(page_list, start=1):
        gf = pages_dir / f"{pf.stem}.glyphs.midad"
        mg = decode_mag_any(gf.read_bytes())
        mp = decode_map_any(pf.read_bytes())
        total_raw_queries += len(mg.atoms)
        if p_idx % 100 == 0 or p_idx == len(page_list):
            print(f"    [{edition_id}] page {p_idx}/{len(page_list)} masters={len(pool.masters)}/{total_raw_queries} ({time.perf_counter()-t0:.1f}s)", flush=True)

        local_map = [
            pool.intern_atom(
                MagAtom(a.kind, a.winding_meta, a.bbox, a.commands),
                tol_override=upem * (tm_ratio if a.kind in (1, 2, 3, 4) else tb_ratio),
            )
            for a in mg.atoms
        ]
        g_entries: list[MagGlyph2Entry] = []
        refs_override: list[list[Mag3AtomRef]] = []
        for gi, g in enumerate(mg.glyphs):
            g_entries.append(MagGlyph2Entry(g.native_gid, g.variant_tag, g.bbox, [], None))
            rlist = []
            for ai, ox, oy, _ in mg.glyph_atom_refs[gi]:
                mm = local_map[ai]
                rlist.append(
                    Mag3AtomRef(mm.master_idx, ox, oy, is_shared=True, sx_permille=mm.sx_permille, sy_permille=mm.sy_permille)
                )
            refs_override.append(rlist)

        mag3_raw = encode_mag3(
            quant, upem, mg.ascender, mg.descender, [], g_entries, [],
            atom_refs_override=refs_override, has_external_shared_atoms=True, compress=False,
        )
        lns = [
            MapLine2(
                l["line_number"], l["line_type"], l["is_centered"], l["surah_no"], l["juz_no"], l["hizb_no"],
                l["ink_top"], l["ink_bottom"], l["content_left"], l["content_right"],
                l["first_word_idx"], l["word_count"], l["top_skyline"], l["bottom_skyline"],
            )
            for l in mp["lines"]
        ]
        wds = [
            MapWord2(
                w["surah_no"], w["ayah_no"], w["word_pos"], w["token_type"], w["waqf_code"], w["x"], w["y"],
                text=w["text"], advance=w["advance"], box=w["bbox"],
                first_glyph_idx=w["first_glyph_idx"], glyph_count=w["glyph_count"],
            )
            for w in mp["words"]
        ]
        gls = [
            MapGlyphPlacement(gl["glyph_idx"], gl["x"], gl["y"], gl["char_start"], gl["char_end"], gl["flags"], gl["cluster_letter_count"])
            for gl in mp["glyphs"]
        ]
        mgs = [MapMarginalia(m["kind"], m["unit_no"], m["sub_quarter"], m["anchor_line"], m["surah"], m["ayah"]) for m in mp["marginalia"]]
        map3_raw = encode_map3(
            quant, mp["pageNumber"], mp["pageWidth"], mp["pageHeight"], lns, wds, gls, mgs, word_ref_mode=False, compress=False
        )
        juz_buckets[_page_juz_index(mp)].append((mp["pageNumber"], map3_raw, mag3_raw))

    master_bytes = encode_mag3(quant, upem, float(meta["ascender"]), float(meta["descender"]), pool.masters, [], [], compress=True)
    (mdir / "master_atoms.midad").write_bytes(master_bytes)

    juz_dir = mdir / "juz"
    juz_dir.mkdir(parents=True, exist_ok=True)
    juz_tot = 0
    for jno, items in juz_buckets.items():
        if not items:
            continue
        jb = encode_mjuz(jno, items)
        (juz_dir / f"juz{jno:02d}.mjuz").write_bytes(jb)
        juz_tot += len(jb)

    # Remove old heavy per-page files once master_atoms + juzXX.mjuz are safely written!
    shutil.rmtree(pages_dir)

    meta["format"] = "MIDAD3"
    meta["chunkMode"] = "juz30"
    meta["masterAtomCount"] = len(pool.masters)
    meta["rawAtomQueries"] = total_raw_queries
    meta["sizes"]["masterAtomsBytes"] = len(master_bytes)
    meta["sizes"]["juzTotalBytes"] = juz_tot
    meta["sizes"]["glyphsBytes"] = len(master_bytes)
    meta["sizes"]["pagesBytes"] = juz_tot
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    print(
        f"  [V3 Paged] {edition_id:12s}: master={len(master_bytes)//1024}KB ({len(pool.masters)}/{total_raw_queries}), "
        f"juz30={juz_tot//1024}KB, total={(len(master_bytes)+juz_tot)//1024}KB in {time.perf_counter()-t0:.1f}s"
    )
    return meta


def upgrade_madani_1441_v3(packs_dir: Path = PACKS_DIR) -> dict:
    """Convert monolithic 375k-glyph madani_1441 into curve-refitted master_atoms + 30 Juz MJUZ chunks."""
    t0 = time.perf_counter()
    mdir = packs_dir / "mushaf" / "madani_1441"
    meta_path = mdir / "meta.json"
    meta = json.loads(meta_path.read_text())
    if meta.get("format") == "MIDAD3" and meta.get("chunkMode") == "juz30":
        return meta
    upem = 32.0
    quant = 50  # 0.02 pt precision (~0.0006 * em)

    mg_global = decode_mag_any((mdir / "glyphs.midad").read_bytes(), eager_reconstruct=False)
    print(f"    [madani_1441] decoded {len(mg_global.atoms)} atoms, {len(mg_global.glyphs)} glyphs ({time.perf_counter()-t0:.1f}s)", flush=True)
    pool = MasterAtomPool(upem=upem, quant=quant, tol_upm=0.13, max_bucket_scan=16)
    pages_dir = mdir / "pages"
    juz_buckets: dict[int, list[tuple[int, bytes, bytes]]] = {j: [] for j in range(1, 31)}
    raw_atom_count = 0

    # Cache clustered result per global atom index!
    atom_matches: dict[int, tuple[int, int, int]] = {}

    page_list = sorted(pages_dir.glob("p*.mpage"))
    for p_idx, pf in enumerate(page_list, start=1):
        mp = decode_map_any(pf.read_bytes())
        if p_idx % 50 == 0 or p_idx == len(page_list):
            print(f"    [madani_1441] page {p_idx}/{len(page_list)} masters={len(pool.masters)}/{len(atom_matches)} ({time.perf_counter()-t0:.1f}s)", flush=True)
        local_g_remap: dict[int, int] = {}
        local_g_entries: list[MagGlyph2Entry] = []
        local_refs_list: list[list[Mag3AtomRef]] = []

        new_glyphs: list[MapGlyphPlacement] = []
        for gl in mp["glyphs"]:
            g_global_idx = gl["glyph_idx"]
            lg_idx = local_g_remap.get(g_global_idx)
            if lg_idx is None:
                lg_idx = len(local_g_entries)
                local_g_remap[g_global_idx] = lg_idx
                g_orig = mg_global.glyphs[g_global_idx]
                local_g_entries.append(MagGlyph2Entry(g_orig.native_gid, g_orig.variant_tag, g_orig.bbox, [], None))
                rlist: list[Mag3AtomRef] = []
                for ai, ox, oy, _ in mg_global.glyph_atom_refs[g_global_idx]:
                    raw_atom_count += 1
                    cached = atom_matches.get(ai)
                    if cached is None:
                        orig_a = mg_global.atoms[ai]
                        rc = orig_a.commands
                        bb = orig_a.bbox if rc else orig_a.bbox
                        mm = pool.intern_atom(
                            MagAtom(orig_a.kind, orig_a.winding_meta, bb, rc),
                            tol_override=(0.14 if orig_a.kind in (1, 2, 3, 4) else 0.08),
                        )
                        cached = (mm.master_idx, mm.sx_permille, mm.sy_permille)
                        atom_matches[ai] = cached
                    rlist.append(
                        Mag3AtomRef(cached[0], ox, oy, is_shared=True, sx_permille=cached[1], sy_permille=cached[2])
                    )
                local_refs_list.append(rlist)
            new_glyphs.append(
                MapGlyphPlacement(
                    lg_idx, gl["x"], gl["y"], gl["char_start"], gl["char_end"], gl["flags"], gl["cluster_letter_count"]
                )
            )

        mag3_raw = encode_mag3(
            quant, upem, float(meta["ascender"]), float(meta["descender"]), [], local_g_entries, [],
            atom_refs_override=local_refs_list, has_external_shared_atoms=True, compress=False,
        )
        lns = [
            MapLine2(
                l["line_number"], l["line_type"], l["is_centered"], l["surah_no"], l["juz_no"], l["hizb_no"],
                l["ink_top"], l["ink_bottom"], l["content_left"], l["content_right"],
                l["first_word_idx"], l["word_count"], l["top_skyline"], l["bottom_skyline"],
            )
            for l in mp["lines"]
        ]
        wds = [
            MapWord2(
                w["surah_no"], w["ayah_no"], w["word_pos"], w["token_type"], w["waqf_code"], w["x"], w["y"],
                text=w["text"], advance=w["advance"], box=w["bbox"],
                first_glyph_idx=w["first_glyph_idx"], glyph_count=w["glyph_count"],
            )
            for w in mp["words"]
        ]
        mgs = [MapMarginalia(m["kind"], m["unit_no"], m["sub_quarter"], m["anchor_line"], m["surah"], m["ayah"]) for m in mp["marginalia"]]
        map3_raw = encode_map3(
            quant, mp["pageNumber"], mp["pageWidth"], mp["pageHeight"], lns, wds, new_glyphs, mgs, word_ref_mode=False, compress=False
        )
        juz_buckets[_page_juz_index(mp)].append((mp["pageNumber"], map3_raw, mag3_raw))

    master_bytes = encode_mag3(quant, upem, float(meta["ascender"]), float(meta["descender"]), pool.masters, [], [], compress=True)
    (mdir / "master_atoms.midad").write_bytes(master_bytes)

    juz_dir = mdir / "juz"
    juz_dir.mkdir(parents=True, exist_ok=True)
    juz_tot = 0
    for jno, items in juz_buckets.items():
        if not items:
            continue
        jb = encode_mjuz(jno, items)
        (juz_dir / f"juz{jno:02d}.mjuz").write_bytes(jb)
        juz_tot += len(jb)

    (mdir / "glyphs.midad").unlink(missing_ok=True)
    shutil.rmtree(pages_dir)

    meta["format"] = "MIDAD3"
    meta["chunkMode"] = "juz30"
    meta["masterAtomCount"] = len(pool.masters)
    meta["rawAtomQueries"] = raw_atom_count
    meta["sizes"]["masterAtomsBytes"] = len(master_bytes)
    meta["sizes"]["juzTotalBytes"] = juz_tot
    meta["sizes"]["glyphsBytes"] = len(master_bytes)
    meta["sizes"]["pagesBytes"] = juz_tot
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    print(
        f"  [V3 ClassA] madani_1441 : master={len(master_bytes)//1024}KB ({len(pool.masters)}/{len(atom_matches)}), "
        f"juz30={juz_tot//1024}KB, total={(len(master_bytes)+juz_tot)//1024}KB in {time.perf_counter()-t0:.1f}s"
    )
    return meta


def main() -> None:
    from concurrent.futures import ProcessPoolExecutor
    from .compile_pack import write_pack_catalog

    t_all = time.perf_counter()
    print("[V3] Building MST2 canonical script skeletons...", flush=True)
    existing_mst2 = sorted((PACKS_DIR / "scripts").glob("*.mst2"))
    if len(existing_mst2) >= 12:
        mst2_map = {p.stem: decode_mst1(p.read_bytes()) for p in existing_mst2}
        print(f"  MST2 scripts (cached): {len(mst2_map)}, total={sum(p.stat().st_size for p in existing_mst2)//1024}KB", flush=True)
    else:
        mst_res = compile_shared_mst2_tables()
        mst2_map = {
            sc: decode_mst1((PACKS_DIR / "scripts" / f"{sc}.mst2").read_bytes())
            for sc in mst_res
        }
        print(f"  MST2 scripts: {len(mst_res)}, total={sum(v['bytes'] for v in mst_res.values())//1024}KB", flush=True)

    print("[V3] Upgrading Ayah packs...", flush=True)
    for adir in sorted((PACKS_DIR / "ayah").iterdir()):
        if not adir.is_dir() or not (adir / "glyphs.midad").exists():
            continue
        m = upgrade_class_b_pack_v3(adir, mst2_map, is_mushaf=False)
        print(f"  Ayah  [{adir.name:20s}]: glyphs={m['sizes']['glyphsBytes']//1024}KB runs={m['sizes']['runsBytes']//1024}KB", flush=True)

    print("[V3] Upgrading Class B Mushaf packs...", flush=True)
    for mdir in sorted((PACKS_DIR / "mushaf").iterdir()):
        if not mdir.is_dir() or mdir.name in ("kfqpc_v1", "kfqpc_v4", "madani_1441"):
            continue
        m = upgrade_class_b_pack_v3(mdir, mst2_map, is_mushaf=True)
        print(
            f"  Mushaf[{mdir.name:20s}]: glyphs={m['sizes']['glyphsBytes']//1024}KB "
            f"runs={m['sizes'].get('runsBytes',0)//1024}KB pages={m['sizes']['pagesBytes']//1024}KB",
            flush=True,
        )

    print("[V3] Upgrading Class A & Class C 604p Juz-chunked Mushafs (3 parallel workers)...", flush=True)
    with ProcessPoolExecutor(max_workers=3) as pool:
        f_madani = pool.submit(upgrade_madani_1441_v3)
        f_v4 = pool.submit(upgrade_paged_juz_mushaf_v3, "kfqpc_v4")
        f_v1 = pool.submit(upgrade_paged_juz_mushaf_v3, "kfqpc_v1")
        f_madani.result()
        f_v4.result()
        f_v1.result()

    cat = write_pack_catalog()
    cat["format"] = "MIDAD3"
    (PACKS_DIR / "catalog.json").write_text(json.dumps(cat, indent=2, ensure_ascii=False))
    print(f"[V3] Complete in {time.perf_counter()-t_all:.1f}s!", flush=True)


if __name__ == "__main__":
    main()
