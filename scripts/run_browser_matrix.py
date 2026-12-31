"""Конкурентная проверка Chrome, Яндекс, Edge и опционально Firefox."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import uuid
import time
from dotenv import dotenv_values
from urllib.parse import urlsplit

from utils.concurrent_runs import identifier, summarize
from utils.browser_lifecycle import lifecycle_summary
from scripts.browser_matrix_watchdog import cancellation_scope, watch_child
from scripts.matrix_schedule import browser_nodes, schedule, slots_for

ROOT = Path(__file__).resolve().parents[1]


def is_ui_node_id(node: object) -> bool:
    if not isinstance(node, str):
        return False
    path, separator, selector = node.partition("::")
    if not separator or not path.startswith("tests/ui/") or not path.endswith(".py"):
        return False
    if not selector or ".." in node or chr(92) in path:
        return False
    # Pytest экранирует не-ASCII параметры только после разделителя пути.
    remainder = re.sub(r"\\(?:u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|x[0-9a-fA-F]{2})", "", selector)
    return chr(92) not in remainder


def validate_plan(plan: dict, environment: dict) -> None:
    if set(plan) != {"nodes", "profiles", "timeout_seconds"}:
        raise ValueError("Неверная схема плана")
    nodes = plan["nodes"]
    if not isinstance(nodes, list) or not nodes or len(set(nodes)) != len(nodes):
        raise ValueError("Нужен непустой список уникальных точных node ID")
    if not all(is_ui_node_id(node) for node in nodes):
        raise ValueError("Допустимы только точные UI node ID внутри tests/ui")
    if type(plan["timeout_seconds"]) is not int or not 1 <= plan["timeout_seconds"] <= 7200:
        raise ValueError("Таймаут должен быть 1–7200 секунд")
    expected_profiles = {"chrome", "yandex", "edge"}
    if isinstance(plan["profiles"], dict) and "firefox" in plan["profiles"]:
        expected_profiles.add("firefox")
    if not isinstance(plan["profiles"], dict) or set(plan["profiles"]) != expected_profiles:
        raise ValueError("Нужны профили Chrome, Яндекс и Edge")
    identities = []
    binaries = []
    for browser, profile in plan["profiles"].items():
        if set(profile) != {"executable", "account_prefix"}:
            raise ValueError("Неверная схема профиля")
        binary = Path(profile["executable"])
        if not binary.is_absolute() or not binary.is_file() or not os.access(binary, os.X_OK):
            raise ValueError("Не найден исполняемый файл браузера")
        binaries.append(binary.resolve())
        prefix = identifier(profile["account_prefix"])
        email = environment.get(prefix + "_EMAIL", "").strip().casefold()
        if not email or not environment.get(prefix + "_PASSWORD"):
            raise ValueError("Не задан отдельный аккаунт браузера")
        identities.append(email)
    if len(set(identities)) != len(expected_profiles) or len(set(binaries)) != len(expected_profiles):
        raise ValueError("Аккаунты и исполняемые файлы браузеров должны различаться")
    slots_for(plan, environment)
    target = urlsplit(environment.get("BASE_URL", ""))
    if target.username or target.password or target.query or target.fragment:
        raise ValueError("Адрес стенда не должен содержать credentials, query или fragment")
    if target.hostname not in {"staging.example.internal", "localhost", "127.0.0.1", "::1"} or target.scheme not in {"http", "https"}:
        raise ValueError("Цель должна быть olddev либо локальная Docker-песочница")
    if environment.get("UI_BASE_URL", environment["BASE_URL"]).rstrip("/") != environment["BASE_URL"].rstrip("/"):
        raise ValueError("API и UI должны относиться к одному стенду")


def matrix_environment(environment: dict) -> dict:
    env = {key: value for key, value in environment.items()
           if not key.endswith(("_EMAIL", "_PASSWORD", "_TOKEN", "_SECRET", "_API_KEY"))
           and not key.startswith(("DB_", "PYTEST_XDIST_", "SLIDER_MATRIX_"))
           and key not in {"PYTEST_ADDOPTS", "PYTEST_PLUGINS", "SLIDER_RUNTIME_EVIDENCE_CAPABILITY_FD"}}
    env["PYTHON_DOTENV_DISABLED"] = "1"
    return env


def read_ledger(directory: Path) -> dict | None:
    try:
        value = json.loads((directory / "ledger.json").read_text())
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None


def check_collection(nodes: list[str], root: Path, environment: dict) -> dict:
    engine = environment.get("SLIDER_COLLECTION_ENGINE", "chromium")
    directory = root / ("collection" if engine == "chromium" else "collection-firefox")
    directory.mkdir(mode=0o700)
    env = matrix_environment(environment)
    env.update(SLIDER_MATRIX_NODES=json.dumps(nodes), SLIDER_MATRIX_LEDGER=str(directory / "ledger.json"))
    command = [str(ROOT / ".venv/bin/python"), "-m", "pytest", "-p", "utils.pytest_browser_matrix",
               "--browser", engine, "--collect-only", "-q", "-p", "no:cacheprovider", *nodes]
    try:
        result = subprocess.run(command, cwd=ROOT, env=env, stdout=subprocess.DEVNULL,
                                stderr=subprocess.PIPE, timeout=45, check=False)
    except subprocess.TimeoutExpired:
        return {"status": "BLOCKED", "phase": "collection", "code": "COLLECTION_TIMEOUT"}
    except OSError:
        return {"status": "BLOCKED", "phase": "collection", "code": "COLLECTION_START_ERROR"}
    return collection_result(nodes, result, read_ledger(directory) or {})


def collection_result(nodes: list[str], result: subprocess.CompletedProcess, ledger: dict) -> dict:
    if result.returncode == 0 and ledger.get("collected") == nodes:
        return {"status": "PASS", "phase": "collection"}
    if ledger.get("issue"):
        return {"status": "BLOCKED", **ledger["issue"]}
    # Сохраняем только node ID из плана. Строка pytest может содержать полный путь или секреты.
    missing = [node for node in nodes if any(
        line.startswith("ERROR: not found:") and line.rstrip().endswith(node)
        for line in result.stderr.decode(errors="replace").splitlines()
    )]
    return {"status": "BLOCKED", "phase": "collection",
            "code": "NODE_NOT_FOUND" if missing else "COLLECTION_FAILED",
            "nodeids": missing, "returncode": result.returncode}


def run_child(browser: str, profile: dict, nodes: list[str], directory: Path, environment: dict, timeout: int,
              cancelled=None) -> dict:
    started = time.monotonic()
    directory.mkdir(mode=0o700)
    (directory / "tmp").mkdir(mode=0o700)
    env = matrix_environment(environment)
    prefix = profile["account_prefix"]
    # Общий ключ 3D-каталога нужен UI-сценариям; остальные секреты не наследуются.
    if environment.get("SKETCHFAB_API_TOKEN"):
        env["SKETCHFAB_API_TOKEN"] = environment["SKETCHFAB_API_TOKEN"]
    writer = identifier(environment.get("SLIDER_MATRIX_WRITER", "local"))
    task = identifier(environment.get("SLIDER_MATRIX_TASK", "framework"))
    env.update({"VALID_" + suffix: environment[prefix + "_" + suffix] for suffix in ("EMAIL", "PASSWORD")})
    env.update(SLIDER_MATRIX_LEDGER=str(directory / "ledger.json"),
               SLIDER_MATRIX_BROWSER=browser, SLIDER_MATRIX_NODES=json.dumps(nodes), SLIDER_MATRIX_NAMESPACE=f"{writer}-{task}-{uuid.uuid4().hex[:12]}-{browser}",
               SLIDER_QA_CHROMIUM_EXECUTABLE=profile["executable"], DEVTOOLS_REPORTS_DIR=str(directory / "devtools"),
               TMPDIR=str(directory / "tmp"),
               SLIDER_MATRIX_LEASE_ROOT=str(Path.home() / ".cache/slider-qa/account-leases"))
    if browser == "firefox":
        env["SLIDER_FIREFOX_EXECUTABLE"] = env.pop("SLIDER_QA_CHROMIUM_EXECUTABLE")
    command = [str(ROOT / ".venv/bin/python"), "-m", "pytest", "-p", "utils.pytest_browser_matrix",
               "--browser", "firefox" if browser == "firefox" else "chromium",
               "--basetemp", str(directory / "tmp" / "pytest"), "--output", str(directory / "playwright"),
               "--alluredir", str(directory / "allure"), *nodes]
    try:
        with subprocess.Popen(command, cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              start_new_session=True) as child:
            code = watch_child(child, directory, browser, nodes, timeout, cancelled, read_ledger)
    except OSError:
        code = 125
    return {"browser": browser, "returncode": code, "ledger": read_ledger(directory),
            "duration_seconds": round(time.monotonic() - started, 3)}


def run_browsers(plan: dict, root: Path, environment: dict) -> list[dict]:
    if "SLIDER_UI_SLOTS" in environment or "firefox" in plan["profiles"]:
        with cancellation_scope() as cancelled:
            return schedule(plan, root, environment, cancelled, run_child)
    children = []
    with cancellation_scope() as cancelled, ThreadPoolExecutor(max_workers=len(plan["profiles"])) as executor:
        futures = {executor.submit(run_child, browser, profile, plan["nodes"], root / browser,
                                   environment, plan["timeout_seconds"], cancelled): browser for browser, profile in plan["profiles"].items()}
        for future in as_completed(futures):
            browser = futures[future]
            try:
                children.append(future.result())
            except Exception:
                children.append({"browser": browser, "returncode": 125, "ledger": None})
            print(json.dumps({"browser": browser, "returncode": children[-1]["returncode"]}), flush=True)
    return children


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    # .env читается только родителем; детям передаётся одна назначенная пара.
    environment = {**{k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}, **os.environ}
    plan = json.loads(args.plan.read_text())
    validate_plan(plan, environment)
    if urlsplit(environment["BASE_URL"]).hostname == "staging.example.internal" and os.getenv("SLIDER_MATRIX_APPROVED") != "1":
        raise ValueError("olddev запускается только через task launcher")
    root = args.output.resolve() / ("run-" + uuid.uuid4().hex)
    root.mkdir(parents=True, mode=0o700)
    started = time.monotonic()
    firefox = "firefox" in plan["profiles"]
    collection = check_collection(plan["nodes"], root, environment)
    if firefox and collection["status"] == "PASS":
        collection = check_collection(browser_nodes(plan["nodes"], "firefox"), root,
                                      {**environment, "SLIDER_COLLECTION_ENGINE": "firefox"})
    children = run_browsers(plan, root, environment) if collection["status"] == "PASS" else []
    summary = summarize(plan["nodes"], children, firefox=firefox)
    summary["lifecycle"] = lifecycle_summary(root)
    summary["expected_profiles"] = sorted(plan["profiles"])
    summary["wall_time_ms"] = round((time.monotonic() - started) * 1000)
    summary["planned_workers"] = len(slots_for(plan, environment))
    batches = root / "batches.json"
    summary["batches"] = json.loads(batches.read_text()) if batches.exists() else []
    summary["actual_workers"] = len({b["slot"] for b in summary["batches"]}) if batches.exists() else len(children)
    reports = [r for child in children for r in (child.get("ledger") or {}).get("reports", [])]
    summary["phase_ms"] = {phase: sum(r.get("duration_ms", 0) for r in reports if r["when"] == phase)
                           for phase in ("setup", "call", "teardown")}
    summary["setup_errors"] = sum(r["when"] == "setup" and r["outcome"] == "failed" for r in reports)
    summary["collection"] = collection
    if collection["status"] != "PASS":
        summary["status"] = "BLOCKED_COLLECTION"
    summary["evidence_sha256"] = os.getenv("SLIDER_MATRIX_EVIDENCE_SHA256")
    summary["credit"] = 0  # Выполнение не заменяет продуктовый verdict и пользовательскую приёмку.
    (root / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    (root / "summary.json").chmod(0o600)
    print(json.dumps({"status": summary["status"], "planned": summary["planned"], "passed": summary["passed"], "collection": collection,
                      "first_issue": summary["first_issue"], "report": str(root / "summary.json")}))
    return 0 if summary["status"] == "PASS" else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, OSError, KeyError, TypeError):
        print("Запуск отклонён: проверьте план, профили и окружение", file=sys.stderr)
        raise SystemExit(2)
