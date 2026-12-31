"""Собрать точный план существующего UI-набора, отделив пути браузеров от сценариев."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from utils.concurrent_runs import identifier

ROOT = Path(__file__).resolve().parents[1]


def build_plan(
    suite: str,
    chrome: str,
    yandex: str,
    edge: str,
    *,
    chrome_account="VALID",
    yandex_account="SECOND",
    edge_account="THIRD",
    firefox=None,
    timeout=1800,
):
    registry = json.loads((ROOT / "config/browser_suites.json").read_text())
    if registry["version"] != 1 or suite not in registry["suites"]:
        raise ValueError("Неизвестный браузерный набор")
    plan = {"nodes": registry["suites"][suite]["nodes"], "timeout_seconds": timeout,
            "profiles": {"chrome": {"executable": chrome, "account_prefix": identifier(chrome_account)},
                         "yandex": {"executable": yandex, "account_prefix": identifier(yandex_account)},
                          "edge": {"executable": edge, "account_prefix": identifier(edge_account)}}}
    if firefox:
        plan["profiles"]["firefox"] = {"executable": firefox, "account_prefix": "TEST"}
    return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", required=True)
    parser.add_argument("--chrome", required=True)
    parser.add_argument("--yandex", required=True)
    parser.add_argument("--edge", required=True)
    parser.add_argument("--firefox", help="Путь к Firefox из поставки Playwright")
    parser.add_argument("--chrome-account", default="VALID")
    parser.add_argument("--yandex-account", default="SECOND")
    parser.add_argument("--edge-account", default="THIRD")
    parser.add_argument("--timeout", type=int, default=1800)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    plan = build_plan(
        args.suite,
        args.chrome,
        args.yandex,
        args.edge,
        firefox=args.firefox,
        chrome_account=args.chrome_account,
        yandex_account=args.yandex_account,
        edge_account=args.edge_account,
        timeout=args.timeout,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(plan, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    args.output.chmod(0o600)
    print(json.dumps({"nodes": len(plan["nodes"]), "browser_executions": len(plan["profiles"]) * len(plan["nodes"]), "plan": str(args.output)}))


if __name__ == "__main__":
    main()
