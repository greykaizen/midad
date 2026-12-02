"""Fetch and verify external open fonts, Tajweed spans, and sample QVP/QVL pages."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path

import httpx

from .font_catalog import (
    ASSETS_DIR,
    EXTERNAL_FONTS_DIR,
    EXTERNAL_QVP_DIR,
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
    "001.qvl": "https://cdn.quran.ws/qvp/v0.7.0/001.qvl",
    "002.qvp": "https://cdn.quran.ws/qvp/v0.7.0/002.qvp",
    "002.qvl": "https://cdn.quran.ws/qvp/v0.7.0/002.qvl",
    "atlas.qva": "https://cdn.quran.ws/qvp/v0.7.0/atlas.qva",
    "VERSION.json": "https://cdn.quran.ws/qvp/v0.7.0/VERSION.json",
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


def sync_all(include_full_qvp_tarball: bool = False) -> dict:
    EXTERNAL_FONTS_DIR.mkdir(parents=True, exist_ok=True)
    EXTERNAL_QVP_DIR.mkdir(parents=True, exist_ok=True)
    tajweed_dir = ASSETS_DIR / "tajweed_external"
    tajweed_dir.mkdir(parents=True, exist_ok=True)

    manifest: dict[str, dict] = {"fonts": {}, "tajweed": {}, "qvp": {}}

    with httpx.Client() as client:
        for spec in FONT_CATALOG:
            target = spec.resolved_path()
            if spec.source_kind in ("local_archive", "per_page_dir"):
                if not target.exists():
                    raise FileNotFoundError(f"Missing local archive font for {spec.font_id}: {target}")
            elif spec.source_kind == "http_file":
                if not target.exists():
                    print(f"Downloading {spec.font_id} -> {target.name}")
                    target.write_bytes(download_bytes(client, spec.source_path_or_url))
            elif spec.source_kind == "http_zip":
                if not target.exists():
                    print(f"Downloading zip {spec.font_id} -> {target.name}")
                    blob = download_bytes(client, spec.source_path_or_url)
                    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
                        assert spec.zip_member is not None
                        target.write_bytes(zf.read(spec.zip_member))

            file_for_hash = target if target.is_file() else target / "qpc_page_1.TTF"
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
            manifest["tajweed"][name] = {
                "path": str(dst),
                "bytes": dst.stat().st_size,
                "sha256": sha256_file(dst),
            }

        for name, url in QURAN_WS_ENGINE_SAMPLE_URLS.items():
            dst = EXTERNAL_QVP_DIR / name
            if not dst.exists():
                try:
                    print(f"Downloading quran.ws sample {name}")
                    dst.write_bytes(download_bytes(client, url))
                except Exception as exc:
                    print(f"WARN: optional {name} failed: {exc}")
                    continue
            manifest["qvp"][name] = {
                "path": str(dst),
                "bytes": dst.stat().st_size,
                "sha256": sha256_file(dst),
            }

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
            manifest["qvp"]["full_tarball"] = {
                "path": str(tar_dst),
                "bytes": tar_dst.stat().st_size,
                "sha256": sha256_file(tar_dst),
            }

    manifest_path = ASSETS_DIR / "font_catalog_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    print(f"Wrote manifest -> {manifest_path}")
    return manifest


if __name__ == "__main__":
    sync_all(include_full_qvp_tarball=False)
