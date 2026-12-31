"""Изоляция ресурсов и строгий учёт конкурентных браузерных прогонов."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import re

from filelock import FileLock, Timeout
from utils.browser_lifecycle import phase


def identifier(value: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", value):
        raise ValueError("Недопустимый идентификатор запуска")
    return value


def account_key(target: str, identity: str) -> str:
    return sha256((target.rstrip("/") + "\0" + identity.strip().casefold()).encode()).hexdigest()


class ResourceLease:
    """Межпроцессная блокировка; ядро освобождает её при аварии владельца."""
    def __init__(self, root: Path, key: str):
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        if root.is_symlink() or root.stat().st_mode & 0o077:
            raise ValueError("Каталог блокировок должен быть приватным")
        path = root / (sha256(key.encode()).hexdigest() + ".lock")
        if path.is_symlink():
            raise ValueError("Символическая ссылка вместо блокировки")
        self.lock = FileLock(path, mode=0o600)

    def __enter__(self):
        try:
            self.lock.acquire(timeout=0)
        except Timeout:
            raise RuntimeError("Ресурс уже занят другим исполнителем") from None
        return self

    def __exit__(self, *args):
        self.lock.release()


class OwnedResources:
    """Удалять можно только объекты, созданные/скопированные этим тестом."""
    def __init__(self, namespace: str):
        self.namespace = namespace
        self.ids = set()

    def created(self, kind: str, resource_id: object):
        self.ids.add((kind, str(resource_id)))
        return resource_id

    def cleanup(self, kind: str, resource_id: object, delete, *, scenario=None):
        self.require_owned(kind, resource_id)
        with phase("cleanup", scenario):
            delete(resource_id)
            self.ids.remove((kind, str(resource_id)))

    def require_owned(self, kind: str, resource_id: object):
        if (kind, str(resource_id)) not in self.ids:
            raise ValueError("Изменение или очистка чужого объекта запрещены")


def valid_ledger_shape(ledger: dict) -> bool:
    reports = ledger.get("reports", [])
    return (isinstance(reports, list) and all(isinstance(row, dict) for row in reports)
            and isinstance(ledger.get("browser"), dict))


def runner_issue(child: dict, expected: list[str]) -> dict | None:
    brand = child["browser"]
    ledger = child.get("ledger")
    if not isinstance(ledger, dict):
        code = "RUN_TIMEOUT" if child.get("returncode") == 124 else "MISSING_LEDGER"
        return {"browser": brand, "phase": "runner", "code": code}
    if not valid_ledger_shape(ledger):
        return {"browser": brand, "phase": "runner", "code": "INVALID_LEDGER"}
    if ledger.get("issue"):
        return {"browser": brand, **ledger["issue"]}
    if (ledger.get("collected") != expected or ledger.get("finished") is not True
            or ledger["browser"].get("brand") != brand
            or any(row.get("nodeid") not in expected for row in ledger.get("reports", []))):
        return {"browser": brand, "phase": "runner", "code": "UNVERIFIED_BROWSER_OR_COLLECTION"}
    return None


def scenario_result(phases: list[dict]) -> tuple[dict, dict | None]:
    counts = {"passed": 0, "failed": 0, "skipped": 0, "errors": 0}
    if (len(phases) == 3 and {row.get("when") for row in phases} == {"setup", "call", "teardown"}
            and all(row.get("outcome") == "passed" for row in phases)):
        counts["passed"] = 1
        return counts, None
    counts["failed"] = sum(row.get("outcome") == "failed" and row.get("when") == "call" for row in phases)
    counts["errors"] = sum(row.get("outcome") == "failed" and row.get("when") != "call" for row in phases)
    counts["skipped"] = sum(row.get("outcome") == "skipped" for row in phases)
    problem = next((row for row in phases if row.get("outcome") != "passed"), {})
    return counts, {"phase": problem.get("when", "runner"), "code": problem.get("code", "INCOMPLETE_SCENARIO")}


def verified_collection(ledger, expected, brand):
    return (isinstance(ledger, dict) and valid_ledger_shape(ledger)
            and ledger.get("collected") == expected and ledger["browser"].get("brand") == brand)


def summarize(expected: list[str], children: list[dict], *, firefox=False) -> dict:
    """PASS требует ровно одного полного терминального результата каждого браузера."""
    expected_browsers = {"chrome", "yandex", "edge"}
    if firefox:
        expected_browsers.add("firefox")
    valid = len(children) == len(expected_browsers) and {
        child.get("browser") for child in children
    } == expected_browsers
    counts = {"passed": 0, "failed": 0, "skipped": 0, "errors": 0}
    retry = {}
    first_issue = None
    for child in sorted(children, key=lambda row: row["browser"]):
        brand = child["browser"]
        issue = runner_issue(child, expected)
        if issue:
            valid = False
            first_issue = first_issue or issue
            ledger = child.get("ledger")
            if not verified_collection(ledger, expected, brand):
                retry[brand] = list(expected)
                continue
        ledger = child["ledger"]
        retry[brand] = []
        for node in expected:
            result, problem = scenario_result([row for row in ledger.get("reports", []) if row.get("nodeid") == node])
            for key in counts:
                counts[key] += result[key]
            if problem:
                retry[brand].append(node)
                first_issue = first_issue or {"browser": brand, "nodeid": node, **problem,
                                              "evidence_ref": f"{brand}/allure"}
        valid &= child.get("returncode") == 0 and ledger.get("exitstatus") == 0 and not retry[brand]
    return {"status": "PASS" if valid else "INCOMPLETE_OR_FAILED",
            "planned": len(expected) * len(expected_browsers),
            **counts, "children": children, "retry_nodeids": retry, "first_issue": first_issue}
