"""Fetch and verify external open fonts, Tajweed spans, Riwayat texts, morphology, and full 604p QVP1/QVL1/QVO."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import tarfile
import zipfile
from pathlib import Path

import httpx

from .font_catalog import (
    ASSETS_DIR,
    EXTERNAL_FONTS_DIR,
    EXTERNAL_QVP_DIR,
    EXTERNAL_QVP_FULL_DIR,
    EXTERNAL_RIWAYAT_DIR,
    EXTERNAL_STUDY_DIR,
    FONT_CATALOG,
)

QURAN_WS_TAJWEED_URLS = {
    "uthmani-hafs.json": "https://raw.githubusercontent.com/quran-ws/quran-tajweed/main/editions/uthmani-hafs.json",
    "hafs-quran-text.json": "https://raw.githubusercontent.com/quran-ws/quran-tajweed/main/editions/hafs-quran-text.json",
}

QURAN_WS_ENGINE_SAMPLE_URLS = {
    "042.qvp": "https://github.com/quran-ws/quran-engine/releases/download/data-v0.7.0/042.qvp",
    "042.qvl": "https://github.com/quran-ws/quran-engine/releases/download/data-v0.7.0/042.qvl",
    "ornaments.qvo": "https://github.com/quran-ws/quran-engine/releases/download/data-v0.7.0/ornaments.qvo",
    "001.qvp": "https://cdn.quran.ws/qvp/v0.7.0/001.qvp",
    "001.qvl": "https://cdn.jsdelivr.net/gh/quran-ws/quran-engine@data-v0.7.0/001.qvl",
    "002.qvp": "https://cdn.quran.ws/qvp/v0.7.0/002.qvp",
    "002.qvl": "https://cdn.quran.ws/qvp/v0.7.0/002.qvl",
    "atlas.qva": "https://cdn.quran.ws/qvp/v0.7.0/atlas.qva",
    "VERSION.json": "https://cdn.quran.ws/qvp/v0.7.0/VERSION.json",
}

RIWAYAT_DATA_URLS = {
    "warsh.json": "https://raw.githubusercontent.com/thetruetruth/quran-data-kfgqpc/main/warsh/data/warshData_v10.json",
    "qaloon.json": "https://raw.githubusercontent.com/thetruetruth/quran-data-kfgqpc/main/qaloon/data/QaloonData_v10.json",
    "douri.json": "https://raw.githubusercontent.com/thetruetruth/quran-data-kfgqpc/main/doori/data/DooriData_v09.json",
    "shouba.json": "https://raw.githubusercontent.com/thetruetruth/quran-data-kfgqpc/main/shouba/data/ShoubaData08.json",
}

STUDY_DATA_URLS = {
    "quran-morphology.txt": "https://raw.githubusercontent.com/mustafa0x/quran-morphology/master/quran-morphology.txt",
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def download_bytes(client: httpx.Client, url: str) -> bytes:
    resp = client.get(url, follow_redirects=True, timeout=60.0)
    resp.raise_for_status()
    return resp.content


def _extract_qvp_tarball(tar_path: Path, out_dir: Path) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    with tarfile.open(tar_path, "r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            name = Path(member.name).name
            if member.name.endswith((".qvp", ".qvl", ".qvo", ".qva", "VERSION.json")) or "surah-names" in member.name:
                rel = Path(member.name)
                # Strip leading top folder if present
                parts = rel.parts[1:] if len(rel.parts) > 1 and rel.parts[0].startswith("quran-engine") else rel.parts
                dst = out_dir.joinpath(*parts)
                dst.parent.mkdir(parents=True, exist_ok=True)
                if not dst.exists():
                    src_f = tf.extractfile(member)
                    if src_f is not None:
                        dst.write_bytes(src_f.read())
                count += 1
    return count


def sync_all(
    include_full_qvp_tarball: bool = False,
    include_qpc_v2: bool = False,
    optional_fonts: bool = True,
) -> dict:
    EXTERNAL_FONTS_DIR.mkdir(parents=True, exist_ok=True)
    EXTERNAL_QVP_DIR.mkdir(parents=True, exist_ok=True)
    EXTERNAL_RIWAYAT_DIR.mkdir(parents=True, exist_ok=True)
    EXTERNAL_STUDY_DIR.mkdir(parents=True, exist_ok=True)
    tajweed_dir = ASSETS_DIR / "tajweed_external"
    tajweed_dir.mkdir(parents=True, exist_ok=True)

    manifest: dict[str, dict] = {"fonts": {}, "tajweed": {}, "qvp": {}, "riwayat": {}, "study": {}}

    with httpx.Client() as client:
        for spec in FONT_CATALOG:
            target = spec.resolved_path()
            if spec.source_kind == "local_archive":
                if not target.exists():
                    raise FileNotFoundError(f"Missing local archive font for {spec.font_id}: {target}")
            elif spec.source_kind == "per_page_dir":
                if not target.exists():
                    raise FileNotFoundError(f"Missing per-page font archive for {spec.font_id}: {target}")
            elif spec.source_kind == "http_per_page_ttf":
                if not include_qpc_v2 and not (target / "p1.ttf").exists():
                    continue
                target.mkdir(parents=True, exist_ok=True)
                if include_qpc_v2:
                    for pno in range(1, 605):
                        pt = target / f"p{pno}.ttf"
                        if not pt.exists():
                            pt.write_bytes(download_bytes(client, spec.source_path_or_url.format(page=pno)))
                            if pno % 100 == 0:
                                print(f"  Downloaded {spec.font_id} p{pno}/604")
            elif spec.source_kind == "http_file":
                if not target.exists():
                    print(f"Downloading {spec.font_id} -> {target.name}")
                    try:
                        target.write_bytes(download_bytes(client, spec.source_path_or_url))
                    except Exception as exc:
                        if optional_fonts:
                            print(f"WARN: optional font {spec.font_id} failed: {exc}")
                            continue
                        raise
            elif spec.source_kind == "http_zip":
                if not target.exists():
                    print(f"Downloading zip {spec.font_id} -> {target.name}")
                    blob = download_bytes(client, spec.source_path_or_url)
                    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
                        assert spec.zip_member is not None
                        target.write_bytes(zf.read(spec.zip_member))

            if spec.source_kind == "per_page_dir":
                file_for_hash = target if target.is_file() else target / "qpc_page_1.TTF"
            elif spec.source_kind == "http_per_page_ttf":
                file_for_hash = target / "p1.ttf"
                if not file_for_hash.exists():
                    continue
            else:
                file_for_hash = target

            if file_for_hash.exists():
                manifest["fonts"][spec.font_id] = {
                    **spec.to_dict(),
                    "bytes": file_for_hash.stat().st_size,
                    "sha256": sha256_file(file_for_hash),
                }

        for name, url in QURAN_WS_TAJWEED_URLS.items():
            dst = tajweed_dir / name
            if not dst.exists():
                print(f"Downloading tajweed corpus {name}")
                dst.write_bytes(download_bytes(client, url))
            manifest["tajweed"][name] = {"path": str(dst), "bytes": dst.stat().st_size, "sha256": sha256_file(dst)}

        for name, url in RIWAYAT_DATA_URLS.items():
            dst = EXTERNAL_RIWAYAT_DIR / name
            if not dst.exists():
                print(f"Downloading riwayah text {name}")
                dst.write_bytes(download_bytes(client, url))
            manifest["riwayat"][name] = {"path": str(dst), "bytes": dst.stat().st_size, "sha256": sha256_file(dst)}

        for name, url in STUDY_DATA_URLS.items():
            dst = EXTERNAL_STUDY_DIR / name
            if not dst.exists():
                print(f"Downloading study corpus {name}")
                dst.write_bytes(download_bytes(client, url))
            manifest["study"][name] = {"path": str(dst), "bytes": dst.stat().st_size, "sha256": sha256_file(dst)}

        for name, url in QURAN_WS_ENGINE_SAMPLE_URLS.items():
            dst = EXTERNAL_QVP_DIR / name
            if not dst.exists():
                try:
                    print(f"Downloading quran.ws sample {name}")
                    dst.write_bytes(download_bytes(client, url))
                except Exception as exc:
                    print(f"WARN: optional {name} failed: {exc}")
                    continue
            manifest["qvp"][name] = {"path": str(dst), "bytes": dst.stat().st_size, "sha256": sha256_file(dst)}

        if include_full_qvp_tarball:
            tar_dst = EXTERNAL_QVP_DIR / "quran-engine-pages-hafs-kfgqpc.tar.gz"
            if not tar_dst.exists():
                url = "https://github.com/quran-ws/quran-engine/releases/download/data-v0.7.0/quran-engine-pages-hafs-kfgqpc.tar.gz"
                print(f"Downloading full QVP tarball -> {tar_dst}")
                with client.stream("GET", url, follow_redirects=True, timeout=180.0) as r:
                    r.raise_for_status()
                    with tar_dst.open("wb") as f:
                        for chunk in r.iter_bytes():
                            f.write(chunk)
            extracted = _extract_qvp_tarball(tar_dst, EXTERNAL_QVP_FULL_DIR)
            print(f"Extracted {extracted} QVP1/QVL1/QVO files -> {EXTERNAL_QVP_FULL_DIR}")
            manifest["qvp"]["full_tarball"] = {
                "path": str(tar_dst),
                "bytes": tar_dst.stat().st_size,
                "sha256": sha256_file(tar_dst),
                "extractedCount": extracted,
            }

    manifest_path = ASSETS_DIR / "font_catalog_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    print(f"Wrote manifest -> {manifest_path}")
    return manifest


def main() -> None:
    p = argparse.ArgumentParser(description="Sync external fonts, Riwayat, morphology, and QVP assets")
    p.add_argument("--full-qvp", action="store_true", help="Download and extract full 604p quran.ws QVP1/QVL1/QVO tarball")
    p.add_argument("--qpc-v2", action="store_true", help="Download all 604 KFGQPC V2 (1421H) TTF files")
    args = p.parse_args()
    sync_all(include_full_qvp_tarball=args.full_qvp, include_qpc_v2=args.qpc_v2)


if __name__ == "__main__":
    main()
