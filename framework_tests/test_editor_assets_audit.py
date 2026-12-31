import json
from pathlib import Path

from scripts import editor_assets_audit


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _make_assets(root: Path) -> None:
    (root / "workers").mkdir(parents=True)
    (root / "index.css").write_text("body{color:#111}", encoding="utf-8")
    (root / "index.js").write_text(
        "console.log('boot');\n//# sourceMappingURL=index.js.map\n",
        encoding="utf-8",
    )
    _write_json(
        root / "index.js.map",
        {
            "version": 3,
            "file": "index.js",
            "sources": [
                "../src/components/Header/HeaderEditor.tsx",
                "../src/store/LoadSlidesStore.ts",
                "../src/store/FileStore.ts",
                "../node_modules/react/index.js",
            ],
            "names": ["DebugMenu", "fetchPresentation", "compressImage"],
            "sourcesContent": [
                "data-testid=\"debug-menu-button\" data-testid=\"preview-button\"",
                "function fetchPresentation() { return null }",
                "const compressImage = true",
                "module.exports = React",
            ],
            "mappings": "",
        },
    )
    (root / "workers" / "compressImage.worker.4a5c5782.js").write_text(
        "self.onmessage=()=>{if(file.size<=250000)return postMessage({id:1,blob:null});};",
        encoding="utf-8",
    )
    _write_json(
        root / "workers" / "compressImage.worker.4a5c5782.js.map",
        {
            "version": 3,
            "file": "workers/compressImage.worker.4a5c5782.js",
            "sources": ["../../src/utils/helpers/workers/compressImage.worker.ts"],
            "names": [],
            "sourcesContent": [
                "self.onmessage = async () => { "
                "await createImageBitmap(file); "
                "new OffscreenCanvas(1, 1); "
                "postMessage({ id, blob: null, error: null }); "
                "const limit = 250000; }"
            ],
            "mappings": "",
        },
    )


def test_audit_collects_hashes_sourcemap_summary_and_worker_contract(tmp_path):
    build_out_dir = tmp_path / "assets"
    _make_assets(build_out_dir)

    report = editor_assets_audit.audit_assets(build_out_dir, runtime_base_url=None)

    assert report["status"] == "PASS"
    assert report["assets"]["index.js"]["exists"] is True
    assert len(report["assets"]["index.js"]["sha256"]) == 64
    assert report["sourcemaps"]["index.js.map"]["sources_count"] == 4
    assert report["sourcemaps"]["index.js.map"]["source_groups"]["store"] == 2
    assert "debug-menu-button" in report["sourcemaps"]["index.js.map"]["test_ids"]
    assert report["sourcemaps"]["index.js.map"]["source_hits"]["compressImage"]["count"] == 1
    assert report["worker"]["contract"]["uses_offscreen_canvas"] is True
    assert report["worker"]["contract"]["uses_create_image_bitmap"] is True
    assert report["worker"]["contract"]["has_size_limit_250k"] is True


def test_audit_reports_missing_allowlisted_asset(tmp_path):
    build_out_dir = tmp_path / "assets"
    _make_assets(build_out_dir)
    (build_out_dir / "index.css").unlink()

    report = editor_assets_audit.audit_assets(build_out_dir, runtime_base_url=None)

    assert report["status"] == "FAIL"
    assert report["assets"]["index.css"]["exists"] is False
    assert "missing asset: index.css" in report["failures"]


def test_runtime_comparison_detects_hash_mismatch(tmp_path):
    build_out_dir = tmp_path / "assets"
    runtime_dir = tmp_path / "runtime"
    _make_assets(build_out_dir)
    _make_assets(runtime_dir)
    (runtime_dir / "index.js").write_text("different runtime bundle", encoding="utf-8")

    report = editor_assets_audit.audit_assets(
        build_out_dir,
        runtime_base_url=runtime_dir.as_uri(),
    )

    assert report["status"] == "FAIL"
    assert report["runtime"]["index.css"]["matches_local"] is True
    assert report["runtime"]["index.js"]["matches_local"] is False
    assert "runtime mismatch: index.js" in report["failures"]


def test_report_does_not_dump_sourcemap_sources_content(tmp_path):
    build_out_dir = tmp_path / "assets"
    _make_assets(build_out_dir)

    report = editor_assets_audit.audit_assets(build_out_dir, runtime_base_url=None)
    rendered = json.dumps(report, ensure_ascii=False)

    assert "sourcesContent" not in rendered
    assert "module.exports = React" not in rendered
    assert "data-testid=\\\"debug-menu-button\\\"" not in rendered


def test_cli_writes_json_and_markdown_reports(tmp_path, capsys):
    build_out_dir = tmp_path / "assets"
    json_report = tmp_path / "report.json"
    md_report = tmp_path / "report.md"
    _make_assets(build_out_dir)

    exit_code = editor_assets_audit.main(
        [
            "--build-out-dir",
            str(build_out_dir),
            "--skip-runtime",
            "--output-json",
            str(json_report),
            "--report-md",
            str(md_report),
        ]
    )

    assert exit_code == 0
    assert json.loads(json_report.read_text(encoding="utf-8"))["status"] == "PASS"
    assert "Editor Assets Audit" in md_report.read_text(encoding="utf-8")
    assert json.loads(capsys.readouterr().out)["status"] == "PASS"


def test_cli_returns_nonzero_on_failed_gate(tmp_path):
    build_out_dir = tmp_path / "assets"
    _make_assets(build_out_dir)
    (build_out_dir / "index.js.map").unlink()

    exit_code = editor_assets_audit.main(
        ["--build-out-dir", str(build_out_dir), "--skip-runtime"]
    )

    assert exit_code == 1
