"""Audit every font in FONT_CATALOG against S0 scripts for .notdef glyphs and ligatures."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import uharfbuzz as hb

from .font_catalog import ASSETS_DIR, FONTS_BY_ID


def audit_pair(font_path: Path, db: sqlite3.Connection, script_code: str, limit_sample: int = 5) -> dict:
    blob = hb.Blob.from_file_path(str(font_path))
    hb_font = hb.Font(hb.Face(blob))

    rows = db.execute(
        "SELECT DISTINCT text, token_type FROM words WHERE script_code=?",
        (script_code,),
    ).fetchall()

    unique_gids: set[int] = set()
    notdef_words: list[tuple[str, str]] = []
    notdef_marker_words: list[str] = []
    ligature_words = 0

    for text, token_type in rows:
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(hb_font, buf)
        infos = buf.glyph_infos
        has_notdef = any(i.codepoint == 0 for i in infos)
        for i in infos:
            unique_gids.add(i.codepoint)
        if has_notdef:
            if token_type == "ayah_marker":
                notdef_marker_words.append(text)
            else:
                notdef_words.append((text, token_type))
        base_chars = [c for c in text if "\u0621" <= c <= "\u064a" or c in ("\u0671", "\u06cc", "\u06a9", "\u06be")]
        distinct_clusters = len({i.cluster for i in infos})
        if len(base_chars) > distinct_clusters:
            ligature_words += 1

    return {
        "unique_words": len(rows),
        "unique_gids": len(unique_gids),
        "notdef_word_count": len(notdef_words),
        "notdef_sample": notdef_words[:limit_sample],
        "notdef_marker_count": len(notdef_marker_words),
        "notdef_marker_sample": notdef_marker_words[:limit_sample],
        "ligature_word_count": ligature_words,
    }


def main() -> None:
    db = sqlite3.connect(ASSETS_DIR / "s0_canonical.db")
    pairs = [
        ("uthmani_hafs", "uthmani"),
        ("uthmani_hafs_v18", "uthmani"),
        ("dk_madina_v2", "uthmani_unicode"),
        ("amiri_quran", "uthmani_unicode"),
        ("me_quran", "uthmani"),
        ("dk_indopak", "dk_indopak"),
        ("indopak_nastaleeq", "indopak_qul"),
        ("scheherazade_clean", "imlaei_clean"),
        ("noto_naskh_clean", "imlaei_clean"),
    ]
    for fid, scode in pairs:
        spec = FONTS_BY_ID[fid]
        res = audit_pair(spec.resolved_path(), db, scode)
        print(
            f"[{fid:20s} x {scode:18s}] "
            f"uniqWords={res['unique_words']:5d} uniqGids={res['unique_gids']:4d} "
            f"notdefWord={res['notdef_word_count']:4d} notdefMark={res['notdef_marker_count']:4d} "
            f"ligWords={res['ligature_word_count']:5d}"
        )
        if res["notdef_sample"]:
            print("   notdef word samples:", [(w, [hex(ord(c)) for c in w], tt) for w, tt in res["notdef_sample"]])
    db.close()


if __name__ == "__main__":
    main()
