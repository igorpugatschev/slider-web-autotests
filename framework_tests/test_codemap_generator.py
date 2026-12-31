from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
GENERATOR = ROOT / "scripts" / "codemap-generate.mjs"


def _git(repository: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args],
        cwd=repository,
        check=True,
        capture_output=True,
        text=True,
    )


def _write(repository: Path, relative: str, content: str) -> None:
    target = repository / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def _repository(tmp_path: Path) -> Path:
    repository = tmp_path / "repository"
    repository.mkdir()
    _git(repository, "init", "-b", "main")
    _write(repository, "clients/api_client.py", "class APIClient:\n    pass\n")
    _write(repository, "config/settings.py", "ENVIRONMENT = 'test-fixture'\n")
    _write(
        repository,
        "tests/test_api.py",
        "from clients.api_client import APIClient\n\ndef test_client():\n    assert APIClient()\n",
    )
    _write(
        repository,
        "framework_tests/test_contract.py",
        "from config.settings import BASE_URL\n\ndef test_url():\n    assert BASE_URL\n",
    )
    _git(repository, "add", ".")
    _git(
        repository,
        "-c",
        "user.name=Codemap Test",
        "-c",
        "user.email=codemap@example.invalid",
        "commit",
        "-m",
        "fixture",
    )
    return repository


def _run(repository: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["node", str(GENERATOR), "--root", str(repository), *extra],
        check=False,
        capture_output=True,
        text=True,
    )


def test_generator_is_repository_local_and_maps_test_dependencies(tmp_path: Path) -> None:
    repository = _repository(tmp_path)

    result = _run(repository)

    assert result.returncode == 0, result.stderr
    codemap = json.loads((repository / "docs/codemap/codemap.json").read_text())
    edges = {(edge["from"], edge["to"], edge["type"]) for edge in codemap["edges"]}
    assert ("tests", "clients", "imports") in edges
    assert ("clients", "tests", "covered_by") in edges
    assert ("framework-tests", "config", "imports") in edges
    assert ("config", "framework-tests", "covered_by") in edges
    assert codemap["schema_version"] == 2
    assert all(edge["status"] == "proven" for edge in codemap["edges"])
    assert (repository / "docs/codemap/codemap.html").is_file()
    assert (repository / "docs/codemap/codemap.lock").is_file()


def test_check_detects_changed_source_without_rewriting_artifacts(tmp_path: Path) -> None:
    repository = _repository(tmp_path)
    assert _run(repository).returncode == 0
    before = (repository / "docs/codemap/codemap.json").read_bytes()
    _write(repository, "clients/api_client.py", "class APIClient:\n    changed = True\n")

    result = _run(repository, "--check")

    assert result.returncode == 1
    assert "stale modules: clients" in result.stderr
    assert (repository / "docs/codemap/codemap.json").read_bytes() == before


def test_check_accepts_matching_source_and_ignores_codemap_outputs(tmp_path: Path) -> None:
    repository = _repository(tmp_path)
    assert _run(repository).returncode == 0

    result = _run(repository, "--check")

    assert result.returncode == 0, result.stderr
    assert "CODEMAP CHECK: PASS" in result.stdout


def test_project_uses_its_own_generator() -> None:
    source = GENERATOR.read_text(encoding="utf-8")

    assert "slider-web-control-plane" not in source
    assert "docs/codemap" in source
    assert shutil.which("node") is not None
