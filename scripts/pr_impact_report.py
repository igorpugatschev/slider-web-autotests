#!/usr/bin/env python3
"""Генерация QA Impact Report из git diff и impact_mapping.json."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).parent.parent
MAPPING_FILE = REPO_ROOT / "impact_mapping.json"

GITLAB_API_BASE = "https://gitlab.example.internal/api/v4"

RISK_ICON = {
    "P0": "🔴",
    "P1": "🟠",
    "P2": "🟡",
    "P3": "🟢",
    "NONE": "⚪",
}


def get_git_diff(diff_range: str) -> list[str]:
    """Возвращает список изменённых файлов в git diff."""
    result = subprocess.run(
        ["git", "diff", "--name-only", diff_range],
        capture_output=True, text=True, cwd=REPO_ROOT,
    )
    if result.returncode != 0:
        print(f"Ошибка git diff: {result.stderr}", file=sys.stderr)
        sys.exit(1)
    return [f.strip() for f in result.stdout.strip().split("\n") if f.strip()]


def load_mapping() -> dict:
    """Загружает impact_mapping.json."""
    if not MAPPING_FILE.exists():
        print("impact_mapping.json не найден. Запусти build_impact_mapping.py", file=sys.stderr)
        sys.exit(1)
    return json.loads(MAPPING_FILE.read_text())


def classify_file(filepath: str, mapping: dict) -> list[dict]:
    """Классифицирует файл: домен, риск, тесты."""
    results = []

    # Проверяем по тестовым файлам
    for tname, tinfo in mapping.get("tests", {}).items():
        if tinfo["file"] in filepath or tname in filepath:
            results.append({
                "file": tinfo["file"],
                "domain": tinfo["domain"],
                "risk": tinfo["risk"],
                "type": "test",
                "endpoints": tinfo.get("endpoints", []),
            })

    # Проверяем по моделям
    for mname, minfo in mapping.get("models", {}).items():
        if minfo["file"] in filepath:
            results.append({
                "file": minfo["file"],
                "domain": minfo["domain"],
                "risk": minfo["risk"],
                "type": "model",
                "endpoints": [],
            })

    # Проверяем по утилитам/клиентам
    for uname, uinfo in mapping.get("utils", {}).items():
        if uinfo["file"] in filepath:
            results.append({
                "file": uinfo["file"],
                "domain": uinfo["domain"],
                "risk": uinfo["risk"],
                "type": "util",
                "endpoints": [],
            })

    # Пробуем угадать домен по пути файла
    if not results:
        path_lower = filepath.lower()
        for domain, risk in mapping.get("domains", {}).items():
            if domain in path_lower:
                results.append({
                    "file": filepath,
                    "domain": domain,
                    "risk": risk,
                    "type": "unknown",
                    "endpoints": [],
                })
                break

    return results


def get_affected_tests(domains: set[str], mapping: dict) -> dict[str, list[str]]:
    """Возвращает тесты для затронутых доменов, сгруппированные по риску."""
    domain_tests = mapping.get("domain_tests", {})
    result = {}
    for domain in domains:
        risk = mapping.get("domains", {}).get(domain, "P3")
        tests = domain_tests.get(domain, [])
        test_files = [mapping.get("tests", {}).get(t, {}).get("file", t) for t in tests]
        if risk not in result:
            result[risk] = []
        result[risk].extend(test_files)
    return result


def generate_report(changed_files: list[str], mapping: dict) -> str:
    """Генерирует markdown-отчёт."""
    lines = []
    lines.append("## 🔍 QA Impact Analysis Report")
    lines.append("")
    lines.append(f"**Изменено файлов:** {len(changed_files)}")
    lines.append("")

    # Классифицируем каждый изменённый файл
    all_impacts = []
    affected_domains = set()

    for f in changed_files:
        impacts = classify_file(f, mapping)
        for imp in impacts:
            all_impacts.append(imp)
            affected_domains.add(imp["domain"])

    # Группируем по риску
    risk_groups = {"P0": [], "P1": [], "P2": [], "P3": [], "NONE": []}
    for imp in all_impacts:
        risk = imp.get("risk", "P3")
        if risk not in risk_groups:
            risk_groups[risk] = []
        risk_groups[risk].append(imp)

    # HIGH RISK (P0-P1)
    high_risk = risk_groups["P0"] + risk_groups["P1"]
    if high_risk:
        lines.append("### 🔴 Высокий риск (P0-P1)")
        lines.append("")
        lines.append("| Файл | Домен | Тип |")
        lines.append("|------|-------|-----|")
        for imp in high_risk:
            icon = RISK_ICON.get(imp["risk"], "⚪")
            lines.append(f"| {imp['file']} | {icon} {imp['domain']} | {imp['type']} |")
        lines.append("")

    # MEDIUM RISK (P2)
    medium_risk = risk_groups["P2"]
    if medium_risk:
        lines.append("### 🟡 Средний риск (P2)")
        lines.append("")
        lines.append("| Файл | Домен | Тип |")
        lines.append("|------|-------|-----|")
        for imp in medium_risk:
            lines.append(f"| {imp['file']} | {imp['domain']} | {imp['type']} |")
        lines.append("")

    # LOW RISK (P3+)
    low_risk = risk_groups["P3"] + risk_groups["NONE"]
    if low_risk:
        lines.append("### 🟢 Низкий риск (P3+)")
        lines.append("")
        for imp in low_risk:
            lines.append(f"- {imp['file']} ({imp['domain']})")
        lines.append("")

    # Test Recommendations
    lines.append("### 🧪 Рекомендации по тестам")
    lines.append("")
    affected_tests = get_affected_tests(affected_domains, mapping)

    recommended_tests = []
    for risk in ["P0", "P1", "P2", "P3", "NONE"]:
        tests = affected_tests.get(risk, [])
        if tests:
            icon = RISK_ICON.get(risk, "⚪")
            for t in tests:
                recommended_tests.append(f"{icon} **{risk}:** `{t}`")

    if recommended_tests:
        lines.append("Приоритет (по риску):")
        lines.append("")
        for t in recommended_tests:
            lines.append(f"- {t}")
    else:
        lines.append("Нет прямых рекомендаций — run `/qa-smoke` для базовой проверки.")

    lines.append("")
    lines.append("---")
    lines.append("*Report generated by QA Impact Analysis*")

    return "\n".join(lines)


def post_to_gitlab(project_id: int, mr_iid: int, report: str):
    """Постит отчёт как комментарий в GitLab MR."""
    token = None
    # Приоритет: GL_TOKEN (личный PAT) → CI_JOB_TOKEN → PRIVATE_TOKEN → GITLAB_TOKEN
    import os
    for var in ["GL_TOKEN", "CI_JOB_TOKEN", "PRIVATE_TOKEN", "GITLAB_TOKEN"]:
        val = os.environ.get(var)
        if val:
            token = val
            break

    if not token:
        print("Нет токена GitLab. Отчёт сохранён локально.", file=sys.stderr)
        return

    import requests
    url = f"{GITLAB_API_BASE}/projects/{project_id}/merge_requests/{mr_iid}/notes"
    headers = {"PRIVATE-TOKEN": token}
    data = {"body": report}

    try:
        resp = requests.post(url, headers=headers, json=data)
        if resp.status_code in (200, 201):
            print(f"Отчёт опубликован: MR !{mr_iid}")
        else:
            print(f"Ошибка публикации: {resp.status_code} {resp.text[:200]}", file=sys.stderr)
    except Exception as e:
        print(f"Ошибка запроса: {e}", file=sys.stderr)


def get_mr_from_env() -> tuple[int, int] | None:
    """Извлекает project_id и MR IID из переменных CI/CD."""
    import os
    pid = os.environ.get("CI_PROJECT_ID")
    mriid = os.environ.get("CI_MERGE_REQUEST_IID")
    if pid and mriid:
        return int(pid), int(mriid)
    return None


def main():
    parser = argparse.ArgumentParser(description="QA Impact Analysis Report")
    parser.add_argument("--diff-range", default="origin/develop...HEAD",
                        help="Git diff range (default: origin/develop...HEAD)")
    parser.add_argument("--post-to-gitlab", action="store_true",
                        help="Опубликовать отчёт в GitLab MR")
    parser.add_argument("--project-id", type=int, default=None,
                        help="ID проекта в GitLab")
    parser.add_argument("--mr-iid", type=int, default=None,
                        help="IID merge request в GitLab")
    parser.add_argument("--output", default=None,
                        help="Сохранить отчёт в файл")
    args = parser.parse_args()

    changed_files = get_git_diff(args.diff_range)
    mapping = load_mapping()
    report = generate_report(changed_files, mapping)

    print(report)

    if args.output:
        Path(args.output).write_text(report)
        print(f"\nОтчёт сохранён: {args.output}")

    if args.post_to_gitlab:
        mr_info = get_mr_from_env()
        pid = args.project_id or (mr_info[0] if mr_info else None)
        mriid = args.mr_iid or (mr_info[1] if mr_info else None)
        if pid and mriid:
            post_to_gitlab(pid, mriid, report)
        else:
            print("Не указан project-id и mr-iid. Публикация пропущена.", file=sys.stderr)


if __name__ == "__main__":
    main()
