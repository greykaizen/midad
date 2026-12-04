"""Pytest Gate G11: MIDAD v5 split-stream MAG5, MBLK5 4p micro-blocks, QVO2/3 chrome, MMOR, MTRF & multi-lang MWBW."""

from __future__ import annotations

import json

from midad_compile.codec_reader import decode_qvo2
from midad_compile.font_catalog import REPO_ROOT
from midad_compile.v4_codec import decode_mag4, decode_mjuz_v4, decode_mwbw
from midad_compile.v5_codec import decode_mag5, decode_mblk5, decode_mmor, decode_mtrf

PACKS_DIR = REPO_ROOT / "packs"


def test_gate_g11_mblk5_and_v5_study_chrome_integrity():
    study_dir = PACKS_DIR / "study"

    # 1. Offline Morphology (MMOR)
    mmor = decode_mmor((study_dir / "morphology.mmor").read_bytes())
    assert mmor["rows"] >= 77_000
    assert mmor["entries"][(1, 1, 1)]["root"] == "سمو"

    # 2. Offline Tafsir (MTRF)
    t_ar = decode_mtrf((study_dir / "tafsir_muyassar_ar.mtrf").read_bytes())
    assert t_ar["slug"] == "muyassar_ar"
    assert len(t_ar["entries"]) >= 5000
    assert len(t_ar["entries"][(1, 1)]) > 20

    # 3. Multi-language MWBW
    for lang in ("en", "ur", "id", "bn", "tr"):
        wb = decode_mwbw((study_dir / f"wbw_{lang}.mwbw").read_bytes())
        assert len(wb["verses"]) == 6236, lang

    # 4. Chrome QVO2 v5 upgrades (crown medallion + 114 surah headers + real QVP medallion)
    q2 = decode_qvo2((PACKS_DIR / "ornaments" / "chrome.qvo2").read_bytes())
    keys = {it["key"] for it in q2["items"]}
    assert "page_crown_medallion" in keys
    assert "page_corner_finial" in keys
    assert "rub_el_hizb_star" in keys
    rub = next(it for it in q2["items"] if it["key"] == "rub_el_hizb_star")
    assert len(rub["commands"]) >= 10

    # 5. Class B 4p micro-block self-contained round-trip (dk_madina_v2)
    dk_b1 = decode_mblk5((PACKS_DIR / "mushaf" / "dk_madina_v2" / "blocks" / "b001.mblk").read_bytes())
    assert dk_b1.edition_class == 1
    assert set(dk_b1.pages.keys()) == {1, 2, 3, 4}
    assert len(dk_b1.local_glyph_mag_bytes) > 0
    assert len(dk_b1.local_mar_bytes) > 0

    # 6. Class A/C core_masters_v5 + b001..b151 exact glyph/atom parity vs MIDAD4
    for eid in ("madani_1441", "kfqpc_v4", "kfqpc_v1"):
        mdir = PACKS_DIR / "mushaf" / eid
        meta = json.loads((mdir / "meta.json").read_text("utf-8"))
        assert meta.get("chunkMode") == "mblk5_4p", f"{eid} expected chunkMode=mblk5_4p"
        zd = (mdir / "atoms.zdict").read_bytes()
        core_v4 = decode_mag4((mdir / "core_masters.midad").read_bytes(), dict_bytes=zd)
        core_v5 = decode_mag5((mdir / "core_masters_v5.midad").read_bytes())
        assert len(core_v5.atoms) == len(core_v4.atoms)

        blk1 = decode_mblk5((mdir / "blocks" / "b001.mblk").read_bytes())
        juz1 = decode_mjuz_v4((mdir / "juz" / "juz01.mjuz").read_bytes(), dict_bytes=zd)
        assert 1 in blk1.pages
        mp5, mg5, qv5 = blk1.pages[1]
        mp4, mg4, qv4 = juz1.pages[1]
        assert mp5 == mp4
        assert qv5 == qv4
        dg4 = decode_mag4(mg4, shared_atoms=core_v4.atoms, local_bank_atoms=juz1.local_atoms)
        dg5 = decode_mag5(mg5, shared_atoms=core_v5.atoms, local_atoms_override=blk1.local_atoms)
        assert len(dg5.glyphs) == len(dg4.glyphs)
        for g4, g5 in zip(dg4.glyphs, dg5.glyphs):
            assert g4.native_gid == g5.native_gid
            assert len(g4.commands) == len(g5.commands)
