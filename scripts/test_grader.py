#!/usr/bin/env python3
"""Grade pytest test quality A-F. 14 checks per file."""

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).parent.parent
TEST_DIR = REPO_ROOT / "tests"

GITLAB_API_BASE = "https://gitlab.example.internal/api/v4"

CHECKS = [
    "imports", "allure_feature", "allure_story", "allure_steps",
    "assertions", "fixtures", "time_sleep", "hardcoded_creds",
    "naming", "skip_with_reason", "length", "docstring",
    "parametrize_data", "selector_quality",
]

CHECK_DESC = {
    "imports": "Import pytest + allure",
    "allure_feature": "@allure.feature() decorator",
    "allure_story": "@allure.story() decorator",
    "allure_steps": "allure.step() blocks",
    "assertions": "Assert statements (>=2 avg/func)",
    "fixtures": "Uses fixtures (not direct setup)",
    "time_sleep": "No time.sleep() antipattern",
    "hardcoded_creds": "No hardcoded credentials",
    "naming": "File naming test_<feature>.py",
    "skip_with_reason": "Skip with reason for all skips",
    "length": "Reasonable function length (5-200 lines)",
    "docstring": "Has module docstring",
    "parametrize_data": "Parametrized with proper data",
    "selector_quality": "No XPath/nth-child/ui selectors",
}

CHECK_MAX: dict[str, int] = {
    "imports": 5, "allure_feature": 10, "allure_story": 5, "allure_steps": 15,
    "assertions": 20, "fixtures": 10, "time_sleep": 5, "hardcoded_creds": 5,
    "naming": 5, "skip_with_reason": 5, "length": 5, "docstring": 5,
    "parametrize_data": 5, "selector_quality": 5,
}
TOTAL_MAX = sum(CHECK_MAX.values())

CONFIG_FILENAME = ".slider-testrc.json"

CHECK_ISSUE_MAP = {
    "imports": "Missing `import",
    "allure_feature": "No @allure.feature",
    "allure_story": "No @allure.story",
    "allure_steps": "allure.step()",
    "assertions": "assert/func",
    "fixtures": "funcs use fixtures",
    "time_sleep": "time.sleep()",
    "hardcoded_creds": "Hardcoded emails",
    "naming": "Filename",
    "skip_with_reason": "skip markers without reason",
    "length": "functions",
    "docstring": "No module docstring",
    "parametrize_data": "",
    "selector_quality": "selectors",
}


def grade_scale(score: float) -> str:
    if score >= 90: return "A"
    if score >= 75: return "B"
    if score >= 60: return "C"
    if score >= 40: return "D"
    return "F"


def find_config(search_path: Path) -> dict:
    current = search_path.resolve()
    while True:
        config_path = current / CONFIG_FILENAME
        if config_path.exists():
            try:
                with open(config_path) as f:
                    return json.load(f)
            except (json.JSONDecodeError, OSError):
                pass
        if current.parent == current:
            break
        current = current.parent
    return {}


def get_function_bodies(filepath: Path) -> list[dict[str, Any]]:
    text = filepath.read_text(encoding="utf-8")
    lines = text.split("\n")
    funcs = []

    for i, line in enumerate(lines):
        m = re.search(r"def (test_\w+)\(", line)
        if m:
            funcs.append({"name": m.group(1), "start": i})

    for i, func in enumerate(funcs):
        if i + 1 < len(funcs):
            end = funcs[i + 1]["start"]
        else:
            end = len(lines)
        func["body"] = "\n".join(lines[func["start"]:end])
        func["end"] = end + 1
    return funcs


def is_ui_file(filepath: Path) -> bool:
    return "tests/ui" in str(filepath)


def eval_pattern(pattern: str, text: str) -> bool:
    return bool(re.search(pattern, text, re.MULTILINE | re.DOTALL))


def resolve_weights(config: dict) -> dict[str, int]:
    weights = dict(CHECK_MAX)
    for check_id, w in config.get("weights", {}).items():
        if check_id in weights:
            weights[check_id] = w
    return weights


def resolve_effective_max(weights: dict[str, int]) -> int:
    return sum(weights.values())


def grade_file(
    filepath: Path,
    disabled_checks: set[str] | None = None,
    weights: dict[str, int] | None = None,
    config_checks: dict[str, Any] | None = None,
) -> dict[str, Any]:
    text = filepath.read_text(encoding="utf-8")
    funcs = get_function_bodies(filepath)
    is_ui = is_ui_file(filepath)
    disabled = disabled_checks or set()
    effective_weights = weights or dict(CHECK_MAX)
    effective_max = resolve_effective_max(effective_weights)
    try:
        rel_path = str(filepath.relative_to(REPO_ROOT))
    except ValueError:
        rel_path = str(filepath)
    results: dict[str, Any] = {
        "file": rel_path,
        "is_ui": is_ui,
        "func_count": len(funcs),
        "checks": {},
        "malus": 0,
        "issues": [],
    }

    if not funcs:
        results["grade"] = "N/A"
        results["score"] = 0
        return results

    def skip_check(check_id: str) -> bool:
        if check_id in disabled:
            return True
        if config_checks:
            ccfg = config_checks.get(check_id, {})
            skip_patterns = ccfg.get("skip_patterns", [])
            if skip_patterns:
                import fnmatch
                for pat in skip_patterns:
                    if fnmatch.fnmatch(rel_path, pat):
                        return True
        return False

    # 1. imports
    if not skip_check("imports"):
        has_pytest = eval_pattern(r"^import pytest", text)
        has_allure = eval_pattern(r"^import allure", text)
        results["checks"]["imports"] = {
            "earned": (has_pytest + has_allure) * effective_weights["imports"] / 2,
            "max": effective_weights["imports"], "passed": has_pytest and has_allure,
        }
        if not has_pytest:
            results["issues"].append("Missing `import pytest`")
        if not has_allure:
            results["issues"].append("Missing `import allure`")

    # 2. allure_feature
    if not skip_check("allure_feature"):
        has_feature = eval_pattern(r"@allure\.feature", text)
        results["checks"]["allure_feature"] = {
            "earned": effective_weights["allure_feature"] if has_feature else 0,
            "max": effective_weights["allure_feature"], "passed": has_feature,
        }
        if not has_feature:
            results["issues"].append("No @allure.feature() decorators")

    # 3. allure_story
    if not skip_check("allure_story"):
        has_story = eval_pattern(r"@allure\.story", text)
        results["checks"]["allure_story"] = {
            "earned": effective_weights["allure_story"] if has_story else 0,
            "max": effective_weights["allure_story"], "passed": has_story,
        }
        if not has_story:
            results["issues"].append("No @allure.story() decorators")

    # 4. allure_steps
    if not skip_check("allure_steps"):
        step_count = text.count("allure.step")
        w = effective_weights["allure_steps"]
        earned = w if step_count >= len(funcs) else (w // 2 if step_count > 0 else 0)
        results["checks"]["allure_steps"] = {
            "earned": earned, "max": w, "passed": step_count >= len(funcs),
        }
        if step_count < len(funcs):
            results["issues"].append(f"Only {step_count} allure.step() blocks for {len(funcs)} functions")

    # 5. assertions
    if not skip_check("assertions"):
        total_asserts = sum(f["body"].count("assert ") for f in funcs) if funcs else 0
        avg_asserts = total_asserts / len(funcs) if funcs else 0
        w = effective_weights["assertions"]
        if avg_asserts >= 2:
            assert_pts = w
        elif avg_asserts >= 1:
            assert_pts = w // 2
        else:
            assert_pts = 0
        results["checks"]["assertions"] = {
            "earned": assert_pts, "max": w, "passed": avg_asserts >= 2,
            "avg_per_func": round(avg_asserts, 1),
        }
        if avg_asserts < 2:
            results["issues"].append(f"Avg {avg_asserts:.1f} assert/func (target: >=2)")

    # 6. fixtures
    if not skip_check("fixtures"):
        funcs_with_fixtures = sum(
            1 for f in funcs
            if re.search(r"(?:api_client|page|auth_token|db_client|\w+_fixture)", f["body"])
        )
        fixture_ratio = funcs_with_fixtures / len(funcs) if funcs else 0
        w = effective_weights["fixtures"]
        fixture_pts = w if fixture_ratio >= 0.8 else (w // 2 if fixture_ratio >= 0.5 else 0)
        results["checks"]["fixtures"] = {
            "earned": fixture_pts, "max": w, "passed": fixture_ratio >= 0.8,
        }
        if fixture_ratio < 0.8:
            results["issues"].append(f"Only {funcs_with_fixtures}/{len(funcs)} funcs use fixtures")

    # 7. time_sleep
    if not skip_check("time_sleep"):
        sleep_count = text.count("time.sleep(")
        has_sleep = sleep_count > 0
        w = effective_weights["time_sleep"]
        results["checks"]["time_sleep"] = {
            "earned": 0 if has_sleep else w, "max": w, "passed": not has_sleep,
        }
        if has_sleep:
            results["issues"].append(f"time.sleep() used {sleep_count}x")
            results["malus"] += sleep_count * 2

    # 8. hardcoded_creds
    if not skip_check("hardcoded_creds"):
        email_pattern = re.compile(
            r'["\'][a-zA-Z0-9._%+-]+@(?!slider-ai\.ru|example\.com|test\.com|account\.ru)'
            r'[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}["\']'
        )
        hardcoded_emails = email_pattern.findall(text)
        known_test = {"@example.com", "@example.com", "@example.invalid", "@test.com", "@account.ru"}
        hardcoded_emails = [
            e for e in hardcoded_emails
            if not any(k in e for k in known_test)
        ]
        w = effective_weights["hardcoded_creds"]
        results["checks"]["hardcoded_creds"] = {
            "earned": w if not hardcoded_emails else 0,
            "max": w, "passed": not hardcoded_emails,
        }
        if hardcoded_emails:
            results["issues"].append(f"Hardcoded emails: {hardcoded_emails}")

    # 9. naming
    if not skip_check("naming"):
        name_ok = bool(re.search(r"^test_\w+\.py$", filepath.name))
        w = effective_weights["naming"]
        results["checks"]["naming"] = {
            "earned": w if name_ok else 0,
            "max": w, "passed": name_ok,
        }
        if not name_ok:
            results["issues"].append(f"Filename '{filepath.name}' doesn't match test_<feature>.py")

    # 10. skip_with_reason
    if not skip_check("skip_with_reason"):
        skip_no_reason = re.findall(r"@pytest\.mark\.skip(?!\s*\(reason=)", text)
        w = effective_weights["skip_with_reason"]
        results["checks"]["skip_with_reason"] = {
            "earned": w if not skip_no_reason else 0,
            "max": w, "passed": not skip_no_reason,
        }
        if skip_no_reason:
            results["issues"].append(f"{len(skip_no_reason)} skip markers without reason=")

    # 11. length
    if not skip_check("length"):
        long_funcs = [f for f in funcs if (f["end"] - f["start"]) > 200]
        short_funcs = [f for f in funcs if (f["end"] - f["start"]) < 5]
        length_ok = not long_funcs and not short_funcs
        w = effective_weights["length"]
        results["checks"]["length"] = {
            "earned": w if length_ok else 0,
            "max": w, "passed": length_ok,
        }
        if long_funcs:
            results["issues"].append(f"{len(long_funcs)} functions >200 lines")
        if short_funcs:
            results["issues"].append(f"{len(short_funcs)} functions <5 lines")

    # 12. docstring
    if not skip_check("docstring"):
        has_docstring = eval_pattern(r'^""".+?"""', text)
        w = effective_weights["docstring"]
        results["checks"]["docstring"] = {
            "earned": w if has_docstring else 0,
            "max": w, "passed": has_docstring,
        }
        if not has_docstring:
            results["issues"].append("No module docstring")

    # 13. parametrize_data
    if not skip_check("parametrize_data"):
        param_count = text.count("@pytest.mark.parametrize")
        w = effective_weights["parametrize_data"]
        results["checks"]["parametrize_data"] = {
            "earned": w if param_count > 0 else max(1, w * 3 // 5),
            "max": w, "passed": param_count > 0,
        }

    # 14. selector_quality — weighted proportional scoring
    if not skip_check("selector_quality"):
        w = effective_weights["selector_quality"]
        if is_ui:
            bad_selectors = 0
            counts: dict[str, int] = {}
            for sel_pat in ["nth-child", "nth-of-type", "xpath="]:
                cnt = text.count(sel_pat)
                if cnt:
                    counts[sel_pat] = cnt
                    bad_selectors += cnt
            # proportional: each bad selector deducts w/5 points (up to w)
            deduction = min(bad_selectors * max(1, w // 5), w)
            earned = w - deduction
            results["checks"]["selector_quality"] = {
                "earned": earned, "max": w, "passed": bad_selectors == 0,
            }
            if bad_selectors > 0:
                details = ", ".join(f"{k}={v}" for k, v in counts.items())
                results["issues"].append(f"{bad_selectors} fragile selectors ({details})")
                results["malus"] += bad_selectors * 3
        else:
            results["checks"]["selector_quality"] = {
                "earned": w, "max": w, "passed": True,
            }

    # Compute score
    total_earned = sum(c["earned"] for c in results["checks"].values())
    total_earned = max(0, total_earned - results["malus"])
    results["score"] = total_earned
    results["grade"] = grade_scale(total_earned)
    results["max_score"] = effective_max

    return results


def format_text(results: list[dict[str, Any]], verbose: bool = False) -> str:
    lines = []
    lines.append(f"{'='*60}")
    lines.append(f"  pytest Test Grader")
    lines.append(f"  Files: {len(results)}")
    lines.append(f"{'='*60}")
    lines.append("")

    passing = 0
    failing = 0
    total_score = 0
    total_max = 0

    for r in results:
        grade = r["grade"]
        score = r["score"]
        max_score = r.get("max_score", TOTAL_MAX)
        is_ui_marker = " [UI]" if r["is_ui"] else ""
        marker = "+" if grade in ("A", "B") else "x"
        pct = (score / max_score * 100) if max_score else 0
        line = f"  {marker} {r['file']:<50} {grade} ({score}/{max_score} = {pct:.0f}%){is_ui_marker}"
        lines.append(line)

        if grade in ("A", "B"):
            passing += 1
        else:
            failing += 1
        total_score += score
        total_max += max_score

        if verbose and r.get("issues"):
            for issue in r["issues"][:5]:
                lines.append(f"         - {issue}")

    avg_pct = (total_score / total_max * 100) if total_max else 0
    avg_grade = grade_scale(avg_pct)
    lines.append("")
    lines.append(f"{'='*60}")
    lines.append(f"  Summary: {len(results)} files graded")
    lines.append(f"  Average: {avg_grade} ({avg_pct:.0f}%)")
    lines.append(f"  Passed: {passing} | Failed: {failing}")
    lines.append(f"{'='*60}")
    return "\n".join(lines)


def format_json(results: list[dict[str, Any]]) -> str:
    total_score = sum(r["score"] for r in results)
    total_max = sum(r.get("max_score", TOTAL_MAX) for r in results)
    avg_pct = (total_score / total_max * 100) if total_max else 0
    summary = {
        "files": len(results),
        "average_pct": round(avg_pct, 1),
        "average_grade": grade_scale(avg_pct),
        "passed": sum(1 for r in results if r["grade"] in ("A", "B")),
        "failed": sum(1 for r in results if r["grade"] not in ("A", "B")),
        "results": [
            {
                "file": r["file"],
                "grade": r["grade"],
                "score": r["score"],
                "max_score": r.get("max_score", TOTAL_MAX),
                "func_count": r["func_count"],
                "is_ui": r["is_ui"],
                "issues": r.get("issues", []),
            }
            for r in results
        ],
    }
    return json.dumps(summary, indent=2, ensure_ascii=False)


def format_junit(results: list[dict[str, Any]]) -> str:
    lines = []
    lines.append('<?xml version="1.0" encoding="UTF-8"?>')
    lines.append(f'<testsuite name="test-grader" tests="{len(results)}">')
    for r in results:
        grade = r["grade"]
        passed = grade in ("A", "B")
        lines.append(f'  <testcase classname="{r["file"]}" name="grade_{grade}">')
        if not passed:
            issues = "; ".join(r.get("issues", [])[:3])
            lines.append(f'    <failure message="Score {r["score"]}/{r["max_score"]}">{issues}</failure>')
        lines.append('  </testcase>')
    lines.append('</testsuite>')
    return "\n".join(lines)


def format_sarif(results: list[dict[str, Any]]) -> str:
    rules = []
    for i, check_id in enumerate(CHECKS):
        rules.append({
            "id": check_id,
            "name": check_id,
            "shortDescription": {"text": CHECK_DESC.get(check_id, check_id)},
            "fullDescription": {
                "text": f"Check: {CHECK_DESC.get(check_id, check_id)}."
            },
            "defaultConfiguration": {"level": "error"},
            "properties": {"maxPoints": CHECK_MAX.get(check_id, 5)},
        })

    sarif_results = []
    for r in results:
        if r["grade"] == "N/A":
            continue
        for check_id in CHECKS:
            if check_id not in r["checks"]:
                continue
            c = r["checks"][check_id]
            rule_index = CHECKS.index(check_id)
            level = "error" if not c["passed"] else "note"

            msg = f"{CHECK_DESC.get(check_id, check_id)}: {'passed' if c['passed'] else 'failed'}"
            if not c["passed"]:
                prefix = CHECK_ISSUE_MAP.get(check_id, "")
                check_issues = [iss for iss in r.get("issues", []) if iss.startswith(prefix)] if prefix else []
                if check_issues:
                    msg = "; ".join(check_issues[:3])

            sarif_results.append({
                "ruleId": check_id,
                "ruleIndex": rule_index,
                "level": level,
                "message": {"text": msg},
                "locations": [{
                    "physicalLocation": {
                        "artifactLocation": {"uri": r["file"]},
                        "region": {"startLine": 1},
                    }
                }],
            })

    doc = {
        "$schema": "https://raw.githubusercontent.com/oasis-tcs/sarif-spec/master/Schemata/sarif-schema-2.1.0.json",
        "version": "2.1.0",
        "runs": [{
            "tool": {
                "driver": {
                    "name": "slider-test-grader",
                    "informationUri": "https://gitlab.example.internal/pugachevigor/slider-autotests",
                    "rules": rules,
                }
            },
            "results": sarif_results,
        }],
    }
    return json.dumps(doc, indent=2, ensure_ascii=False)


def apply_fixes(filepath: Path, results: dict) -> tuple[list[str], list[str]]:
    changes: list[str] = []
    warnings: list[str] = []
    text = filepath.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)

    failed_checks = {check_id for check_id, c in results["checks"].items() if not c["passed"]}

    if not failed_checks:
        return changes, warnings

    ops: list[tuple[int, str, str]] = []

    def docstring_end() -> int:
        m = re.match(r'\s*"""', text)
        if m:
            end = text.find('"""', 3) + 3
            return text[:end].count("\n") + 1
        return 0

    def first_test_def() -> int | None:
        funcs = get_function_bodies(filepath)
        if funcs:
            return funcs[0]["start"]
        return None

    if "docstring" in failed_checks:
        module_name = filepath.stem.replace("test_", "").replace("_", " ").strip()
        if not module_name:
            module_name = filepath.stem
        docstring = f'"""{module_name} tests.\n"""\n'
        ops.append((0, "insert", docstring))
        changes.append("Added module docstring")

    if "imports" in failed_checks:
        has_pytest = bool(re.search(r"^import pytest", text, re.MULTILINE))
        has_allure = bool(re.search(r"^import allure", text, re.MULTILINE))
        new_imports = []
        if not has_pytest:
            new_imports.append("import pytest\n")
        if not has_allure:
            new_imports.append("import allure\n")
        if new_imports:
            insert_pos = docstring_end()
            ops.append((insert_pos, "insert", "".join(new_imports)))
            changes.append(f"Added {len(new_imports)} import(s)")

    if "allure_feature" in failed_checks or "allure_story" in failed_checks:
        first_line = first_test_def()
        if first_line is not None:
            decorators = []
            if "allure_feature" in failed_checks:
                feature_name = filepath.stem.replace("test_", "").replace("_", " ").strip().title()
                decorators.append(f'@allure.feature("{feature_name}")\n')
                changes.append("Added @allure.feature()")
            if "allure_story" in failed_checks:
                decorators.append(f'@allure.story("Test scenarios")\n')
                changes.append("Added @allure.story()")
            if decorators:
                ops.append((first_line, "insert", "".join(decorators)))

    if "skip_with_reason" in failed_checks:
        new_lines = []
        fixed_count = 0
        for line in lines:
            m = re.match(r"(\s*)@pytest\.mark\.skip\s*$", line)
            if m:
                indent = m.group(1)
                new_lines.append(f'{indent}@pytest.mark.skip(reason="TODO: add skip reason")\n')
                fixed_count += 1
            else:
                new_lines.append(line)
        if fixed_count:
            changes.append(f"Added reason= to {fixed_count} skip marker(s)")
        lines = new_lines

    # Group insert ops by position, preserving insertion order within each position
    inserts_by_pos: dict[int, list[str]] = {}
    for pos, op_type, content in ops:
        if op_type == "insert":
            inserts_by_pos.setdefault(pos, []).append(content)

    # Process from highest position to lowest (bottom-to-top)
    for pos in sorted(inserts_by_pos.keys(), reverse=True):
        combined = "".join(inserts_by_pos[pos])
        lines.insert(pos, combined)

    if changes:
        filepath.write_text("".join(lines), encoding="utf-8")

    if "time_sleep" in failed_checks:
        warnings.append(f"{filepath.name}: time.sleep() requires manual review")
    if "hardcoded_creds" in failed_checks:
        warnings.append(f"{filepath.name}: hardcoded emails require manual review")

    return changes, warnings


def format_mr_comment(results: list[dict[str, Any]]) -> str:
    """Форматирует результаты grader как MR comment."""
    passing = sum(1 for r in results if r["grade"] in ("A", "B"))
    failing = sum(1 for r in results if r["grade"] not in ("A", "B"))
    total_score = sum(r["score"] for r in results)
    total_max = sum(r.get("max_score", TOTAL_MAX) for r in results)
    avg_pct = (total_score / total_max * 100) if total_max else 0
    avg_grade = grade_scale(avg_pct)

    lines = []
    lines.append("## \U0001F9FE Test Grader Quality Report")
    lines.append("")
    lines.append(f"**Average:** {avg_grade} ({avg_pct:.0f}%) | **Passing:** {passing} | **Failed:** {failing}")
    lines.append("")
    lines.append("| File | Grade | Score | Issues |")
    lines.append("|------|-------|-------|--------|")

    # Group by grade for readability
    for r in sorted(results, key=lambda x: x["score"]):
        grade = r["grade"]
        score = r["score"]
        max_s = r.get("max_score", TOTAL_MAX)
        issues = r.get("issues", [])
        issue_summary = "; ".join(issues[:2]) if issues else "\u2713"
        icon_map = {"A": "\U0001F7E2", "B": "\U0001F7E1", "C": "\U0001F7E3", "D": "\U0001F7E4", "F": "\U0001F534"}
        icon = icon_map.get(grade, "\u26AB")
        lines.append(f"| {icon} {r['file']} | **{grade}** | {score}/{max_s} | {issue_summary} |")

    lines.append("")
    lines.append("---")
    lines.append("*Report generated by `test_grader.py`*")
    return "\n".join(lines)


def post_to_gitlab(project_id: int, mr_iid: int, report: str):
    """Постит отчёт grader как комментарий в GitLab MR."""
    token = None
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
            print(f"Grader отчёт опубликован: MR !{mr_iid}")
        else:
            print(f"Ошибка публикации: {resp.status_code} {resp.text[:200]}", file=sys.stderr)
    except Exception as e:
        print(f"Ошибка запроса: {e}", file=sys.stderr)


def get_mr_from_env() -> tuple[int, int] | None:
    """Извлекает project_id и MR IID из переменных CI/CD."""
    pid = os.environ.get("CI_PROJECT_ID")
    mriid = os.environ.get("CI_MERGE_REQUEST_IID")
    if pid and mriid:
        return int(pid), int(mriid)
    return None


def parse_cli_arg(name: str) -> str | None:
    if name in sys.argv:
        idx = sys.argv.index(name)
        if idx + 1 < len(sys.argv) and not sys.argv[idx + 1].startswith("--"):
            return sys.argv[idx + 1]
    return None


def main():
    parser = argparse.ArgumentParser(description="Grade pytest test quality")
    parser.add_argument("--dir", default=str(TEST_DIR), help="Test directory to scan")
    parser.add_argument("--verbose", "-v", action="store_true", help="Show per-check breakdown")
    parser.add_argument("--format", choices=["text", "json", "junit", "sarif"], default="text")
    parser.add_argument("--min-grade", default="B", choices=["A", "B", "C", "D", "F"],
                        help="Minimum passing grade (default: B)")
    parser.add_argument("--output", default=None, help="Save report to file")
    parser.add_argument("--fix", action="store_true", help="Auto-apply fixes")
    parser.add_argument("--post-to-gitlab", action="store_true",
                        help="Post summary as GitLab MR comment")
    parser.add_argument("--project-id", type=int, default=None,
                        help="GitLab project ID (auto from CI env if omitted)")
    parser.add_argument("--mr-iid", type=int, default=None,
                        help="GitLab MR IID (auto from CI env if omitted)")
    args = parser.parse_args()

    test_dir = Path(args.dir)
    if not test_dir.exists():
        print(f"Test directory not found: {test_dir}", file=sys.stderr)
        sys.exit(1)

    # Load config (ESLint-like walk-up)
    config = find_config(test_dir)

    # Resolve min_grade: CLI > config > default
    cli_min_grade = parse_cli_arg("--min-grade")
    min_grade = config.get("minGrade", "B")
    if cli_min_grade:
        min_grade = cli_min_grade

    # Resolve disabled checks from config
    disabled_checks: set[str] = set()
    config_checks = config.get("checks", {})
    for check_id, cfg in config_checks.items():
        if isinstance(cfg, dict) and not cfg.get("enabled", True):
            disabled_checks.add(check_id)

    # Resolve weights from config
    weights = resolve_weights(config)

    # Resolve fix flag: CLI > config > default
    do_fix = args.fix
    if not do_fix and not parse_cli_arg("--fix"):
        do_fix = config.get("fix", False)

    # Resolve ignore patterns from config
    ignore_patterns = config.get("ignore", [])

    files = sorted(test_dir.rglob("test_*.py"))
    if not files:
        print(f"No test files found in {test_dir}", file=sys.stderr)
        sys.exit(1)

    # Filter ignored files
    if ignore_patterns:
        import fnmatch
        filtered = []
        for f in files:
            rel = str(f.relative_to(REPO_ROOT))
            if any(fnmatch.fnmatch(rel, pat) for pat in ignore_patterns):
                continue
            filtered.append(f)
        files = filtered

    results = []
    for f in files:
        r = grade_file(f, disabled_checks=disabled_checks, weights=weights,
                       config_checks=config_checks)
        results.append(r)

        if do_fix:
            fix_changes, fix_warnings = apply_fixes(f, r)
            if fix_changes:
                for c in fix_changes:
                    print(f"  FIX  {r['file']}: {c}", file=sys.stderr)
            if fix_warnings:
                for w in fix_warnings:
                    print(f"  WARN {r['file']}: {w}", file=sys.stderr)

    if args.format == "sarif":
        output = format_sarif(results)
    elif args.format == "json":
        output = format_json(results)
    elif args.format == "junit":
        output = format_junit(results)
    else:
        output = format_text(results, verbose=args.verbose)

    is_programmatic = args.format in ("sarif", "json", "junit")

    if is_programmatic:
        sys.stdout.write(output)
    else:
        print(output)

    if args.output:
        Path(args.output).write_text(output, encoding="utf-8")
        if not is_programmatic:
            print(f"\nReport saved: {args.output}")

    # Post to GitLab MR if requested
    if args.post_to_gitlab:
        mr_info = get_mr_from_env()
        pid = args.project_id or (mr_info[0] if mr_info else None)
        mriid = args.mr_iid or (mr_info[1] if mr_info else None)
        if pid and mriid:
            mr_comment = format_mr_comment(results)
            post_to_gitlab(pid, mriid, mr_comment)
        else:
            print("Не указан project-id и mr-iid. Публикация пропущена.", file=sys.stderr)

    # Exit code based on min-grade
    grade_order = {"A": 0, "B": 1, "C": 2, "D": 3, "F": 4}
    min_ok = grade_order.get(min_grade, 1)
    failing_files = [r for r in results if grade_order.get(r["grade"], 4) > min_ok]
    if failing_files:
        if not is_programmatic:
            print(f"\n\u2716 {len(failing_files)} files below {min_grade} grade")
        sys.exit(1)
    else:
        if not is_programmatic:
            print(f"\n\u2714 All files at or above {min_grade} grade")
        sys.exit(0)


if __name__ == "__main__":
    main()
