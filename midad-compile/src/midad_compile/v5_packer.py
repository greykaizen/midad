"""MIDAD v5 Pack Compiler & 4-Page Micro-Sharder (`MIDAD5` + `MAG5` + `MBLK5` + `MMOR` + `MTRF` + multi-lang `MWBW`).

Upgrades BOTH Class A/C (`madani_1441`, `kfqpc_v4`, `kfqpc_v1`) AND all Class B Mushaf editions
(`dk_madina_v2`, `uthmani_hafs_v18`, IndoPak, Riwayat, etc.) into self-contained 4-page micro-blocks
compressed via split-stream `MTX5` + `Brotli-11`, preserving 100% sacred parity while eliminating
monolithic cold-boot stalls.
"""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
import json
import os
import time
from pathlib import Path

from .codec_reader import ByteReader, decode_mag_any, decode_map_any, decode_mar_any, decode_mas1
from .codec_writer import (
    MagAtom,
    MagCutLigature,
    MagGlyph2Entry,
    MagSclxDeltas,
    MapGlyphPlacement,
    MapLine2,
    MapMarginalia,
    MapWord2,
    MarGlyphStep,
    MarUniqueWord2,
)
from .font_catalog import ASSETS_DIR, REPO_ROOT
from .v3_codec import Mag3AtomRef, encode_map3, read_mtx3_plane
from .v4_codec import build_mwbw_pack, decode_mjuz_v4, zstd_v4_decompress
from .v5_codec import (
    build_mmor_pack,
    build_mtrf_pack,
    encode_mag5,
    encode_mblk5,
    wrap_mblk5_raw,
)

PACKS_DIR = REPO_ROOT / "packs"
KHUSHU_DATA_PACKS_DIR = REPO_ROOT.parent / "khushu-data-api" / "data" / "packs"


def _parse_mag3_or_4_full(
    data: bytes, dict_bytes: bytes | None = None
) -> dict:
    """Losslessly parse MAG3/MAG4 preserving exact `(sx_pm, sy_pm)`, `sclx_deltas`, and `cut_ligatures`."""
    r = ByteReader(data)
    magic = r.magic()
    if magic not in ("MAG3", "MAG4"):
        raise ValueError(f"Expected MAG3/MAG4, got {magic}")
    ver = r.u16()
    flags = r.u16()
    quant = r.u16()
    inv_q = 1.0 / quant
    has_sclx = bool(flags & 1)
    is_comp = bool(flags & 2)
    has_affine = bool(flags & 8)
    uses_dict = bool(flags & 16)
    if is_comp:
        _raw_len = r.u32()
        raw = zstd_v4_decompress(data[r.pos :], dict_bytes=dict_bytes if uses_dict else None)
        br = ByteReader(raw)
    else:
        br = r

    upem = br.f32()
    asc = br.f32()
    desc = br.f32()
    atom_cnt = br.u32()
    glyph_cnt = br.u32()
    cut_cnt = br.u32()

    atoms: list[MagAtom] = []
    if atom_cnt > 0:
        kinds = [br.u8() for _ in range(atom_cnt)]
        winds = [br.u8() for _ in range(atom_cnt)]
        bbs_t = [[br.zigzag() * inv_q for _ in range(atom_cnt)] for _ in range(4)]
        acmds = read_mtx3_plane(br, atom_cnt, quant)
        for i in range(atom_cnt):
            atoms.append(
                MagAtom(
                    kind=kinds[i],
                    winding_meta=winds[i],
                    bbox=(bbs_t[0][i], bbs_t[1][i], bbs_t[2][i], bbs_t[3][i]),
                    commands=acmds[i],
                )
            )

    glyphs: list[MagGlyph2Entry] = []
    glyph_refs: list[list[Mag3AtomRef]] = []
    if glyph_cnt > 0:
        gids: list[int] = []
        cg = 0
        for _ in range(glyph_cnt):
            cg += br.zigzag()
            gids.append(cg)
        vtags = [br.u16() for _ in range(glyph_cnt)]
        g_bbs = [[br.zigzag() * inv_q for _ in range(glyph_cnt)] for _ in range(4)]
        ref_counts = [br.varint() for _ in range(glyph_cnt)]
        tot_refs = sum(ref_counts)
        raw_ids = [br.varint() for _ in range(tot_refs)]
        raw_ox = [br.zigzag() * inv_q for _ in range(tot_refs)]
        raw_oy = [br.zigzag() * inv_q for _ in range(tot_refs)]
        raw_sx = [1000 + br.zigzag() for _ in range(tot_refs)] if has_affine else [1000] * tot_refs
        raw_sy = [1000 + br.zigzag() for _ in range(tot_refs)] if has_affine else [1000] * tot_refs

        sclx_list: list[MagSclxDeltas | None] = [None] * glyph_cnt
        if has_sclx:
            sflags = [br.u8() for _ in range(glyph_cnt)]
            for i, sf in enumerate(sflags):
                if sf:
                    a50 = br.zigzag() * inv_q
                    a100 = br.zigzag() * inv_q
                    a200 = br.zigzag() * inv_q
                    npts = br.varint()
                    d50 = [(br.zigzag() * inv_q, br.zigzag() * inv_q) for _ in range(npts)]
                    d200 = [(br.zigzag() * inv_q, br.zigzag() * inv_q) for _ in range(npts)]
                    sclx_list[i] = MagSclxDeltas(a50, a100, a200, d50, d200)

        rp = 0
        for i in range(glyph_cnt):
            rc = ref_counts[i]
            rlist: list[Mag3AtomRef] = []
            for _ in range(rc):
                rv = raw_ids[rp]
                rlist.append(
                    Mag3AtomRef(
                        atom_idx=rv >> 1,
                        offset_x=raw_ox[rp],
                        offset_y=raw_oy[rp],
                        is_shared=bool(rv & 1),
                        sx_permille=raw_sx[rp],
                        sy_permille=raw_sy[rp],
                    )
                )
                rp += 1
            glyph_refs.append(rlist)
            glyphs.append(
                MagGlyph2Entry(
                    native_gid=gids[i],
                    variant_tag=vtags[i],
                    bbox=(g_bbs[0][i], g_bbs[1][i], g_bbs[2][i], g_bbs[3][i]),
                    atom_refs=[],
                    sclx_deltas=sclx_list[i],
                )
            )

    cuts: dict[int, MagCutLigature] = {}
    if cut_cnt > 0:
        cg_idxs = [br.varint() for _ in range(cut_cnt)]
        pcnts = [br.u8() for _ in range(cut_cnt)]
        tot_p = sum(pcnts)
        for _ in range(4 * tot_p):
            br.zigzag()
        p_cmds = read_mtx3_plane(br, tot_p, quant)
        p_cur = 0
        for ci in range(cut_cnt):
            pc = pcnts[ci]
            cuts[cg_idxs[ci]] = MagCutLigature(glyph_index=cg_idxs[ci], pieces=p_cmds[p_cur : p_cur + pc])
            p_cur += pc

    return {
        "ver": ver,
        "quant": quant,
        "upem": upem,
        "asc": asc,
        "desc": desc,
        "atoms": atoms,
        "glyphs": glyphs,
        "glyph_refs": glyph_refs,
        "cuts": cuts,
    }


def _repack_map_dict_to_map3(mp: dict, quant: int, *, word_ref_mode: bool, vidx_override: list[int] | None = None) -> bytes:
    lns = [
        MapLine2(
            l["line_number"], l["line_type"], l["is_centered"], l["surah_no"], l["juz_no"], l["hizb_no"],
            l["ink_top"], l["ink_bottom"], l["content_left"], l["content_right"],
            l["first_word_idx"], l["word_count"], l["top_skyline"], l["bottom_skyline"],
        )
        for l in mp["lines"]
    ]
    wds: list[MapWord2] = []
    for wi, w in enumerate(mp["words"]):
        vidx = vidx_override[wi] if vidx_override is not None else w.get("word_variant_idx", 0)
        wds.append(
            MapWord2(
                surah_no=w["surah_no"],
                ayah_no=w["ayah_no"],
                word_pos=w["word_pos"],
                token_type=w["token_type"],
                waqf_code=w["waqf_code"],
                x=w["x"],
                y=w["y"],
                text=w.get("text", ""),
                advance=w.get("advance", 0.0),
                box=w.get("bbox", (w["x"], w["y"], w["x"], w["y"])),
                first_glyph_idx=w.get("first_glyph_idx", 0),
                glyph_count=w.get("glyph_count", 0),
                word_variant_idx=vidx,
                scale_x_permille=int(round(w.get("scale_x", 1.0) * 1000)),
            )
        )
    gls = (
        []
        if word_ref_mode
        else [
            MapGlyphPlacement(gl["glyph_idx"], gl["x"], gl["y"], gl["char_start"], gl["char_end"], gl["flags"], gl["cluster_letter_count"])
            for gl in mp["glyphs"]
        ]
    )
    mgs = [
        MapMarginalia(m["kind"], m["unit_no"], m["sub_quarter"], m["anchor_line"], m["surah"], m["ayah"])
        for m in mp["marginalia"]
    ]
    return encode_map3(
        quant, mp["pageNumber"], mp["pageWidth"], mp["pageHeight"], lns, wds, gls, mgs,
        word_ref_mode=word_ref_mode, compress=False,
    )


def upgrade_juz_mushaf_v5(edition_id: str, packs_dir: Path = PACKS_DIR, *, block_pages: int = 4) -> dict:
    """Repack verified MIDAD4 Class A/C Juz shards into v5 `core_masters_v5.midad` + 4-page `.mblk` micro-blocks."""
    t0 = time.perf_counter()
    mdir = packs_dir / "mushaf" / edition_id
    meta_path = mdir / "meta.json"
    meta = json.loads(meta_path.read_text("utf-8"))
    zdict_p = mdir / "atoms.zdict"
    zdict = zdict_p.read_bytes() if zdict_p.exists() else b""
    core_p = mdir / "core_masters.midad"
    core_parsed = _parse_mag3_or_4_full(core_p.read_bytes(), dict_bytes=zdict)

    core_atoms = core_parsed["atoms"]
    quant = core_parsed["quant"]
    upem = core_parsed["upem"]
    asc = core_parsed["asc"]
    desc = core_parsed["desc"]

    core_v5_bytes = encode_mag5(quant, upem, asc, desc, core_atoms, [], [], compress=True)
    (mdir / "core_masters_v5.midad").write_bytes(core_v5_bytes)
    mas = decode_mas1((mdir / "spans.midad").read_bytes()) if (mdir / "spans.midad").exists() else None
    spans_src = mas["groups"] if mas is not None else {}

    # Load all juz pages into page-indexed structures cleanly
    page_records: dict[int, tuple[int, list, bytes, bytes, bytes]] = {}
    juz_local_pools: dict[int, list[MagAtom]] = {}
    for jno in range(1, 31):
        jp = mdir / "juz" / f"juz{jno:02d}.mjuz"
        if not jp.exists():
            continue
        dec = decode_mjuz_v4(jp.read_bytes(), dict_bytes=zdict)
        juz_local_pools[jno] = [
            MagAtom(a.kind, a.winding_meta, a.bbox, a.commands) for a in dec.local_atoms
        ]
        for pno, (mp_b, mg_b, qv_b) in dec.pages.items():
            page_records[pno] = (jno, juz_local_pools[jno], mp_b, mg_b, qv_b)

    blocks_dir = mdir / "blocks"
    blocks_dir.mkdir(parents=True, exist_ok=True)
    for old_f in blocks_dir.glob("*.mblk"):
        old_f.unlink()

    all_pnos = sorted(page_records.keys())
    block_map: dict[int, list[int]] = {}
    raw_jobs: list[tuple[int, bytes]] = []

    for b_idx_0 in range(0, len(all_pnos), block_pages):
        chunk_pnos = all_pnos[b_idx_0 : b_idx_0 + block_pages]
        b_idx = (b_idx_0 // block_pages) + 1
        block_map[b_idx] = chunk_pnos

        blk_local_atoms: list[MagAtom] = []
        blk_local_remap: dict[tuple[int, int], int] = {}
        blk_page_entries: list[tuple[int, bytes, bytes, bytes]] = []
        span_set: set[tuple[int, int, int]] = set()

        for pno in chunk_pnos:
            jno, j_pool, mp_b, mg_b, qv_b = page_records[pno]
            if spans_src:
                mp_dec = decode_map_any(mp_b)
                for w in mp_dec["words"]:
                    span_set.add((w["surah_no"], w["ayah_no"], w["word_pos"]))
            parsed_pg = _parse_mag3_or_4_full(mg_b, dict_bytes=None)
            new_refs_all: list[list[Mag3AtomRef]] = []
            for rlist in parsed_pg["glyph_refs"]:
                new_rlist: list[Mag3AtomRef] = []
                for ref in rlist:
                    if ref.is_shared:
                        new_rlist.append(ref)
                    else:
                        key = (jno, ref.atom_idx)
                        l_idx = blk_local_remap.get(key)
                        if l_idx is None:
                            l_idx = len(blk_local_atoms)
                            blk_local_remap[key] = l_idx
                            blk_local_atoms.append(j_pool[ref.atom_idx])
                        new_rlist.append(
                            Mag3AtomRef(l_idx, ref.offset_x, ref.offset_y, False, ref.sx_permille, ref.sy_permille)
                        )
                new_refs_all.append(new_rlist)

            mag5_pg_raw = encode_mag5(
                quant,
                upem,
                asc,
                desc,
                [],
                parsed_pg["glyphs"],
                [],
                atom_refs_override=new_refs_all,
                has_external_shared_atoms=True,
                compress=False,
            )
            blk_page_entries.append((pno, mp_b, mag5_pg_raw, qv_b))

        local_spans: list[tuple[int, int, int, int, int, int]] | None = None
        if spans_src and span_set:
            local_spans = []
            for key in sorted(span_set):
                for cs, ce, rid in spans_src.get(key, ()):
                    local_spans.append((key[0], key[1], key[2], cs, ce, rid))

        raw_blk = encode_mblk5(
            b_idx,
            0,
            quant,
            blk_local_atoms,
            blk_page_entries,
            class_b_spans=local_spans,
            compress=False,
        )
        raw_jobs.append((b_idx, raw_blk))

    block_tot = 0
    p1_blk_bytes = 0
    workers = min(8, os.cpu_count() or 4)
    with ProcessPoolExecutor(max_workers=workers) as ex:
        compressed_blobs = list(ex.map(wrap_mblk5_raw, [rb for _, rb in raw_jobs], chunksize=4))
    for (b_idx, _), blk_bytes in zip(raw_jobs, compressed_blobs):
        (blocks_dir / f"b{b_idx:03d}.mblk").write_bytes(blk_bytes)
        block_tot += len(blk_bytes)
        if b_idx == 1:
            p1_blk_bytes = len(blk_bytes)

    meta["v5Format"] = "MIDAD5"
    meta["chunkMode"] = "mblk5_4p"
    meta["v4FallbackChunkMode"] = "juz30_tiered"
    meta["blockSize"] = block_pages
    meta["blockCount"] = len(block_map)
    meta["coreMastersV5File"] = "core_masters_v5.midad"
    meta.setdefault("sizes", {})
    meta["sizes"]["coreMastersV5Bytes"] = len(core_v5_bytes)
    meta["sizes"]["blocksV5TotalBytes"] = block_tot
    meta["sizes"]["b001Bytes"] = p1_blk_bytes
    meta["sizes"]["v5TotalBytes"] = len(core_v5_bytes) + block_tot
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    print(
        f"  [V5 A/C] {edition_id:12s}: core={len(core_v5_bytes)//1024}KB, "
        f"b001={p1_blk_bytes//1024}KB, total={(len(core_v5_bytes)+block_tot)/1048576:.2f}MiB "
        f"(vs v4 {(meta['sizes'].get('coreAtomsBytes',0)+meta['sizes'].get('zdictBytes',0)+meta['sizes'].get('juzTotalBytes',0))/1048576:.2f}MiB) "
        f"in {time.perf_counter()-t0:.1f}s",
        flush=True,
    )
    return meta


def upgrade_class_b_mushaf_v5(edition_id: str, packs_dir: Path = PACKS_DIR, *, block_pages: int = 4) -> dict:
    """Shard a Class B Mushaf into self-contained 4-page `.mblk` blocks (`0` global runs/glyphs/spans fetch)."""
    t0 = time.perf_counter()
    mdir = packs_dir / "mushaf" / edition_id
    meta_path = mdir / "meta.json"
    meta = json.loads(meta_path.read_text("utf-8"))
    pages_dir = mdir / "pages"
    if not pages_dir.exists():
        return meta

    mar = decode_mar_any((mdir / "runs.midad").read_bytes()) if (mdir / "runs.midad").exists() else None
    parsed_g = _parse_mag3_or_4_full((mdir / "glyphs.midad").read_bytes()) if (mdir / "glyphs.midad").exists() else None
    if mar is None or parsed_g is None:
        return meta
    mas = decode_mas1((mdir / "spans.midad").read_bytes()) if (mdir / "spans.midad").exists() else None

    uwords_src = mar["uniqueWords"]
    spans_src = mas["groups"] if mas is not None else {}
    quant_w = mar["quant"]
    quant_g = parsed_g["quant"]
    upem, asc, desc = parsed_g["upem"], parsed_g["asc"], parsed_g["desc"]
    src_atoms = parsed_g["atoms"]
    src_glyphs = parsed_g["glyphs"]
    src_grefs = parsed_g["glyph_refs"]
    src_cuts = parsed_g["cuts"]

    page_files = sorted(pages_dir.glob("p*.mpage"))
    blocks_dir = mdir / "blocks"
    blocks_dir.mkdir(parents=True, exist_ok=True)
    for old_f in blocks_dir.glob("*.mblk"):
        old_f.unlink()

    raw_jobs: list[tuple[int, bytes]] = []
    block_cnt = 0

    for b_idx_0 in range(0, len(page_files), block_pages):
        chunk_files = page_files[b_idx_0 : b_idx_0 + block_pages]
        b_idx = (b_idx_0 // block_pages) + 1
        block_cnt += 1

        decoded_pages = [decode_map_any(pf.read_bytes(), mar_data=mar) for pf in chunk_files]

        uw_remap: dict[int, int] = {}
        local_uwords: list[MarUniqueWord2] = []
        g_remap: dict[int, int] = {}
        local_old_gidxs: list[int] = []
        span_set: set[tuple[int, int, int]] = set()

        for mp in decoded_pages:
            for w in mp["words"]:
                span_set.add((w["surah_no"], w["ayah_no"], w["word_pos"]))
                old_vi = w.get("word_variant_idx", 0)
                if old_vi not in uw_remap:
                    uw_src = uwords_src[old_vi]
                    for st in uw_src["steps"]:
                        og = st["glyph_idx"]
                        if og not in g_remap:
                            g_remap[og] = len(local_old_gidxs)
                            local_old_gidxs.append(og)
                    uw_remap[old_vi] = len(local_uwords)
                    local_uwords.append(
                        MarUniqueWord2(
                            text=uw_src["text"],
                            tight_box=uw_src["bbox"],
                            advance=uw_src["advance"],
                            elasticity=uw_src.get("elasticity", 0),
                            steps=[
                                MarGlyphStep(
                                    glyph_idx=g_remap[st["glyph_idx"]],
                                    x_advance=st["x_advance"],
                                    x_offset=st["x_offset"],
                                    y_offset=st["y_offset"],
                                    char_start=st["char_start"],
                                    char_end=st["char_end"],
                                    flags=st.get("flags", 0),
                                    cluster_letter_count=st["cluster_letter_count"],
                                )
                                for st in uw_src["steps"]
                            ],
                        )
                    )

        a_remap: dict[int, int] = {}
        local_atoms: list[MagAtom] = []
        local_glyphs: list[MagGlyph2Entry] = []
        local_grefs: list[list[Mag3AtomRef]] = []
        local_cuts: list[MagCutLigature] = []

        for new_gi, old_gi in enumerate(local_old_gidxs):
            local_glyphs.append(src_glyphs[old_gi])
            rlist: list[Mag3AtomRef] = []
            for ref in src_grefs[old_gi]:
                na = a_remap.get(ref.atom_idx)
                if na is None:
                    na = len(local_atoms)
                    a_remap[ref.atom_idx] = na
                    local_atoms.append(src_atoms[ref.atom_idx])
                rlist.append(
                    Mag3AtomRef(na, ref.offset_x, ref.offset_y, False, ref.sx_permille, ref.sy_permille)
                )
            local_grefs.append(rlist)
            if old_gi in src_cuts:
                c_src = src_cuts[old_gi]
                local_cuts.append(MagCutLigature(glyph_index=new_gi, pieces=c_src.pieces))

        mag5_glyphs_bytes = encode_mag5(
            quant_g,
            upem,
            asc,
            desc,
            local_atoms,
            local_glyphs,
            local_cuts,
            atom_refs_override=local_grefs,
            has_external_shared_atoms=False,
            compress=False,
        )

        local_spans: list[tuple[int, int, int, int, int, int]] = []
        for key in sorted(span_set):
            for cs, ce, rid in spans_src.get(key, ()):
                local_spans.append((key[0], key[1], key[2], cs, ce, rid))

        blk_pages: list[tuple[int, bytes, bytes, bytes]] = []
        for mp in decoded_pages:
            v_over = [uw_remap[w.get("word_variant_idx", 0)] for w in mp["words"]]
            mp3 = _repack_map_dict_to_map3(mp, mp["quant"], word_ref_mode=True, vidx_override=v_over)
            blk_pages.append((mp["pageNumber"], mp3, b"", b""))

        raw_blk = encode_mblk5(
            b_idx,
            1,
            quant_g,
            [],
            blk_pages,
            class_b_glyph_mag_bytes=mag5_glyphs_bytes,
            class_b_words=local_uwords,
            class_b_words_quant=quant_w,
            class_b_spans=local_spans,
            compress=False,
        )
        raw_jobs.append((b_idx, raw_blk))

    block_tot = 0
    b001_bytes = 0
    workers = min(8, os.cpu_count() or 4)
    with ProcessPoolExecutor(max_workers=workers) as ex:
        compressed_blobs = list(ex.map(wrap_mblk5_raw, [rb for _, rb in raw_jobs], chunksize=4))
    for (b_idx, _), blk_bytes in zip(raw_jobs, compressed_blobs):
        (blocks_dir / f"b{b_idx:03d}.mblk").write_bytes(blk_bytes)
        block_tot += len(blk_bytes)
        if b_idx == 1:
            b001_bytes = len(blk_bytes)

    meta["v5Format"] = "MIDAD5"
    meta["chunkMode"] = "mblk5_4p"
    meta["blockSize"] = block_pages
    meta["blockCount"] = block_cnt
    meta.setdefault("sizes", {})
    meta["sizes"]["blocksV5TotalBytes"] = block_tot
    meta["sizes"]["b001Bytes"] = b001_bytes
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    print(
        f"  [V5 B]   {edition_id:15s}: {block_cnt} blocks, b001={b001_bytes//1024}KB (was {(meta['sizes'].get('runsBytes',0)+meta['sizes'].get('glyphsBytes',0))//1024}KB cold!), "
        f"total={block_tot/1048576:.2f}MiB in {time.perf_counter()-t0:.1f}s",
        flush=True,
    )
    return meta


def upgrade_all_v5(packs_dir: Path = PACKS_DIR) -> dict:
    t0 = time.perf_counter()
    print("=== MIDAD v5 Universal Pack Compiler ===", flush=True)

    study_dir = packs_dir / "study"
    study_dir.mkdir(parents=True, exist_ok=True)
    study_index_p = study_dir / "index.json"
    study_index = json.loads(study_index_p.read_text("utf-8")) if study_index_p.exists() else {}

    # 1. Offline Morphology (MMOR)
    morph_txt = ASSETS_DIR / "study_external" / "quran-morphology.txt"
    if morph_txt.exists():
        mm_b, mm_st = build_mmor_pack(morph_txt)
        (study_dir / "morphology.mmor").write_bytes(mm_b)
        study_index["morphologyMmor"] = {"path": "study/morphology.mmor", **mm_st}
        print(f"  [MMOR] morphology.mmor -> {len(mm_b)//1024}KB ({mm_st['rows']} words)", flush=True)

    # 2. Offline Tafsir (MTRF)
    tafsir_stats = {}
    for slug, fn in (("muyassar_ar", "tafsir-ar-tafsir-muyassar.db"), ("ibn_kathir_en", "tafsir-en-tafisr-ibn-kathir.db")):
        db_p = KHUSHU_DATA_PACKS_DIR / fn
        if db_p.exists():
            tb, tst = build_mtrf_pack(db_p, slug)
            (study_dir / f"tafsir_{slug}.mtrf").write_bytes(tb)
            tafsir_stats[slug] = {"path": f"study/tafsir_{slug}.mtrf", **tst}
            print(f"  [MTRF] tafsir_{slug}.mtrf -> {len(tb)//1024}KB ({tst['rows']} refs)", flush=True)
    study_index["tafsirs"] = tafsir_stats

    # 3. Multi-Language WBW Shards (MWBW)
    wbw_packs = {}
    for lang in ("en", "ur", "id", "bn", "tr"):
        db_p = KHUSHU_DATA_PACKS_DIR / f"wbw-{lang}.db"
        if db_p.exists():
            wb, wst = build_mwbw_pack(db_p, lang=lang)
            (study_dir / f"wbw_{lang}.mwbw").write_bytes(wb)
            wbw_packs[lang] = {"path": f"study/wbw_{lang}.mwbw", **wst}
            print(f"  [MWBW] wbw_{lang}.mwbw -> {len(wb)//1024}KB ({wst['words']} rows)", flush=True)
    study_index["wbwLanguages"] = wbw_packs
    study_index_p.write_text(json.dumps(study_index, indent=2, ensure_ascii=False))

    # 4. Pack all 15 Mushafs into 4-page MBLK5 micro-blocks
    mushaf_dir = packs_dir / "mushaf"
    stats = {}
    for sub in sorted(mushaf_dir.iterdir()):
        if not sub.is_dir():
            continue
        eid = sub.name
        mp = sub / "meta.json"
        if not mp.exists():
            continue
        m = json.loads(mp.read_text("utf-8"))
        if m.get("chunkMode") == "juz30_tiered" or m.get("v4FallbackChunkMode") == "juz30_tiered":
            stats[eid] = upgrade_juz_mushaf_v5(eid, packs_dir=packs_dir)
        elif (sub / "runs.midad").exists() and (sub / "glyphs.midad").exists():
            stats[eid] = upgrade_class_b_mushaf_v5(eid, packs_dir=packs_dir)

    from .compile_pack import write_pack_catalog

    cat = write_pack_catalog()
    cat["format"] = "MIDAD5"
    cat["studyPacks"] = {
        "search": {"path": "study/search.matx"},
        "morphology": study_index.get("morphologyMmor"),
        "tafsirs": tafsir_stats,
        "wbwLanguages": wbw_packs,
    }
    (packs_dir / "catalog.json").write_text(json.dumps(cat, indent=2, ensure_ascii=False))
    print(f"=== MIDAD v5 Universal Pack Complete in {time.perf_counter()-t0:.1f}s ===", flush=True)
    return stats


if __name__ == "__main__":
    upgrade_all_v5()
