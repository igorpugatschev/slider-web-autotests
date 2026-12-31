"""Самодостаточный отчёт по ответам, без системных промптов и сетевых данных."""
from html import escape
from statistics import median

from utils.ai_quality.structure_capture import CASES, LEVELS, prompt
from utils.ai_quality.structure_eval import MODEL


def summary(rows, level):
    group = [r for r in rows if r["level"] == level]
    passed = sum(r["ok"] for r in group)
    stable = sum(all(r["ok"] for r in group if r["case"] == case) for case in CASES)
    total = sum(r["rub"] for r in group)
    return (f"<tr><th>{level}</th><td>{passed}/{len(group)}</td><td>{stable}/{len(CASES)}</td>"
            f"<td>{median(r['ui_ms'] for r in group)/1000:.2f}</td>"
            f"<td>{sum(r['output'] for r in group)}</td><td>{sum(r['reasoning'] for r in group)}</td>"
            f"<td>{total:.3f}</td></tr>")


def example(row):
    failures = ", ".join(name for name, ok in row["metrics"].items() if not ok)
    lost = ", ".join(row.get("lost", []))
    delta = f"<b>Пройдено ранее: {escape(lost)}</b>" if lost else ""
    status = "pass" if row["ok"] else "fail"
    return (f'<article class="{status}"><strong>{escape(row["level"])} · №{row["repeat"]}</strong>'
            f'<p>{escape(failures) or "5/5"}</p>{delta}<pre>{escape(row["text"])}</pre>'
            f'<small>Интерфейс {row["ui_ms"]/1000:.2f} с · {row["requests"]} запр. · '
            f'вход / выход {row["input"]} / {row["output"]} · {row["rub"]:.3f} ₽</small></article>')


def render(rows):
    totals = "".join(summary(rows, level) for level in LEVELS)
    comparison = "Первая серия: исторической базы для поиска регрессий нет."
    if "lost" in rows[0]:
        comparison = f"Опытов с ухудшением относительно базы: {sum(bool(r['lost']) for r in rows)}. Требуется перепроверка."
    sections = []
    for case in CASES:
        group = sorted((r for r in rows if r["case"] == case),
                       key=lambda r: (r["repeat"], LEVELS.index(r["level"])))
        sections.append(f"<details open><summary>{escape(CASES[case][0])}</summary>"
                        f"<p>{escape(prompt(case))}</p><section>{''.join(map(example, group))}</section></details>")
    return f"""<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Slider AI · Качество структуры</title><style>
body{{font:16px/1.5 system-ui;color:#152d41;background:#f4f7fa;max-width:1160px;margin:auto;padding:3%}}
table,article,details{{background:white;border-radius:10px}}table{{width:100%;text-align:left}}
td,th,article,details{{padding:12px}}details{{margin-top:20px}}summary{{cursor:pointer;font-weight:700}}
section{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}}
article{{border:1px solid #ddd;border-top:4px solid #13826d}}.fail{{border-top-color:#bc4524;background:#fff4ed}}
pre{{white-space:pre-wrap;overflow-wrap:anywhere}}small{{color:#476176}}div{{overflow:auto}}
@media(max-width:760px){{section{{grid-template-columns:1fr}}}}</style>
<h1>Качество структуры презентаций</h1>
    <p>olddev · {MODEL} · {len(rows)} генераций · Eval AI Library 0.8.6</p><p>{comparison}</p>
<div><table><tr><th>Уровень</th><th>Прошли</th><th>Темы без отказов</th><th>Медиана UI, с</th>
<th>Выход</th><th>Из них reasoning</th><th>Сумма, ₽</th></tr>{totals}</table></div>
    <p>Проверки: непустой текст, три абзаца, русский язык, заданные слова по порядку, до шести слов
    на заголовок. Оранжевым отмечены сигналы для проверки. На коротких заголовках возможны
    ложные отказы детектора языка. Смысл и фактическая точность требуют экспертной оценки.</p>
<p>Время до выбора шаблона. Расчёт по 61/123 ₽ за миллион входных/выходных токенов без скидки
    за кэш. Учтены ответы до контрольной точки интерфейса, для текста взят только ответ структуры.</p>
{''.join(sections)}</html>"""
