#!/usr/bin/env python3
"""Проверка HTTP security headers на указанных URL."""

import sys
from pathlib import Path

try:
    import httpx
except ImportError:
    print("httpx не установлен. Выполните: .venv/bin/python -m pip install httpx")
    sys.exit(1)

REQUIRED_HEADERS = {
    "content-security-policy": "CSP",
    "strict-transport-security": "HSTS",
    "x-frame-options": "XFO",
    "x-content-type-options": "XCTO",
    "referrer-policy": "Referrer-Policy",
    "permissions-policy": "Permissions-Policy",
}

DEFAULT_URLS = [
    "https://slider-ai.ru",
    "https://stage.slider-ai.ru",
    "https://dev.example.internal",
]


def check_url(url: str) -> dict[str, bool | str]:
    result = {"url": url, "grade": "A", "headers": {}}
    try:
        resp = httpx.get(url, timeout=10, follow_redirects=True)
        for hdr, label in REQUIRED_HEADERS.items():
            value = resp.headers.get(hdr, resp.headers.get(label.lower(), ""))
            present = bool(value)
            result["headers"][label] = value if present else "MISSING"
            if not present:
                result["grade"] = "B"
        if result["grade"] == "A":
            result["grade"] = "A"
        elif all(
            result["headers"].get(label, "MISSING") != "MISSING"
            for label in REQUIRED_HEADERS.values()
        ):
            result["grade"] = "B"
    except Exception as e:
        result["grade"] = "F"
        result["error"] = str(e)
    return result


def main():
    urls = sys.argv[1:] if len(sys.argv) > 1 else DEFAULT_URLS

    print("# Проверка заголовков безопасности")
    print()
    print(f"| URL | Оценка | {' | '.join(REQUIRED_HEADERS.values())} |")
    print(f"|----|----|{'|'.join(['---'] * len(REQUIRED_HEADERS))}|")

    for url in urls:
        result = check_url(url)
        hdr_icons = []
        for label in REQUIRED_HEADERS.values():
            val = result["headers"].get(label, "")
            if val and val != "MISSING":
                hdr_icons.append(f"✅ {val[:30]}")
            else:
                hdr_icons.append("❌ НЕТ")
        grade_icon = {"A": "🟢", "B": "🟡", "F": "🔴"}.get(result.get("grade", "F"), "⚪")
        error_suffix = f" — {result.get('error', '')}" if result.get("error") else ""
        print(f"| {url}{error_suffix} | {grade_icon} {result['grade']} | {' | '.join(hdr_icons)} |")

    passed = sum(1 for r in [check_url(u) for u in urls] if r["grade"] == "A")
    print(f"\n**Результат:** {passed}/{len(urls)} URL с оценкой A")


if __name__ == "__main__":
    main()
