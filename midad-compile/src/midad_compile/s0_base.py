"""S0 canonical Quran base: unified word/layout/tajweed tables with SHA-256 digests."""

from __future__ import annotations

import gzip
import hashlib
import html
import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from .codec_writer import encode_mat1, encode_mrm1
from .font_catalog import (
    ASSETS_DIR,
    EXTERNAL_RIWAYAT_DIR,
    EXTERNAL_STUDY_DIR,
    KHUSHU_AUDIO_DB,
    KHUSHU_QURAN_CORE_DB,
    MPREA_QUL_DIR,
    REPO_ROOT,
)

AYAH_NUMBER_RE = re.compile(r"^[\u0660-\u0669\u06f0-\u06f9\u06dd\u06d6-\u06ed\ufeff\u200e\u200f\s]+$")
WAQF_ONLY_RE = re.compile(r"^[\u06d6-\u06ed\u0615\u0617-\u061a\u08d4-\u08e1\ue000-\uf8ff\s]+$")
ARABIC_DIACRITIC_RE = re.compile(r"[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed\u08d3-\u08ff]")

# 7 canonical Waqf rules mapped directly from Unicode pause marks
WAQF_CHAR_TO_CODE: dict[str, int] = {
    "\u06d8": 1,  # Small High Meem Initial Form (Waqf Lazim - Compulsory stop)
    "\u06d9": 2,  # Small High Lam Alef (La - Prohibited stop)
    "\u06da": 3,  # Small High Jeem (Jaiz - Permissible stop)
    "\u06d6": 4,  # Small High Sad with Lam with Alef Maksura (Sila / Wasl Awla - Continue preferred)
    "\u06d7": 5,  # Small High Qaf with Lam with Alef Maksura (Qila / Waqf Awla - Stop preferred)
    "\u06db": 6,  # Small High Three Dots (Mu'anaqah - Embracing stop)
    "\u06dc": 7,  # Small High Seen (Saktah - Brief breath-hold pause)
}

WAQF_GLOSSARY: tuple[dict, ...] = (
    {"code": 1, "key": "lazim", "symbol": "مـ", "name": "Waqf Lazim (Compulsory Stop)", "rule": "Stopping is mandatory to preserve intended meaning."},
    {"code": 2, "key": "mamnu", "symbol": "لا", "name": "La Waqf (Prohibited Stop)", "rule": "Do not stop here because the grammatical clause continues."},
    {"code": 3, "key": "jaiz", "symbol": "ج", "name": "Waqf Jaiz (Permissible)", "rule": "Stopping or continuing are equally permissible."},
    {"code": 4, "key": "wasl_awla", "symbol": "صلے", "name": "Al-Wasl Awla (Continuation Preferred)", "rule": "Continuing recitation is preferred, though pausing for breath is allowed."},
    {"code": 5, "key": "waqf_awla", "symbol": "قلے", "name": "Al-Waqf Awla (Stop Preferred)", "rule": "Stopping here is preferred over continuing."},
    {"code": 6, "key": "muanaqah", "symbol": "ۛ", "name": "Waqf Mu'anaqah (Embracing Stop)", "rule": "Pause at one of the paired three-dot marks, not both."},
    {"code": 7, "key": "saktah", "symbol": "س", "name": "Saktah (Silent Pause)", "rule": "Brief 1–2 beat pause without taking a breath."},
)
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


def classify_waqf_code(text: str) -> int:
    for ch in text:
        code = WAQF_CHAR_TO_CODE.get(ch)
        if code is not None:
            return code
    return 0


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
            waqf_code INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (script_code, ayah_id, word_index)
        );
        CREATE INDEX idx_words_key ON words (script_code, word_key);

        CREATE TABLE riwayah_diffs (
            riwayah_code TEXT NOT NULL,
            surah_no INTEGER NOT NULL,
            ayah_no INTEGER NOT NULL,
            word_pos INTEGER NOT NULL,
            diff_kind INTEGER NOT NULL, -- 1=tashkeel/vocalization diff, 2=rasm/letter diff
            PRIMARY KEY (riwayah_code, surah_no, ayah_no, word_pos)
        );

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
            wcode = classify_waqf_code(txt)
            h.update(f"{key}={txt}\n".encode("utf-8"))
            batch.append((code, aid, surah, ayah, wi, key, ttype, txt, wcode))
        dst.executemany("INSERT INTO words VALUES (?,?,?,?,?,?,?,?,?)", batch)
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

    # Ingest KFGQPC multi-Riwayah JSONs (Warsh, Qaloon, Al-Douri, Shu'bah) when synced
    uthmani_by_ayah: dict[int, list[str]] = {}
    for aid, txt, tt in dst.execute(
        "SELECT ayah_id, text, token_type FROM words WHERE script_code='uthmani' ORDER BY ayah_id, word_index"
    ):
        if tt == "word":
            uthmani_by_ayah.setdefault(aid, []).append(txt)

    riwayah_meta = [
        ("warsh", "warsh_kfgqpc", "Warsh 'an Nafi' (KFGQPC)", "warsh.json"),
        ("qaloon", "qaloon_kfgqpc", "Qaloon 'an Nafi' (KFGQPC)", "qaloon.json"),
        ("douri", "douri_kfgqpc", "Al-Douri 'an Abi 'Amr (KFGQPC)", "douri.json"),
        ("shouba", "shouba_kfgqpc", "Shu'bah 'an 'Asim (KFGQPC)", "shouba.json"),
    ]
    diff_rows: list[tuple[str, int, int, int, int]] = []
    for rcode, scode, dname, fname in riwayah_meta:
        jpath = EXTERNAL_RIWAYAT_DIR / fname
        if not jpath.exists():
            continue
        raw_recs = json.loads(jpath.read_text("utf-8"))
        r_rows: list[tuple[int, int, str]] = []
        # Group page lines sequentially from KFGQPC page + line_start..line_end fields
        page_spans: dict[int, list[tuple[int, list[str], int, int, int]]] = {}
        seen_ayahs: dict[int, int] = {}
        for rec in raw_recs:
            s_no = int(rec["sura_no"])
            a_no = int(rec["aya_no"])
            aid = s_no * 1000 + a_no
            seen_ayahs[aid] = seen_ayahs.get(aid, 0) + 1
            if seen_ayahs[aid] > 1:
                continue
            txt_clean = rec["aya_text"].replace("\xa0", " ").replace("\u200b", "").replace("\ufeff", "").strip()
            toks = [t for t in txt_clean.split() if t]
            if not toks:
                continue
            for wi, tok in enumerate(toks):
                r_rows.append((aid, wi, tok))

            # Compare non-marker words vs Hafs Uthmani for Riwayah diff spans
            hafs_toks = uthmani_by_ayah.get(aid, [])
            r_words = [t for t in toks[:-1]] if AYAH_NUMBER_RE.match(toks[-1]) else toks
            if hafs_toks and len(hafs_toks) == len(r_words):
                for idx, (rw, hw) in enumerate(zip(r_words, hafs_toks)):
                    if rw != hw:
                        rw_base = ARABIC_DIACRITIC_RE.sub("", rw)
                        hw_base = ARABIC_DIACRITIC_RE.sub("", hw)
                        dk = 2 if rw_base != hw_base else 1
                        diff_rows.append((rcode, s_no, a_no, idx + 1, dk))

            p_raw = str(rec.get("page", "1")).split("-")[0].strip()
            p_no = int(p_raw) if p_raw.isdigit() else 1
            l_start = max(1, min(15, int(rec.get("line_start") or 1)))
            l_end = max(l_start, min(15, int(rec.get("line_end") or l_start)))
            page_spans.setdefault(p_no, []).append((aid, toks, l_start, l_end, s_no))

        insert_script(scode, dname, r_rows)

        # Apportion each ayah's words proportionally across [l_start .. l_end] lines in reading order
        mlines_by_key: dict[tuple[str, int, int], list] = {}
        for p_no, ay_list in sorted(page_spans.items()):
            for idx_a, (aid, toks, ls, le, sno) in enumerate(ay_list):
                if aid % 1000 == 1 and sno != 9 and ls >= 2:
                    hdr_line = ls - 1
                    hdr_key = (scode, p_no, hdr_line)
                    if hdr_key not in mlines_by_key:
                        mlines_by_key[hdr_key] = [scode, p_no, hdr_line, "surah_name", 1, None, None, None, None, sno]
                if ls == le or len(toks) == 1:
                    chunks = [(ls, 0, len(toks) - 1)]
                else:
                    prev_ends_on_ls = idx_a > 0 and ay_list[idx_a - 1][3] == ls
                    next_starts_on_le = idx_a + 1 < len(ay_list) and ay_list[idx_a + 1][2] == le
                    line_range = list(range(ls, le + 1))
                    slots = []
                    for ln in line_range:
                        w_slot = 1.0
                        if ln == ls and prev_ends_on_ls:
                            w_slot = 0.5
                        elif ln == le and next_starts_on_le:
                            w_slot = 0.5
                        slots.append(w_slot)
                    tot_slot = sum(slots)
                    word_weights = [float(len(ARABIC_DIACRITIC_RE.sub("", t))) + 1.5 for t in toks]
                    tot_ww = sum(word_weights)
                    chunks = []
                    w_cursor = 0
                    cum_slot = 0.0
                    cum_ww = 0.0
                    for i_ln, (ln, w_slot) in enumerate(zip(line_range, slots)):
                        if i_ln == len(line_range) - 1:
                            if w_cursor < len(toks):
                                chunks.append((ln, w_cursor, len(toks) - 1))
                            break
                        cum_slot += w_slot
                        target_ww = tot_ww * (cum_slot / tot_slot)
                        start_wi = w_cursor
                        while w_cursor < len(toks) - (len(line_range) - 1 - i_ln):
                            if w_cursor > start_wi and cum_ww >= target_ww:
                                break
                            cum_ww += word_weights[w_cursor]
                            w_cursor += 1
                        if w_cursor > start_wi:
                            chunks.append((ln, start_wi, w_cursor - 1))

                for ln, wi0, wi1 in chunks:
                    lkey = (scode, p_no, ln)
                    existing = mlines_by_key.get(lkey)
                    if existing is None or existing[3] != "ayah":
                        mlines_by_key[lkey] = [
                            scode, p_no, ln, "ayah", 1 if p_no <= 2 else 0, aid, wi0, aid, wi1, sno
                        ]
                    else:
                        existing[7] = aid
                        existing[8] = wi1

        if mlines_by_key:
            rows_out = [tuple(mlines_by_key[k]) for k in sorted(mlines_by_key.keys())]
            dst.executemany("INSERT OR IGNORE INTO mushaf_lines VALUES (?,?,?,?,?,?,?,?,?,?)", rows_out)
            mushaf_counts[scode] = len(rows_out)

    if diff_rows:
        dst.executemany("INSERT OR IGNORE INTO riwayah_diffs VALUES (?,?,?,?,?)", diff_rows)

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


def export_study_sidecars(s0_path: Path | None = None) -> dict:
    """Export compact MAT1 audio word timings, MRM1 morphology roots + mutashabihat + Riwayah diffs, and Waqf glossary."""
    if s0_path is None:
        s0_path = ASSETS_DIR / "s0_canonical.db"
    study_dir = REPO_ROOT / "packs" / "study"
    timings_dir = study_dir / "timings"
    timings_dir.mkdir(parents=True, exist_ok=True)

    s0 = sqlite3.connect(s0_path)
    roots_list: list[str] = []
    root_idx_map: dict[str, int] = {}
    word_roots: list[tuple[int, int, int, int]] = []
    seen_wr: set[tuple[int, int, int]] = set()

    morph_file = EXTERNAL_STUDY_DIR / "quran-morphology.txt"
    if morph_file.exists():
        root_re = re.compile(r"ROOT:([^\|\t\s]+)")
        for line in morph_file.read_text("utf-8").splitlines():
            parts = line.split("\t")
            if len(parts) < 4:
                continue
            m = root_re.search(parts[3])
            if not m:
                continue
            coord = parts[0].split(":")
            if len(coord) < 3:
                continue
            s, a, wp = int(coord[0]), int(coord[1]), int(coord[2])
            if (s, a, wp) in seen_wr:
                continue
            seen_wr.add((s, a, wp))
            root_str = m.group(1)
            ridx = root_idx_map.get(root_str)
            if ridx is None:
                ridx = len(roots_list)
                roots_list.append(root_str)
                root_idx_map[root_str] = ridx
            word_roots.append((s, a, wp, ridx))

    qdb = sqlite3.connect(KHUSHU_QURAN_CORE_DB)
    phrase_occs: dict[int, list[tuple[int, int, int, int]]] = {}
    anchors: dict[int, tuple[int, int, int]] = {}
    for pid, asu, aay, w0, w1 in qdb.execute(
        "SELECT phrase_id, source_ayah_id/1000, source_ayah_id%1000, source_word_from, source_word_to FROM quran_mutashabihat_phrases"
    ):
        anchors[pid] = (asu, aay, int(w0 or 1))
    for pid, aid, ranges_json, _ in qdb.execute(
        "SELECT phrase_id, ayah_id, word_ranges, in_ayah_order FROM quran_mutashabihat_phrase_ayah"
    ):
        s_o, a_o = aid // 1000, aid % 1000
        try:
            spans = json.loads(ranges_json)
        except Exception:
            spans = []
        for ws, we in spans:
            phrase_occs.setdefault(pid, []).append((s_o, a_o, int(ws), int(we)))
    mutashabihat_groups = []
    for pid, occs in sorted(phrase_occs.items()):
        ans, ana, _ = anchors.get(pid, (occs[0][0], occs[0][1], 1))
        mutashabihat_groups.append((pid, ans, ana, len(occs), occs))
    qdb.close()

    diff_rows = s0.execute(
        "SELECT riwayah_code, surah_no, ayah_no, word_pos, diff_kind FROM riwayah_diffs ORDER BY riwayah_code, surah_no, ayah_no, word_pos"
    ).fetchall()
    s0.close()

    mrm1_bytes = encode_mrm1(roots_list, word_roots, mutashabihat_groups, diff_rows)
    (study_dir / "study.mrm1").write_bytes(mrm1_bytes)
    (study_dir / "waqf_glossary.json").write_text(json.dumps(list(WAQF_GLOSSARY), indent=2, ensure_ascii=False))

    timings_meta: list[dict] = []
    if KHUSHU_AUDIO_DB.exists():
        adb = sqlite3.connect(KHUSHU_AUDIO_DB)
        rec_names = {
            rid: (f"{rname} ({rstyle})" if rstyle else rname)
            for rid, rname, rstyle in adb.execute("SELECT id, reciter, style FROM recitation_reciters").fetchall()
        } if _has_table(adb, "recitation_reciters") else {}
        for reciter, blob in adb.execute("SELECT reciter, timing_gz FROM recitation_timings ORDER BY reciter"):
            parsed = json.loads(gzip.decompress(blob))
            verses_out = []
            for ch in parsed.get("chapters", []):
                sno = int(ch["chapter"])
                for vs in ch.get("verses", []):
                    segs = vs.get("segments") or []
                    if not segs:
                        continue
                    v_s = int(vs.get("start_ms", 0))
                    v_e = int(vs.get("end_ms", v_s))
                    # Segments in audio.db are 0-based word indices [word_idx, start_ms, end_ms]
                    norm_segs = [(int(sg[0]) + 1, int(sg[1]), int(sg[2])) for sg in segs]
                    verses_out.append((sno, int(vs["verse"]), v_s, v_e, norm_segs))
            if verses_out:
                mat_bytes = encode_mat1(reciter, verses_out)
                (timings_dir / f"{reciter}.mat1").write_bytes(mat_bytes)
                timings_meta.append(
                    {
                        "reciter": reciter,
                        "displayName": rec_names.get(reciter, reciter.replace("_", " ").title()),
                        "verseCount": len(verses_out),
                        "bytes": len(mat_bytes),
                    }
                )
        adb.close()

    idx = {
        "roots": len(roots_list),
        "wordRoots": len(word_roots),
        "mutashabihatPhrases": len(mutashabihat_groups),
        "riwayahDiffs": len(diff_rows),
        "mrm1Bytes": len(mrm1_bytes),
        "timings": timings_meta,
    }
    (study_dir / "index.json").write_text(json.dumps(idx, indent=2, ensure_ascii=False))
    return idx


def _has_table(conn: sqlite3.Connection, table_name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table_name,)).fetchone() is not None


if __name__ == "__main__":
    rep = build_s0_database()
    print("S0 DB built:", rep.db_path)
    print("Scripts:", rep.scripts)
    print("Mushafs:", rep.mushafs)
    print("Tajweed words:", rep.tajweed_words, "total spans:", rep.tajweed_spans)
    study_info = export_study_sidecars(rep.db_path)
    print("Study sidecars:", study_info)
