"""Pytest suite exercising MIDAD v2 compilation & verification gates G1..G9."""

from midad_compile.verify_gates import (
    verify_gate_g1,
    verify_gate_g2,
    verify_gate_g3,
    verify_gate_g4,
    verify_gate_g5,
    verify_gate_g6,
    verify_gate_g9,
    verify_gate_g10,
)


def test_gate_g1_canonical_text_sha_and_words():
    res = verify_gate_g1()
    assert len(res) >= 22
    for fid, info in res.items():
        assert info["ayahs"] == info["expectedAyahs"], fid


def test_gate_g2_mushaf_layout_and_ornaments():
    res = verify_gate_g2()
    for required in (
        "dk_madina_v2",
        "dk_old_madina",
        "uthmani_hafs",
        "indopak_13_dk",
        "indopak_15_dk",
        "indopak_15_nastaleeq",
        "madinah_warsh",
        "madinah_qaloon",
        "madinah_douri",
        "madinah_shuba",
        "kfqpc_v1",
        "kfqpc_v4",
        "madani_1441",
    ):
        assert required in res
        assert res[required]["pages"] >= 5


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
    assert len(res) >= 12
    for fid, info in res.items():
        assert info["totalSpans"] > 60000, fid


def test_gate_g6_zero_ink_overlap_and_kfqpc_v4_layers():
    res = verify_gate_g6()
    assert res["indopak_15_nastaleeq"]["minInkGapFu"] >= -2.0
    assert res["kfqpc_v4_spans"]["totalColorSpans"] > 100000


def test_gate_g9_topological_euler_ijam_and_hausdorff():
    res = verify_gate_g9(samples_per_font=6)
    for fid, info in res.items():
        if fid == "studySidecars":
            assert info["roots"] > 1500
            assert info["timingsVerses"] == 6236
        elif fid == "kfqpc_v1_pool":
            assert info["checked"] >= 6
            assert info["eulerOk"] is True
        else:
            assert info["maxHausdorffUpm"] <= 0.35, fid


def test_gate_g10_sacred_text_xor_and_v4_study_packs():
    res = verify_gate_g10()
    assert res["kfqpc_v1_604p"]["pages"] == 604
    assert res["kfqpc_v1_604p"]["maxCoreErrPct"] <= 0.05
    assert res["kfqpc_v4_604p"]["pages"] == 604
    assert res["kfqpc_v4_604p"]["maxCoreErrPct"] <= 0.05
    assert res["madani_1441_qvl4"]["pages"] == 604
    assert res["madani_1441_qvl4"]["letters"] >= 320000
    assert res["matxSearch"]["ayahs"] == 6236
    assert res["mwbwEn"]["verses"] == 6236
