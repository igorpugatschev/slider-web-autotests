#!/usr/bin/env python3
"""Gate-аудит build output Редактора Slider AI.

Скрипт проверяет фиксированный allowlist production-assets, строит безопасный
summary sourcemap без sourcesContent и, опционально, сравнивает локальный build
с runtime-версией на olddev или в file:// каталоге.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import urlopen

DEFAULT_BUILD_OUT_DIR = Path(
    "/Volumes/SliderCS/slider/flask-slider-webeditor/frontend/editor-static/assets"
)
DEFAULT_RUNTIME_BASE_URL = "https://staging.example.internal/frontend/editor-static/assets"

ALLOWLIST = (
    "index.css",
    "index.js",
    "index.js.map",
    "workers/compressImage.worker.4a5c5782.js",
    "workers/compressImage.worker.4a5c5782.js.map",
)

TEST_ID_RE = re.compile(r"data-testid=[\"']([^\"']+)[\"']")
SIZE_LIMIT_250K_RE = re.compile(r"\b(?:250_?000|25e4)\b", re.IGNORECASE)
SOURCE_HIT_TERMS = (
    "DebugStore",
    "DebugMenu",
    "GlobalStateStore",
    "LoadSlidesStore",
    "SlideStore",
    "ItemStore",
    "GlobalSettingsStore",
    "compressImage",
    "debug-menu-button",
    "export-btn",
    "preview-button",
    "show-templates-btn",
    "fetchPresentation",
    "fonts-sync",
)
SOURCE_HIT_SAMPLE_LIMIT = 25


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _read_asset(path: Path) -> bytes:
    return path.read_bytes()


def _source_group(source: str) -> str:
    normalized = source.replace("\\", "/")
    if "node_modules/" in normalized:
        return "node_modules"
    if "webpack/" in normalized or normalized.startswith("webpack"):
        return "webpack"

    for marker in ("components", "store", "lib", "services", "utils", "pages", "assets", "workers"):
        if f"/{marker}/" in normalized or normalized.startswith(f"../src/{marker}/"):
            return marker
    return "other"


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def summarize_sourcemap(path: Path) -> dict:
    payload = _load_json(path)
    sources = list(payload.get("sources") or [])
    names = list(payload.get("names") or [])
    sources_content = list(payload.get("sourcesContent") or [])

    groups: dict[str, int] = {}
    for source in sources:
        group = _source_group(source)
        groups[group] = groups.get(group, 0) + 1

    test_ids = set()
    source_hits: dict[str, list[str]] = {term: [] for term in SOURCE_HIT_TERMS}
    searchable_by_source: dict[str, str] = {}

    for index, source in enumerate(sources):
        content = sources_content[index] if index < len(sources_content) else ""
        searchable = f"{source}\n{content}"
        searchable_by_source[source] = searchable

        for match in TEST_ID_RE.finditer(content):
            test_ids.add(match.group(1))

    for term in SOURCE_HIT_TERMS:
        for source, searchable in searchable_by_source.items():
            if term in searchable:
                source_hits[term].append(source)

    return {
        "version": payload.get("version"),
        "file": payload.get("file"),
        "sources_count": len(sources),
        "names_count": len(names),
        "has_sources_content": bool(sources_content),
        "sources_content_count": len(sources_content),
        "source_groups": dict(sorted(groups.items())),
        "test_ids": sorted(test_ids),
        "source_hits": {
            term: {
                "count": len(sorted(paths)),
                "samples": sorted(paths)[:SOURCE_HIT_SAMPLE_LIMIT],
            }
            for term, paths in source_hits.items()
            if paths
        },
    }


def summarize_worker_contract(worker_js_path: Path, worker_map_path: Path) -> dict:
    payload = _load_json(worker_map_path)
    sources_content = "\n".join(payload.get("sourcesContent") or [])
    worker_js = worker_js_path.read_text(encoding="utf-8") if worker_js_path.exists() else ""
    searchable = f"{sources_content}\n{worker_js}"

    return {
        "map": summarize_sourcemap(worker_map_path),
        "contract": {
            "has_onmessage": "onmessage" in searchable,
            "posts_messages": "postMessage" in searchable,
            "uses_offscreen_canvas": "OffscreenCanvas" in searchable,
            "uses_create_image_bitmap": "createImageBitmap" in searchable,
            "reports_error": "error" in searchable,
            "has_size_limit_250k": bool(SIZE_LIMIT_250K_RE.search(searchable)),
        },
    }


def _runtime_url(base_url: str, rel_path: str) -> str:
    return urljoin(base_url.rstrip("/") + "/", rel_path)


def _read_runtime_bytes(base_url: str, rel_path: str, timeout: float = 20.0) -> bytes:
    with urlopen(_runtime_url(base_url, rel_path), timeout=timeout) as response:
        return response.read()


def _asset_info(build_out_dir: Path, rel_path: str) -> dict:
    path = build_out_dir / rel_path
    if not path.exists():
        return {"exists": False}

    payload = _read_asset(path)
    return {
        "exists": True,
        "size": len(payload),
        "sha256": sha256_bytes(payload),
        "mtime": path.stat().st_mtime,
    }


def audit_assets(build_out_dir: Path | str, runtime_base_url: str | None = DEFAULT_RUNTIME_BASE_URL) -> dict:
    build_out_dir = Path(build_out_dir)
    failures: list[str] = []
    assets: dict[str, dict] = {}

    for rel_path in ALLOWLIST:
        info = _asset_info(build_out_dir, rel_path)
        assets[rel_path] = info
        if not info["exists"]:
            failures.append(f"missing asset: {rel_path}")

    sourcemaps: dict[str, dict] = {}
    for rel_path in ("index.js.map", "workers/compressImage.worker.4a5c5782.js.map"):
        if not assets[rel_path]["exists"]:
            continue
        try:
            sourcemaps[rel_path] = summarize_sourcemap(build_out_dir / rel_path)
        except (OSError, json.JSONDecodeError) as exc:
            failures.append(f"invalid sourcemap: {rel_path}: {exc}")

    worker = {}
    worker_js = "workers/compressImage.worker.4a5c5782.js"
    worker_map = "workers/compressImage.worker.4a5c5782.js.map"
    if assets[worker_map]["exists"]:
        try:
            worker = summarize_worker_contract(build_out_dir / worker_js, build_out_dir / worker_map)
        except (OSError, json.JSONDecodeError) as exc:
            failures.append(f"invalid worker sourcemap: {exc}")

    runtime: dict[str, dict] = {}
    if runtime_base_url:
        for rel_path, local_info in assets.items():
            if not local_info["exists"]:
                continue
            try:
                runtime_payload = _read_runtime_bytes(runtime_base_url, rel_path)
            except OSError as exc:
                runtime[rel_path] = {
                    "url": _runtime_url(runtime_base_url, rel_path),
                    "reachable": False,
                    "error": str(exc),
                    "matches_local": False,
                }
                failures.append(f"runtime fetch failed: {rel_path}")
                continue

            runtime_sha = sha256_bytes(runtime_payload)
            matches = runtime_sha == local_info["sha256"]
            runtime[rel_path] = {
                "url": _runtime_url(runtime_base_url, rel_path),
                "reachable": True,
                "size": len(runtime_payload),
                "sha256": runtime_sha,
                "matches_local": matches,
            }
            if not matches:
                failures.append(f"runtime mismatch: {rel_path}")

    return {
        "status": "PASS" if not failures else "FAIL",
        "build_out_dir": str(build_out_dir),
        "runtime_base_url": runtime_base_url,
        "allowlist": list(ALLOWLIST),
        "assets": assets,
        "runtime": runtime,
        "sourcemaps": sourcemaps,
        "worker": worker,
        "failures": failures,
    }


def render_markdown(report: dict) -> str:
    lines = [
        "# Editor Assets Audit",
        "",
        f"- Status: `{report['status']}`",
        f"- Build output: `{report['build_out_dir']}`",
        f"- Runtime: `{report['runtime_base_url'] or 'skipped'}`",
        "",
        "## Assets",
        "",
        "| Asset | Exists | Size | SHA-256 | Runtime match |",
        "|---|---:|---:|---|---:|",
    ]

    for rel_path in report["allowlist"]:
        asset = report["assets"][rel_path]
        runtime = report["runtime"].get(rel_path, {})
        lines.append(
            "| {path} | {exists} | {size} | {sha} | {match} |".format(
                path=rel_path,
                exists=str(asset.get("exists")),
                size=asset.get("size", ""),
                sha=asset.get("sha256", "")[:12],
                match=runtime.get("matches_local", "skipped"),
            )
        )

    lines.extend(["", "## Source Maps", ""])
    for rel_path, summary in report["sourcemaps"].items():
        lines.extend(
            [
                f"### `{rel_path}`",
                "",
                f"- Sources: `{summary['sources_count']}`",
                f"- Names: `{summary['names_count']}`",
                f"- sourcesContent present: `{summary['has_sources_content']}`",
                f"- Test IDs: `{', '.join(summary['test_ids']) or 'none'}`",
                "",
            ]
        )

    if report["failures"]:
        lines.extend(["## Failures", ""])
        lines.extend(f"- {failure}" for failure in report["failures"])
        lines.append("")

    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-out-dir", type=Path, default=DEFAULT_BUILD_OUT_DIR)
    parser.add_argument("--runtime-base-url", default=DEFAULT_RUNTIME_BASE_URL)
    parser.add_argument("--skip-runtime", action="store_true")
    parser.add_argument("--output-json", type=Path)
    parser.add_argument("--report-md", type=Path)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    runtime_base_url = None if args.skip_runtime else args.runtime_base_url
    report = audit_assets(args.build_out_dir, runtime_base_url=runtime_base_url)
    rendered_json = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)

    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(rendered_json + "\n", encoding="utf-8")

    if args.report_md:
        args.report_md.parent.mkdir(parents=True, exist_ok=True)
        args.report_md.write_text(render_markdown(report), encoding="utf-8")

    print(rendered_json)
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
