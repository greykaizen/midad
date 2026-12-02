"""S0 canonical Quran base: unified word/layout/tajweed tables with SHA-256 digests."""

from __future__ import annotations

import hashlib
import html
import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from .font_catalog import (
    ASSETS_DIR,
    KHUSHU_QURAN_CORE_DB,
    MPREA_QUL_DIR,
)

AYAH_NUMBER_RE = re.compile(r"^[\u0660-\u0669\u06f0-\u06f9\u06dd\u06d6-\u06ed\ufeff\u200e\u200f\s]+$")
WAQF_ONLY_RE = re.compile(r"^[\u06d6-\u06ed\u0615\u0617-\u061a\u08d4-\u08e1\ue000-\uf8ff\s]+$")
RULE_TAG_RE = re.compile(r'<rule\s+class=(?:"([^"]+)"|\'([^\']+)\'|([^\s>]+))[^>]*>(.*?)</rule>', re.S)
STRIP_TAGS_RE = re.compile(r"<[^>]+>")

# 1-to-1 character-length-preserving normalization from KFGQPC legacy Uthmani codepoints
# to Unicode 6.1+ codepoints used by DigitalKhatt V2 (madina.otf) and AmiriQuran.ttf.
KFGQPC_TO_UNICODE_TRANS = str.maketrans({
    0x0656: 0x08F2,  # open kasratan
    0x0657: 0x08F0,  # open fathatan
    0x065E: 0x08F1,  # open dammatan
    0x06E4: 0x0653,  # maddah above
    0x06EA: 0x065C,  # imalah dot below
})

# Map QUL <rule class=...> names to canonical MIDAD Tajweed rule IDs (1..10; 0 = none).
TAJWEED_RULE_IDS: dict[str, int] = {
    "ghunnah": 1,
    "qalqalah": 2,
    "qalaqah": 2,
    "iqlab": 3,
    "idgham": 4,
    "idgham_ghunnah": 4,
    "idgham_shafawi": 4,
    "idgham_meem_sakin": 4,
    "idgham_mutajanisayn": 4,
    "idgham_mutaqaribayn": 4,
    "idgham_wo_ghunnah": 5,
    "idgham_without_ghunnah": 5,
    "ikhfa": 6,
    "ikhafa": 6,
    "ikhfa_shafawi": 6,
    "ikhafa_shafawi": 6,
    "ikhfa_meem_sakin": 6,
    "madda_normal": 7,
    "madda_permissible": 7,
    "madda_necessary": 8,
    "madda_obligatory_mottasel": 8,
    "madda_obligatory_monfasel": 8,
    "laam_shamsiyah": 9,
    "ham_wasl": 10,
    "slnt": 10,
}

TAJWEED_RULE_META: tuple[dict, ...] = (
    {"id": 1, "key": "ghunnah", "name": "Ghunnah", "light": "#00A360", "dark": "#34D399"},
    {"id": 2, "key": "qalqalah", "name": "Qalqalah", "light": "#2563EB", "dark": "#60A5FA"},
    {"id": 3, "key": "iqlab", "name": "Iqlab", "light": "#EA580C", "dark": "#FB923C"},
    {"id": 4, "key": "idgham", "name": "Idgham (with Ghunnah)", "light": "#DB2777", "dark": "#F472B6"},
    {"id": 5, "key": "idgham_wo_ghunnah", "name": "Idgham (without Ghunnah)", "light": "#DC2626", "dark": "#F87171"},
    {"id": 6, "key": "ikhfa", "name": "Ikhfa", "light": "#CA8A04", "dark": "#FACC15"},
    {"id": 7, "key": "madd_normal", "name": "Madd (2–5 beats)", "light": "#0D9488", "dark": "#2DD4BF"},
    {"id": 8, "key": "madd_necessary", "name": "Madd Lazim / Obligatory", "light": "#9333EA", "dark": "#C084FC"},
    {"id": 9, "key": "laam_shamsiyah", "name": "Laam Shamsiyah", "light": "#6B7280", "dark": "#9CA3AF"},
    {"id": 10, "key": "silent", "name": "Silent / Hamzatul Wasl", "light": "#9CA3AF", "dark": "#6B7280"},
)


def classify_token(text: str, is_last_in_ayah: bool = False) -> str:
    stripped = text.strip()
    if not stripped:
        return "waqf_sign"
    if "۞" in stripped:
        return "rub_el_hizb"
    if "۩" in stripped:
        return "sajdah"
    if stripped.startswith("\u06dd") or (is_last_in_ayah and AYAH_NUMBER_RE.match(stripped)):
        return "ayah_marker"
    if WAQF_ONLY_RE.match(stripped):
        return "waqf_sign"
    return "word"


def parse_qul_word_tajweed(tagged_text: str) -> tuple[str, list[tuple[int, int, int]]]:
    """Strip <rule> tags and return (plain_text, [(char_start, char_end, rule_id), ...])."""
    plain_parts: list[str] = []
    spans: list[tuple[int, int, int]] = []
    cursor = 0
    plain_len = 0

    for m in RULE_TAG_RE.finditer(tagged_text):
        if m.start() > cursor:
            seg = html.unescape(STRIP_TAGS_RE.sub("", tagged_text[cursor : m.start()]))
            plain_parts.append(seg)
            plain_len += len(seg)
        rule_name = next((g for g in m.group(1, 2, 3) if g is not None), "").strip()
        inner = html.unescape(STRIP_TAGS_RE.sub("", m.group(4)))
        rule_id = TAJWEED_RULE_IDS.get(rule_name, 0)
        start = plain_len
        end = start + len(inner)
        if rule_id > 0 and end > start:
            spans.append((start, end, rule_id))
        plain_parts.append(inner)
        plain_len = end
        cursor = m.end()

    if cursor < len(tagged_text):
        tail = html.unescape(STRIP_TAGS_RE.sub("", tagged_text[cursor:]))
        plain_parts.append(tail)

    return "".join(plain_parts), spans


def _is_base_letter(ch: str) -> bool:
    o = ord(ch)
    # Arabic letters U+0621..U+064A, Wasla U+0671, Farsi/Urdu letters, Dagger Alif U+0670 when standalone
    return (0x0621 <= o <= 0x064A) or o in (0x0671, 0x06CC, 0x06A9, 0x06BE, 0x0670)


def _segment_base_clusters(word: str) -> list[tuple[int, int]]:
    """Return list of (start, end) slices, one per base letter + its attached trailing marks."""
    clusters: list[tuple[int, int]] = []
    cur_start: int | None = None
    for idx, ch in enumerate(word):
        if _is_base_letter(ch) and ch != "\u0670":
            if cur_start is not None:
                clusters.append((cur_start, idx))
            cur_start = idx
        elif cur_start is None:
            cur_start = idx
    if cur_start is not None:
        clusters.append((cur_start, len(word)))
    return clusters


def project_spans_by_cluster(
    src_text: str,
    src_spans: list[tuple[int, int, int]],
    dst_text: str,
) -> list[tuple[int, int, int]]:
    """Project Tajweed character spans from QPC Hafs word onto target script word."""
    if src_text == dst_text:
        return list(src_spans)
    src_clusters = _segment_base_clusters(src_text)
    dst_clusters = _segment_base_clusters(dst_text)
    if not src_clusters or not dst_clusters:
        return []
    out: list[tuple[int, int, int]] = []
    n_src = len(src_clusters)
    n_dst = len(dst_clusters)
    for cs, ce, rid in src_spans:
        matched_indices: list[int] = []
        for idx, (s0, s1) in enumerate(src_clusters):
            if s0 < ce and s1 > cs:
                dst_idx = min(n_dst - 1, round(idx * (n_dst - 1) / max(1, n_src - 1))) if n_src > 1 else 0
                matched_indices.append(dst_idx)
        if not matched_indices:
            continue
        d_start = dst_clusters[min(matched_indices)][0]
        d_end = dst_clusters[max(matched_indices)][1]
        if d_end > d_start:
            out.append((d_start, d_end, rid))
    return out


@dataclass
class S0Report:
    db_path: Path
    scripts: dict[str, int]
    mushafs: dict[str, int]
    tajweed_words: int
    tajweed_spans: int
    digests: dict[str, str]


def build_s0_database(output_path: Path | None = None) -> S0Report:
    """Build consolidated canonical S0 SQLite DB in midad/assets/s0_canonical.db."""
    if output_path is None:
        output_path = ASSETS_DIR / "s0_canonical.db"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists():
        output_path.unlink()

    src = sqlite3.connect(KHUSHU_QURAN_CORE_DB)
    dst = sqlite3.connect(output_path)
    dst.executescript(
        """
        PRAGMA journal_mode = OFF;
        PRAGMA synchronous = OFF;

        CREATE TABLE scripts (
            script_code TEXT PRIMARY KEY,
            display_name TEXT NOT NULL,
            word_count INTEGER NOT NULL,
            text_sha256 TEXT NOT NULL
        );

        CREATE TABLE words (
            script_code TEXT NOT NULL,
            ayah_id INTEGER NOT NULL,
            surah_no INTEGER NOT NULL,
            ayah_no INTEGER NOT NULL,
            word_index INTEGER NOT NULL,
            word_key TEXT NOT NULL,
            token_type TEXT NOT NULL,
            text TEXT NOT NULL,
            PRIMARY KEY (script_code, ayah_id, word_index)
        );
        CREATE INDEX idx_words_key ON words (script_code, word_key);

        CREATE TABLE mushaf_lines (
            mushaf_code TEXT NOT NULL,
            page_number INTEGER NOT NULL,
            line_number INTEGER NOT NULL,
            line_type TEXT NOT NULL,
            is_centered INTEGER NOT NULL,
            start_ayah_id INTEGER,
            start_word_index INTEGER,
            end_ayah_id INTEGER,
            end_word_index INTEGER,
            surah_no INTEGER,
            PRIMARY KEY (mushaf_code, page_number, line_number)
        );

        CREATE TABLE tajweed_spans (
            script_code TEXT NOT NULL,
            word_key TEXT NOT NULL,
            char_start INTEGER NOT NULL,
            char_end INTEGER NOT NULL,
            rule_id INTEGER NOT NULL
        );
        CREATE INDEX idx_tajweed_key ON tajweed_spans (script_code, word_key);

        CREATE TABLE surahs (
            surah_no INTEGER PRIMARY KEY,
            ayah_count INTEGER NOT NULL,
            revelation_type TEXT,
            name_ar TEXT,
            name_en TEXT,
            meaning_en TEXT
        );

        CREATE TABLE ayahs (
            ayah_id INTEGER PRIMARY KEY,
            surah_no INTEGER NOT NULL,
            ayah_no INTEGER NOT NULL,
            juz_no INTEGER NOT NULL,
            hizb_no INTEGER NOT NULL,
            rub_no INTEGER NOT NULL,
            manzil_no INTEGER NOT NULL,
            ruku_no INTEGER NOT NULL,
            sajdah_type INTEGER NOT NULL
        );
        """
    )

    en_names = {
        r[0]: (r[1], r[2])
        for r in src.execute(
            "SELECT surah_no, name, meaning FROM quran_surah_localizations WHERE lang_code='en'"
        )
    }
    ar_names = {
        r[0]: r[1]
        for r in src.execute(
            "SELECT surah_no, name FROM quran_surah_localizations WHERE lang_code='ar'"
        )
    }
    for s_no, a_cnt, rev_type in src.execute(
        "SELECT surah_no, ayah_count, revelation_type FROM quran_surahs ORDER BY surah_no"
    ):
        name_en, meaning_en = en_names.get(s_no, ("", ""))
        name_ar = ar_names.get(s_no, "")
        dst.execute(
            "INSERT INTO surahs VALUES (?,?,?,?,?,?)",
            (s_no, a_cnt, rev_type, name_ar, name_en, meaning_en),
        )

    dst.executemany(
        "INSERT INTO ayahs VALUES (?,?,?,?,?,?,?,?,?)",
        src.execute(
            "SELECT ayah_id, surah_no, ayah_no, juz_no, hizb_no, rub_no, manzil_no, ruku_no, sajdah_type FROM quran_ayahs"
        ).fetchall(),
    )

    script_counts: dict[str, int] = {}
    digests: dict[str, str] = {}

    def insert_script(code: str, display_name: str, rows_iter: list[tuple[int, int, str]]):
        by_ayah_max: dict[int, int] = {}
        for aid, wi, _ in rows_iter:
            if wi > by_ayah_max.get(aid, -1):
                by_ayah_max[aid] = wi

        h = hashlib.sha256()
        batch = []
        for aid, wi, txt in rows_iter:
            surah = aid // 1000
            ayah = aid % 1000
            key = f"{surah}:{ayah}:{wi + 1}"
            is_last = wi == by_ayah_max[aid]
            ttype = classify_token(txt, is_last_in_ayah=is_last)
            h.update(f"{key}={txt}\n".encode("utf-8"))
            batch.append((code, aid, surah, ayah, wi, key, ttype, txt))
        dst.executemany("INSERT INTO words VALUES (?,?,?,?,?,?,?,?)", batch)
        digest = h.hexdigest()
        dst.execute(
            "INSERT INTO scripts VALUES (?,?,?,?)",
            (code, display_name, len(batch), digest),
        )
        script_counts[code] = len(batch)
        digests[code] = digest

    for sid, code, dname in src.execute(
        "SELECT script_id, code, display_name FROM quran_scripts WHERE script_id IN (1,2,3,4) ORDER BY script_id"
    ):
        rows = src.execute(
            "SELECT ayah_id, word_index, text FROM quran_ayah_words WHERE script_id=? ORDER BY ayah_id, word_index",
            (sid,),
        ).fetchall()
        insert_script(code, dname, rows)
        if code == "uthmani":
            # 1-to-1 Unicode-normalized Uthmani for DigitalKhatt V2 (madina.otf) & AmiriQuran
            uni_rows = [(aid, wi, txt.translate(KFGQPC_TO_UNICODE_TRANS)) for aid, wi, txt in rows]
            insert_script("uthmani_unicode", "Uthmani (Standard Unicode)", uni_rows)

    qul_indopak = json.loads((MPREA_QUL_DIR / "indopak" / "indopak.json").read_text("utf-8"))
    qul_imlaei = json.loads((MPREA_QUL_DIR / "imlaei-simple" / "imlaei-simple.json").read_text("utf-8"))
    qul_tajweed = json.loads((MPREA_QUL_DIR / "qpc-hafs-tajweed.json").read_text("utf-8"))

    def qul_to_rows(qul_dict: dict) -> list[tuple[int, int, str]]:
        items = []
        for _, rec in qul_dict.items():
            s = int(rec["surah"])
            a = int(rec["ayah"])
            w = int(rec["word"]) - 1
            items.append((s * 1000 + a, w, html.unescape(rec["text"])))
        items.sort(key=lambda x: (x[0], x[1]))
        return items

    insert_script("indopak_qul", "IndoPak Nastaleeq (QUL)", qul_to_rows(qul_indopak))
    insert_script("imlaei_clean", "Imlaei Simple (Clean)", qul_to_rows(qul_imlaei))

    taj_rows: list[tuple[int, int, str]] = []
    qpc_spans_by_ayah: dict[int, list[tuple[str, str, list[tuple[int, int, int]]]]] = {}
    all_span_rows: list[tuple[str, str, int, int, int]] = []

    for _, rec in sorted(
        qul_tajweed.items(),
        key=lambda kv: (int(kv[1]["surah"]), int(kv[1]["ayah"]), int(kv[1]["word"])),
    ):
        s = int(rec["surah"])
        a = int(rec["ayah"])
        w = int(rec["word"]) - 1
        aid = s * 1000 + a
        key = f"{s}:{a}:{w + 1}"
        plain, spans = parse_qul_word_tajweed(rec["text"])
        taj_rows.append((aid, w, plain))
        for cs, ce, rid in spans:
            all_span_rows.append(("qpc_hafs_tajweed", key, cs, ce, rid))
        qpc_spans_by_ayah.setdefault(aid, []).append((key, plain, spans))

    insert_script("qpc_hafs_tajweed", "QPC Hafs (Tajweed Base)", taj_rows)

    # Reload qpc_hafs_tajweed word rows (after token_type classification) for clean alignment
    qpc_spans_by_key: dict[str, list[tuple[int, int, int]]] = {}
    for _, wk, cs, ce, rid in all_span_rows:
        qpc_spans_by_key.setdefault(wk, []).append((cs, ce, rid))

    qpc_words_by_ayah: dict[int, list[tuple[str, str, list[tuple[int, int, int]]]]] = {}
    for aid, wk, txt, tt in dst.execute(
        "SELECT ayah_id, word_key, text, token_type FROM words WHERE script_code='qpc_hafs_tajweed' ORDER BY ayah_id, word_index"
    ):
        if tt == "word":
            qpc_words_by_ayah.setdefault(aid, []).append((wk, txt, qpc_spans_by_key.get(wk, [])))

    # Project QPC Hafs Tajweed spans cleanly onto uthmani, uthmani_unicode, dk_indopak, and indopak_qul
    for target_script in ("uthmani", "uthmani_unicode", "dk_indopak", "indopak_qul"):
        target_by_ayah: dict[int, list[tuple[str, str]]] = {}
        for aid, wk, txt, tt in dst.execute(
            "SELECT ayah_id, word_key, text, token_type FROM words WHERE script_code=? ORDER BY ayah_id, word_index",
            (target_script,),
        ):
            if tt == "word":
                target_by_ayah.setdefault(aid, []).append((wk, txt))

        for aid, src_words in qpc_words_by_ayah.items():
            dst_words = target_by_ayah.get(aid, [])
            if not dst_words:
                continue
            if len(src_words) == len(dst_words):
                for (_, src_txt, src_sp), (dst_key, dst_txt) in zip(src_words, dst_words):
                    if not src_sp:
                        continue
                    if target_script in ("uthmani", "uthmani_unicode") and src_txt == dst_txt:
                        projected = src_sp
                    else:
                        projected = project_spans_by_cluster(src_txt, src_sp, dst_txt)
                    for cs, ce, rid in projected:
                        all_span_rows.append((target_script, dst_key, cs, ce, rid))
            else:
                # Ayah-level fallback when scripts differ in word/marker tokenization (e.g. 37:130)
                src_joined_parts = []
                src_spans_flat: list[tuple[int, int, int]] = []
                offset = 0
                for _, src_txt, src_sp in src_words:
                    for cs, ce, rid in src_sp:
                        src_spans_flat.append((offset + cs, offset + ce, rid))
                    src_joined_parts.append(src_txt)
                    offset += len(src_txt) + 1
                if not src_spans_flat:
                    continue
                src_joined = " ".join(src_joined_parts)
                dst_joined = " ".join(dt for _, dt in dst_words)
                flat_proj = project_spans_by_cluster(src_joined, src_spans_flat, dst_joined)
                d_off = 0
                for dst_key, dst_txt in dst_words:
                    w_end = d_off + len(dst_txt)
                    for cs, ce, rid in flat_proj:
                        if cs < w_end and ce > d_off:
                            all_span_rows.append(
                                (target_script, dst_key, max(0, cs - d_off), min(len(dst_txt), ce - d_off), rid)
                            )
                    d_off = w_end + 1

    dst.executemany("INSERT INTO tajweed_spans VALUES (?,?,?,?,?)", all_span_rows)

    mushaf_counts: dict[str, int] = {}
    for mid, mcode in src.execute("SELECT mushaf_id, mushaf_code FROM quran_mushafs"):
        rows = src.execute(
            "SELECT page_number, line_number, line_type, is_centered, "
            "start_ayah_id, start_word_index, end_ayah_id, end_word_index, surah_no "
            "FROM quran_mushaf_map WHERE mushaf_id=? ORDER BY page_number, line_number",
            (mid,),
        ).fetchall()
        if rows:
            dst.executemany(
                "INSERT INTO mushaf_lines VALUES (?,?,?,?,?,?,?,?,?,?)",
                [(mcode, *r) for r in rows],
            )
            mushaf_counts[mcode] = len(rows)

    dk_ordered = dst.execute(
        "SELECT ayah_id, word_index FROM words WHERE script_code='dk_indopak' ORDER BY ayah_id, word_index"
    ).fetchall()
    p13_rows = src.execute(
        "SELECT page_number, line_number, line_type, is_centered, first_word_id, last_word_id, surah_number "
        "FROM quran_mushaf_pages WHERE script='indopak_13' ORDER BY page_number, line_number"
    ).fetchall()
    p13_batch = []
    for pno, lno, ltype, centered, fw, lw, sno in p13_rows:
        sa, sw, ea, ew = None, None, None, None
        if ltype == "ayah" and fw is not None and lw is not None:
            f_idx = max(0, min(len(dk_ordered) - 1, fw - 1))
            l_idx = max(0, min(len(dk_ordered) - 1, lw - 1))
            sa, sw = dk_ordered[f_idx]
            ea, ew = dk_ordered[l_idx]
        p13_batch.append(("indopak_13", pno, lno, ltype, centered, sa, sw, ea, ew, sno))
    if p13_batch:
        dst.executemany("INSERT INTO mushaf_lines VALUES (?,?,?,?,?,?,?,?,?,?)", p13_batch)
        mushaf_counts["indopak_13"] = len(p13_batch)

    dst.commit()
    total_taj_words = dst.execute("SELECT COUNT(DISTINCT word_key) FROM tajweed_spans").fetchone()[0]
    total_taj_spans = dst.execute("SELECT COUNT(*) FROM tajweed_spans").fetchone()[0]
    src.close()
    dst.close()

    return S0Report(
        db_path=output_path,
        scripts=script_counts,
        mushafs=mushaf_counts,
        tajweed_words=total_taj_words,
        tajweed_spans=total_taj_spans,
        digests=digests,
    )


if __name__ == "__main__":
    rep = build_s0_database()
    print("S0 DB built:", rep.db_path)
    print("Scripts:", rep.scripts)
    print("Mushafs:", rep.mushafs)
    print("Tajweed words:", rep.tajweed_words, "total spans:", rep.tajweed_spans)
