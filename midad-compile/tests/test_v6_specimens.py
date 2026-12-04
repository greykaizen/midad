"""Regression gates for MIDAD v6 universal specimens bundle (`specimens.mspec`)."""

from __future__ import annotations

from pathlib import Path

from midad_compile.codec_reader import decode_map_any, decode_mas1
from midad_compile.specimens_packer import PACKS_DIR, decode_specimens_pack
from midad_compile.v5_codec import decode_mag5


def test_v6_specimens_mspec_completeness_and_budget() -> None:
    mspec_path = PACKS_DIR / "ornaments" / "specimens.mspec"
    assert mspec_path.exists(), f"Missing {mspec_path}; run `uv run python -m midad_compile.specimens_packer`"
    data = mspec_path.read_bytes()
    assert len(data) <= 250 * 1024, f"specimens.mspec too big: {len(data)} bytes (> 250 KiB budget)"

    decoded = decode_specimens_pack(data)
    specs = decoded["specimens"]
    taj = decoded["tajweed"]

    ayah_ids = {s.specimen_id for s in specs if s.kind == 0}
    mushaf_ids = {s.specimen_id for s in specs if s.kind == 1}

    expected_ayah = {p.name for p in (PACKS_DIR / "ayah").iterdir() if p.is_dir()}
    expected_mushaf = {p.name for p in (PACKS_DIR / "mushaf").iterdir() if p.is_dir()}

    assert ayah_ids == expected_ayah
    assert mushaf_ids == expected_mushaf
    assert len(ayah_ids) == 24
    assert len(mushaf_ids) == 15
    assert "uthmani" in taj

    for spec in specs:
        mp = decode_map_any(spec.map_bytes)
        mg = decode_mag5(spec.mag_bytes)
        assert len(mp["lines"]) >= 1, f"{spec.specimen_id}: zero lines"
        assert len(mp["words"]) >= 1, f"{spec.specimen_id}: zero words"
        assert len(mp["glyphs"]) >= 1, f"{spec.specimen_id}: zero glyphs"
        assert len(mg.glyphs) >= 1, f"{spec.specimen_id}: empty MAG5 table"
        # Guarantee self-contained standalone glyph table (no external shared atom references)
        assert all(not ref[3] for refs in mg.glyph_atom_refs for ref in refs), (
            f"{spec.specimen_id}: specimen leaks external shared atoms"
        )
        # Guarantee at least one non-empty command outline across specimen glyphs
        assert any(len(g.commands) > 0 for g in mg.glyphs), f"{spec.specimen_id}: no vector contours decoded"
        # Guarantee valid Tajweed MAS1 if script present
        if spec.script_code in taj:
            mas = decode_mas1(taj[spec.script_code])
            assert len(mas["groups"]) >= 1
