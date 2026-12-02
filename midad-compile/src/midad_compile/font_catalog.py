"""Authoritative font and edition catalog for MIDAD."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

REPO_ROOT = Path(__file__).resolve().parents[3]
WORKSPACE_ROOT = REPO_ROOT.parent
ASSETS_DIR = REPO_ROOT / "assets"
EXTERNAL_FONTS_DIR = ASSETS_DIR / "fonts_external"
EXTERNAL_QVP_DIR = ASSETS_DIR / "qvp_external"

KHUSHU_DATA_ARCHIVE = WORKSPACE_ROOT / "khushu-data-api" / "archive" / "inventory"
KHUSHU_QURAN_CORE_DB = WORKSPACE_ROOT / "khushu-data-api" / "data" / "packs" / "quran-core.db"
MPREA_QUL_DIR = WORKSPACE_ROOT / "mprea" / "data" / "qul"
MPREA_RECOVERED_DIR = WORKSPACE_ROOT / "mprea" / "data" / "quran_recovered"


@dataclass(frozen=True)
class FontSpec:
    font_id: str
    display_name: str
    tradition: Literal["uthmani", "indopak", "clean", "decorative"]
    script_code: str
    source_kind: Literal["local_archive", "http_file", "http_zip", "per_page_dir"]
    source_path_or_url: str
    filename: str
    zip_member: str | None = None
    scale_multiplier: float = 1.0
    line_height_multiplier: float = 1.75
    supports_tajweed: bool = True
    license_id: str = "OFL-1.1"
    notes: str = ""

    def resolved_path(self) -> Path:
        if self.source_kind == "local_archive":
            return KHUSHU_DATA_ARCHIVE / self.source_path_or_url
        if self.source_kind == "per_page_dir":
            return KHUSHU_DATA_ARCHIVE / self.source_path_or_url
        return EXTERNAL_FONTS_DIR / self.filename

    def to_dict(self) -> dict:
        d = asdict(self)
        d["resolved_path"] = str(self.resolved_path())
        return d


FONT_CATALOG: tuple[FontSpec, ...] = (
    FontSpec(
        font_id="uthmani_hafs",
        display_name="KFGQPC Uthmanic Hafs (Bundled)",
        tradition="uthmani",
        script_code="uthmani",
        source_kind="local_archive",
        source_path_or_url="fonts/quran_text/uthmanic_hafs.ttf",
        filename="uthmanic_hafs.ttf",
        scale_multiplier=1.05,
        line_height_multiplier=1.75,
        supports_tajweed=True,
        license_id="LicenseRef-KFGQPC",
        notes="QuranApp & Khushu-new baseline Uthmani font",
    ),
    FontSpec(
        font_id="uthmani_hafs_v18",
        display_name="KFGQPC Uthmanic Hafs v18 (QUL/Quran.com)",
        tradition="uthmani",
        script_code="uthmani",
        source_kind="http_file",
        source_path_or_url="https://raw.githubusercontent.com/quran/quran.com-frontend-next/production/public/fonts/quran/hafs/uthmanic_hafs/UthmanicHafs1Ver18.ttf",
        filename="UthmanicHafs1Ver18.ttf",
        scale_multiplier=1.05,
        line_height_multiplier=1.75,
        supports_tajweed=True,
        license_id="LicenseRef-KFGQPC",
        notes="Updated KFGQPC Uthmani Hafs with full U+06DF/U+06E0/waqf glyph support",
    ),
    FontSpec(
        font_id="dk_madina_v2",
        display_name="Digital Khatt V2 (Madani Calligraphic)",
        tradition="uthmani",
        script_code="uthmani_unicode",
        source_kind="http_file",
        source_path_or_url="https://raw.githubusercontent.com/DigitalKhatt/madinafont/main/madina.otf",
        filename="madina.otf",
        scale_multiplier=1.0,
        line_height_multiplier=1.80,
        supports_tajweed=True,
        license_id="OFL-1.1",
        notes="DigitalKhatt parametric Madani Mushaf OpenType font with stretchable kashida",
    ),
    FontSpec(
        font_id="dk_old_madina",
        display_name="Digital Khatt Old Madina (1995 Calligraphic)",
        tradition="uthmani",
        script_code="uthmani_unicode",
        source_kind="http_file",
        source_path_or_url="https://raw.githubusercontent.com/DigitalKhatt/oldmadinafont/main/fonts/oldmadina.otf",
        filename="oldmadina.otf",
        scale_multiplier=1.0,
        line_height_multiplier=1.85,
        supports_tajweed=True,
        license_id="OFL-1.1",
        notes="DigitalKhatt calligraphic font modeled on the 1995 Al-Shamiya Madina Mushaf",
    ),
    FontSpec(
        font_id="amiri_quran",
        display_name="Amiri Quran (Classical Cairo Naskh)",
        tradition="uthmani",
        script_code="uthmani_unicode",
        source_kind="http_zip",
        source_path_or_url="https://github.com/aliftype/amiri/releases/download/1.003/Amiri-1.003.zip",
        filename="AmiriQuran.ttf",
        zip_member="Amiri-1.003/AmiriQuran.ttf",
        scale_multiplier=1.0,
        line_height_multiplier=1.95,
        supports_tajweed=True,
        license_id="OFL-1.1",
        notes="AlifType Amiri Quran specialized classical Bulaq/Cairo typesetting",
    ),
    FontSpec(
        font_id="me_quran",
        display_name="Me Quran (Traditional Rounded Naskh)",
        tradition="uthmani",
        script_code="uthmani",
        source_kind="http_file",
        source_path_or_url="https://raw.githubusercontent.com/quran/quran.com-frontend-next/production/public/fonts/quran/hafs/me_quran/me_quran-2.ttf",
        filename="me_quran-2.ttf",
        scale_multiplier=1.0,
        line_height_multiplier=1.85,
        supports_tajweed=True,
        license_id="Freeware-NonCommercial",
        notes="Classic digital Quran Naskh style",
    ),
    FontSpec(
        font_id="indopak_nastaleeq",
        display_name="IndoPak Nastaleeq (Waqf Lazim v4.2.1)",
        tradition="indopak",
        script_code="indopak_qul",
        source_kind="http_file",
        source_path_or_url="https://raw.githubusercontent.com/quran/quran.com-frontend-next/production/public/fonts/quran/hafs/nastaleeq/indopak/indopak-nastaleeq-waqf-lazim-v4.2.1.ttf",
        filename="indopak-nastaleeq-waqf-lazim-v4.2.1.ttf",
        scale_multiplier=1.12,
        line_height_multiplier=2.15,
        supports_tajweed=True,
        license_id="QUL-Community",
        notes="Canonical QUL South Asian Nastaleeq font matching PUA/waqf markers",
    ),
    FontSpec(
        font_id="dk_indopak",
        display_name="Digital Khatt IndoPak (13/15/16-line)",
        tradition="indopak",
        script_code="dk_indopak",
        source_kind="http_file",
        source_path_or_url="https://github.com/DigitalKhatt/indopakfont/releases/download/pre-universal-2026-11-28/DigitalKhattIndoPak.otf",
        filename="DigitalKhattIndoPak.otf",
        scale_multiplier=1.08,
        line_height_multiplier=1.95,
        supports_tajweed=True,
        license_id="OFL-1.1",
        notes="DigitalKhatt IndoPak font matching quran-core.db script_id=4",
    ),
    FontSpec(
        font_id="scheherazade_clean",
        display_name="Scheherazade New (Clear Naskh)",
        tradition="clean",
        script_code="imlaei_clean",
        source_kind="local_archive",
        source_path_or_url="fonts/sunnah/scheherazadenew_regular.ttf",
        filename="scheherazadenew_regular.ttf",
        scale_multiplier=1.0,
        line_height_multiplier=1.80,
        supports_tajweed=False,
        license_id="OFL-1.1",
        notes="SIL open Naskh for simplified/Imlaei & high-legibility mode",
    ),
    FontSpec(
        font_id="noto_naskh_clean",
        display_name="Noto Naskh Arabic (Variable / Clean)",
        tradition="clean",
        script_code="imlaei_clean",
        source_kind="http_file",
        source_path_or_url="https://raw.githubusercontent.com/google/fonts/main/ofl/notonaskharabic/NotoNaskhArabic%5Bwght%5D.ttf",
        filename="NotoNaskhArabic.ttf",
        scale_multiplier=0.95,
        line_height_multiplier=1.75,
        supports_tajweed=False,
        license_id="OFL-1.1",
        notes="Google Noto Naskh Arabic for simplified no-diacritics mode",
    ),
    FontSpec(
        font_id="kfgqpc_uthman_taha",
        display_name="KFGQPC Uthman Taha Naskh (Classic Saudi Print)",
        tradition="clean",
        script_code="imlaei_clean",
        source_kind="local_archive",
        source_path_or_url="fonts/sunnah/kfgqpc_uthman_taha_naskh.ttf",
        filename="kfgqpc_uthman_taha_naskh.ttf",
        scale_multiplier=1.02,
        line_height_multiplier=1.80,
        supports_tajweed=False,
        license_id="LicenseRef-KFGQPC",
        notes="Classic King Fahd Complex Uthman Taha Naskh style with synthesized circular rosettes",
    ),
    FontSpec(
        font_id="noto_nastaliq_clean",
        display_name="Noto Nastaliq (Sweeping Lahori Calligraphy)",
        tradition="indopak",
        script_code="imlaei_clean",
        source_kind="local_archive",
        source_path_or_url="fonts/sunnah/noto_nastaliq_urdu_regular.ttf",
        filename="noto_nastaliq_urdu_regular.ttf",
        scale_multiplier=1.15,
        line_height_multiplier=2.25,
        supports_tajweed=False,
        license_id="OFL-1.1",
        notes="Authentic deeply sloped Lahori Nastaleeq calligraphy (simple script orthography)",
    ),
    FontSpec(
        font_id="kfqpc_v1",
        display_name="King Fahd Complex V1 (1405H Classic Madani)",
        tradition="uthmani",
        script_code="kfqpc_v1",
        source_kind="per_page_dir",
        source_path_or_url="fonts/kfqpc_v1",
        filename="qpc_page_1.TTF",
        scale_multiplier=1.0,
        line_height_multiplier=1.76,
        supports_tajweed=False,
        license_id="LicenseRef-KFGQPC",
        notes="604 page TTFs compiled into deduplicated MIDAD outlines + passage runs",
    ),
    FontSpec(
        font_id="kfqpc_v4",
        display_name="King Fahd Complex V4 (1441H Color Tajweed)",
        tradition="uthmani",
        script_code="kfqpc_v2",
        source_kind="per_page_dir",
        source_path_or_url="fonts/qpc/qpc_v4_tajweed_by_page.tar.zst",
        filename="qpc_page_001.ttf",
        scale_multiplier=1.0,
        line_height_multiplier=1.76,
        supports_tajweed=True,
        license_id="LicenseRef-KFGQPC",
        notes="604 page COLR/CPAL official King Fahd 1441H Tajweed edition + passage runs",
    ),
    FontSpec(
        font_id="quran_common",
        display_name="Quran Common Decorations (Bismillah / Frames / Juz)",
        tradition="decorative",
        script_code="decorative",
        source_kind="local_archive",
        source_path_or_url="fonts/quran_icons/quran_common.ttf",
        filename="quran_common.ttf",
        license_id="QuranApp-GPL-Ref",
    ),
    FontSpec(
        font_id="suracon",
        display_name="Suracon (114 Surah Header Icons)",
        tradition="decorative",
        script_code="decorative",
        source_kind="local_archive",
        source_path_or_url="fonts/quran_icons/suracon.ttf",
        filename="suracon.ttf",
        license_id="QuranApp-GPL-Ref",
    ),
)

FONTS_BY_ID: dict[str, FontSpec] = {f.font_id: f for f in FONT_CATALOG}
