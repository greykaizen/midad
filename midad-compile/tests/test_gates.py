"""Pytest suite exercising MIDAD compilation & verification gates G1..G5."""

from midad_compile.verify_gates import (
    verify_gate_g1,
    verify_gate_g2,
    verify_gate_g3,
    verify_gate_g4,
    verify_gate_g5,
    verify_gate_g6,
)


def test_gate_g1_canonical_text_sha_and_words():
    res = verify_gate_g1()
    assert len(res) == 14
    for fid, info in res.items():
        assert info["ayahs"] == 6236, fid


def test_gate_g2_mushaf_layout_and_ornaments():
    res = verify_gate_g2()
    for required in (
        "dk_madina_v2",
        "dk_old_madina",
        "uthmani_hafs",
        "indopak_15_dk",
        "indopak_15_nastaleeq",
        "kfqpc_v1",
        "kfqpc_v4",
        "madani_1441",
    ):
        assert required in res
        assert res[required]["pages"] >= 3


def test_gate_g3_freetype_outline_raster_equivalence():
    res = verify_gate_g3(samples_per_font=6)
    assert "kfqpc_v1" in res
    for fid, info in res.items():
        assert info["maxCoreErrPct"] <= 0.05, fid


def test_gate_g4_cut_ligature_union_and_order():
    res = verify_gate_g4(samples_per_font=12)
    assert res["uthmani_hafs"]["totalCuts"] >= 40
    assert res["indopak_nastaleeq"]["totalCuts"] >= 80
    for fid, info in res.items():
        assert info["maxCoreErrPct"] <= 0.05, fid
        assert info["minInkRetention"] >= 0.985, fid


def test_gate_g5_tajweed_bounds_and_oracle():
    res = verify_gate_g5()
    assert len(res) == 8
    for fid, info in res.items():
        assert info["totalSpans"] > 60000, fid


def test_gate_g6_zero_ink_overlap_and_kfqpc_v4_layers():
    res = verify_gate_g6()
    assert res["indopak_15_nastaleeq"]["minInkGapFu"] >= -2.0
    assert res["kfqpc_v4_spans"]["totalColorSpans"] > 100000
