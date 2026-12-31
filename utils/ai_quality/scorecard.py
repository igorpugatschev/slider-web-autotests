"""Scorecard прогона AI-качества: машинночитаемый артефакт рядом с Allure."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DIR = REPO_ROOT / ".reports" / "ai-quality"


@dataclass
class CaseRecord:
    """Результат одного кейса."""

    capability: str
    case_id: str
    checks: list[dict[str, Any]] = field(default_factory=list)
    judge: dict[str, Any] | None = None
    blocking: bool = True

    @property
    def passed(self) -> bool:
        if not self.blocking:
            return True
        return all(check["ok"] for check in self.checks)

    def as_dict(self) -> dict[str, Any]:
        return {
            "capability": self.capability,
            "case_id": self.case_id,
            "blocking": self.blocking,
            "passed": self.passed,
            "checks": self.checks,
            "judge": self.judge,
        }


class Scorecard:
    """Накопитель результатов; пишется один раз за сессию."""

    def __init__(self, path: Path | None = None, environment: dict[str, Any] | None = None):
        self._explicit_path = path
        self._environment = dict(environment or {})
        self._records: list[CaseRecord] = []
        self._written: Path | None = None

    def record(
        self,
        capability: str,
        case_id: str,
        checks: Iterable[Any],
        *,
        judge: dict[str, Any] | None = None,
        blocking: bool = True,
    ) -> CaseRecord:
        """Добавить кейс; `checks` принимает Check или dict."""

        items = [check.as_dict() if hasattr(check, "as_dict") else dict(check) for check in checks]
        record = CaseRecord(
            capability=capability,
            case_id=case_id,
            checks=items,
            judge=judge,
            blocking=blocking,
        )
        self._records.append(record)
        return record

    def summary(self) -> dict[str, Any]:
        """Сводка по возможностям: сколько кейсов, сколько прошло."""

        capabilities: dict[str, dict[str, int]] = {}
        for record in self._records:
            bucket = capabilities.setdefault(record.capability, {"cases": 0, "passed": 0, "failed": 0})
            bucket["cases"] += 1
            bucket["passed" if record.passed else "failed"] += 1
        return {
            "cases": len(self._records),
            "passed": sum(1 for record in self._records if record.passed),
            "failed": sum(1 for record in self._records if not record.passed),
            "capabilities": capabilities,
        }

    def write(self, path: Path | None = None) -> Path:
        """Записать scorecard в JSON; повторный вызов перезаписывает файл."""

        target = path or self._explicit_path or (
            DEFAULT_DIR / f"scorecard-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        document = {
            "schema_version": 1,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "environment": self._environment,
            "summary": self.summary(),
            "cases": [record.as_dict() for record in self._records],
        }
        target.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
        self._written = target
        return target

    @property
    def written_path(self) -> Path | None:
        return self._written
