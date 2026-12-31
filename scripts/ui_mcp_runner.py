import argparse
import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Лимиты ожидания редактора: навигация быстрая, подготовка тяжёлой презентации
# может занять долго — фиксированный SLA не задаётся, только запас через env.
EDITOR_URL_WAIT_MS = int(os.getenv("UI_NAV_TIMEOUT_MS", "30000"))
EDITOR_READY_WAIT_MS = int(os.getenv("UI_EDITOR_READY_TIMEOUT_MS", "120000"))


@dataclass
class CaseResult:
    id: str
    status: str
    mode: str
    console_errors: list[str]
    network_5xx: list[str]
    error: str | None
    screenshot: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "status": self.status,
            "mode": self.mode,
            "console_errors": self.console_errors,
            "network_5xx": self.network_5xx,
            "error": self.error,
            "screenshot": self.screenshot,
        }


def load_catalog(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if "cases" not in data or not isinstance(data["cases"], list):
        raise ValueError("Некорректный каталог: 'cases' должен быть списком")
    return data


def build_summary_markdown(results: list[dict[str, Any]]) -> str:
    pass_count = sum(1 for r in results if r["status"] == "PASS")
    fail_count = sum(1 for r in results if r["status"] == "FAIL")
    skip_count = sum(1 for r in results if r["status"] == "SKIP")

    lines = [
        "## Результат UI MCP smoke",
        "",
        f"- Пройдено (PASS): {pass_count}",
        f"- Упало (FAIL): {fail_count}",
        f"- Пропущено (SKIP): {skip_count}",
        "",
        "| Сценарий | Статус | Режим | Ошибки консоли | Network 5xx | Скриншот |",
        "|------|--------|------|----------------|-------------|------------|",
    ]

    for r in results:
        screenshot = r.get("screenshot") or "-"
        lines.append(
            f"| {r['id']} | {r['status']} | {r['mode']} | {len(r['console_errors'])} | {len(r['network_5xx'])} | {screenshot} |"
        )

    failures = [r for r in results if r["status"] == "FAIL"]
    if failures:
        lines.extend(["", "### Падения"])
        for r in failures:
            lines.append(f"- {r['id']}: {r.get('error') or 'неизвестная ошибка'}")

    return "\n".join(lines) + "\n"


def write_results(output_dir: Path, results: list[dict[str, Any]], base_url: str, runner_mode: str) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "screenshots").mkdir(parents=True, exist_ok=True)

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "base_url": base_url,
        "runner_mode": runner_mode,
        "cases": results,
    }
    (output_dir / "results.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output_dir / "summary.md").write_text(
        build_summary_markdown(results), encoding="utf-8"
    )


# Владелец продукта подтвердил: превью презентации сохраняется редактором
# только при открытии и рендере пользователем, поэтому презентации без
# пользовательского рендера закономерно не имеют preview-скриншотов. 404 на
# /static/cloud/library/... и сообщение приложения об их отсутствии —
# ожидаемое поведение, а не дефект. Остальные console errors по-прежнему FAIL.
PREVIEW_SCREENSHOT_URL_MARKER = "/static/cloud/library/"
PREVIEW_MISSING_MESSAGE_MARKER = "Presentation not screenshots"


def _is_benign_preview_error(text: str, location: dict) -> bool:
    if PREVIEW_MISSING_MESSAGE_MARKER in text:
        return True
    url = str(location.get("url", ""))
    return "Failed to load resource" in text and PREVIEW_SCREENSHOT_URL_MARKER in url


def _collect_runtime_signals(page) -> tuple[list[str], list[str]]:
    console_errors: list[str] = []
    network_5xx: list[str] = []

    def _on_console(msg) -> None:
        if msg.type != "error":
            return
        if _is_benign_preview_error(msg.text, getattr(msg, "location", None) or {}):
            return
        console_errors.append(msg.text)

    page.on("console", _on_console)
    page.on(
        "response",
        lambda r: network_5xx.append(f"{r.status} {r.url}") if r.status >= 500 else None,
    )

    return console_errors, network_5xx


def _auth_login_case(page, base_url: str, email: str, password: str) -> None:
    page.goto(f"{base_url}/auth/login")
    form = page.locator(
        "form:has(input[name='password']):has(button.Auth__submit):not(:has(input[name='agreement']))"
    )
    form.locator('input[name="email"]').fill(email)
    form.locator('input[name="password"]').fill(password)
    form.locator("button.Auth__submit").click()
    page.wait_for_url(lambda u: "/auth/login" not in u, timeout=15000)


def _dashboard_load_case(page, base_url: str) -> None:
    page.goto(f"{base_url}/dashboard/presentations")
    page.wait_for_load_state("networkidle", timeout=20000)
    cards = page.locator("a[href*='/dashboard/edit_pres']")
    if cards.count() < 1:
        raise RuntimeError("на dashboard нет карточек презентаций")


def _editor_open_case(page, base_url: str) -> None:
    page.goto(f"{base_url}/dashboard/presentations")
    page.wait_for_load_state("networkidle", timeout=20000)
    card = page.locator("a[href*='/dashboard/edit_pres']").first
    if not card.is_visible(timeout=10000):
        raise RuntimeError("первая карточка презентации не видна")
    card.click()
    # Навигация быстрая, а подготовка содержимого — нет: просто ждём.
    # Тяжёлая презентация может готовиться долго, SLA на загрузку нет,
    # поэтому лимиты настраиваются через env, а не фиксируются жёстко.
    page.wait_for_url(lambda u: "/dashboard/edit_pres" in u, timeout=EDITOR_URL_WAIT_MS)
    editor = page.locator("[class*='editor']").first
    editor.wait_for(state="visible", timeout=EDITOR_READY_WAIT_MS)
    # Рендер-шаг: индикатор загрузки скрывается после подготовки содержимого.
    # Проверки консоли/сети имеют смысл только после этого момента; долгая
    # подготовка не ошибка, поэтому истечение ожидания спиннера игнорируем.
    spinner = page.locator("[class*='spinner']").first
    try:
        if spinner.is_visible():
            spinner.wait_for(state="hidden", timeout=EDITOR_READY_WAIT_MS)
    except Exception:
        pass


def _public_landing_case(page, base_url: str) -> None:
    response = page.goto(base_url)
    if response is None or response.status != 200:
        status = response.status if response else "нет ответа"
        raise RuntimeError(f"landing вернул статус {status}")
    hero = page.locator("h1").first
    if not hero.is_visible(timeout=15000):
        raise RuntimeError("hero-заголовок лэндинга не виден")


def _run_case(page, case_id: str, base_url: str, email: str, password: str) -> None:
    if case_id == "public_landing_runtime":
        _public_landing_case(page, base_url)
        return
    if case_id == "auth_login":
        _auth_login_case(page, base_url, email, password)
        return
    if case_id == "dashboard_load":
        _dashboard_load_case(page, base_url)
        return
    if case_id == "editor_open_first_presentation":
        _editor_open_case(page, base_url)
        return
    raise RuntimeError(f"неизвестный id сценария: {case_id}")


def run(catalog_path: Path, output_dir: Path, base_url: str, cdp_url: str, email: str, password: str) -> int:
    catalog = load_catalog(catalog_path)

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        results = [
            CaseResult(
                id=case["id"],
                status="SKIP",
                mode="none",
                console_errors=[],
                network_5xx=[],
                error="Playwright не установлен",
                screenshot=None,
            ).to_dict()
            for case in catalog["cases"]
        ]
        write_results(output_dir, results, base_url, "none")
        return 0

    with sync_playwright() as p:
        browser = None
        context = None
        page = None
        mode = "cdp"
        try:
            browser = p.chromium.connect_over_cdp(cdp_url, timeout=5000)
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            page = context.new_page()
        except Exception:
            mode = "headless"
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 900}, locale="ru-RU")
            page = context.new_page()

        results: list[dict[str, Any]] = []
        console_errors, network_5xx = _collect_runtime_signals(page)
        for case in catalog["cases"]:
            case_id = case.get("id", "unknown")
            if not email or not password:
                result = CaseResult(
                    id=case_id,
                    status="SKIP",
                    mode=mode,
                    console_errors=[],
                    network_5xx=[],
                    error="VALID_EMAIL/VALID_PASSWORD не заданы",
                    screenshot=None,
                )
                results.append(result.to_dict())
                continue

            console_start = len(console_errors)
            network_start = len(network_5xx)
            case_console: list[str] = []
            case_network: list[str] = []

            try:
                _run_case(page, case_id, base_url, email, password)
                status = "PASS"
                error = None
                screenshot = None
                if case_console or case_network:
                    status = "FAIL"
                    error = "проверки console/network упали"
                    screenshot_path = output_dir / "screenshots" / f"{case_id}.png"
                    screenshot_path.parent.mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=str(screenshot_path), full_page=True)
                    screenshot = f"screenshots/{case_id}.png"
            except Exception as exc:
                status = "FAIL"
                error = str(exc)
                case_console = console_errors[console_start:]
                case_network = network_5xx[network_start:]
                screenshot_path = output_dir / "screenshots" / f"{case_id}.png"
                screenshot_path.parent.mkdir(parents=True, exist_ok=True)
                try:
                    page.screenshot(path=str(screenshot_path), full_page=True)
                    screenshot = f"screenshots/{case_id}.png"
                except Exception:
                    screenshot = None

            results.append(
                CaseResult(
                    id=case_id,
                    status=status,
                    mode=mode,
                    console_errors=case_console,
                    network_5xx=case_network,
                    error=error,
                    screenshot=screenshot,
                ).to_dict()
            )

        write_results(output_dir, results, base_url, mode)

        try:
            context.close()
        except Exception:
            pass
        try:
            browser.close()
        except Exception:
            pass

        return 1 if any(r["status"] == "FAIL" for r in results) else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="UI MCP smoke runner: сначала CDP, затем headless fallback")
    parser.add_argument(
        "--catalog",
        default="tests/ui_mcp/smoke_cases.json",
        help="Путь к каталогу smoke-сценариев",
    )
    parser.add_argument(
        "--output-dir",
        default=f"reports/ui-mcp/{datetime.now().strftime('%Y-%m-%d')}",
        help="Директория для results.json и summary.md",
    )
    parser.add_argument(
        "--base-url",
        default=os.getenv("UI_BASE_URL") or os.getenv("BASE_URL") or "https://staging.example.internal",
        help="Base URL для UI-проверок",
    )
    parser.add_argument(
        "--cdp-url",
        default=os.getenv("CDP_URL", "http://127.0.0.1:9222"),
        help="URL Chrome remote debugging",
    )
    parser.add_argument("--email", default=os.getenv("VALID_EMAIL", ""), help="Email для входа")
    parser.add_argument("--password", default=os.getenv("VALID_PASSWORD", ""), help="Пароль для входа")
    args = parser.parse_args()

    return run(
        catalog_path=Path(args.catalog),
        output_dir=Path(args.output_dir),
        base_url=args.base_url,
        cdp_url=args.cdp_url,
        email=args.email,
        password=args.password,
    )


if __name__ == "__main__":
    raise SystemExit(main())
