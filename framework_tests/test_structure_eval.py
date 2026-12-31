"""Контракты оценки: классификатор не должен подменять ответ структуры."""
import pytest

from types import SimpleNamespace

from utils.ai_quality.structure_capture import compact, generate, prompt, schedule, verify_network
from utils.ai_quality import model_capture, model_report
from utils.ai_quality.model_capture import PRICES, matrix, plan
from utils.ai_quality.model_report import identity, price, report, load_inputs
from utils.ai_quality.model_review import apply_review, blind, prepare_review
from utils.ai_quality.structure_eval import arguments, compare, evaluate, structure, validate
from utils.ai_quality.structure_report import render


def exchange(text, finish="stop"):
    return {
        "status": 200, "model": "deepseek/deepseek-v4-pro", "ms": 100,
        "body": {"reasoning_effort": "low", "max_tokens": 100},
        "response": {
            "choices": [{"finish_reason": finish, "message": {"content": text}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 25,
                      "completion_tokens_details": {"reasoning_tokens": 5}},
        },
    }


@pytest.mark.parametrize("entries", [
    [], [exchange("обрыв", "length")], [exchange("один"), exchange("два")],
    [exchange("не тот уровень") | {"body": {"reasoning_effort": "high"}}],
    [exchange("ошибка") | {"status": 500}],
])
def test_incomplete_or_ambiguous_log_is_not_a_valid_sample(entries):
    with pytest.raises(ValueError):
        structure(entries, "low")


def test_capture_retains_response_without_private_prompt_or_account():
    row = exchange("<p>Ответ</p>")
    row["body"]["messages"] = [{"role": "system", "content": "служебная инструкция"}]
    row["response"]["account"] = "профиль тестировщика"
    saved = compact(row)
    assert "messages" not in saved["body"]
    assert "account" not in saved["response"]
    assert structure([saved], "low") == "<p>Ответ</p>"


def test_changed_wizard_action_does_not_start_paid_generation():
    clicks = []
    button = SimpleNamespace(inner_text=lambda: "Создать презентацию", click=lambda: clicks.append(True))
    field = SimpleNamespace(fill=lambda text: None)
    page = SimpleNamespace(locator={"textarea#editContent": field, "#guide-create-presentation-btn": button}.__getitem__)
    with pytest.raises(RuntimeError, match="Неожиданная команда"):
        generate(page, "bike")
    assert not clicks


def test_mismatched_usage_cannot_be_attributed_to_current_request():
    row = exchange("ответ")
    response = SimpleNamespace(status=200, request=SimpleNamespace(post_data_json=row["body"]),
                               json=lambda: {"usage": {"completion_tokens": 99}})
    with pytest.raises(RuntimeError, match="Расхождение"):
        verify_network([response], [row])


def test_export_cannot_destroy_baseline(monkeypatch):
    monkeypatch.setattr("sys.argv", ["eval", "raw.jsonl", "old.html", "--baseline", "old.json"])
    with pytest.raises(SystemExit) as error:
        arguments()
    assert error.value.code == 2


def test_missing_case_cannot_be_compensated_by_duplicate():
    rows = [dict(case=case, level=level, repeat=i) for case, level, i in schedule(3)]
    validate(rows)
    with pytest.raises(ValueError):
        validate(rows[:-1] + [rows[0]])
    with pytest.raises(ValueError):
        validate(rows[:-1])


@pytest.mark.parametrize("first,last,passed", [
    ("Подготовка к поездке", "Парковка велосипеда", True),
    ("Парковка велосипеда", "Подготовка к поездке", False),
])
async def test_order_and_cost_include_different_parts_of_the_log(first, last, passed):
    from importlib.util import find_spec
    if find_spec("eval_lib") is None:
        pytest.skip("Нужен набор structure-eval")
    text = f"<!-- PRESENTATION_STRUCTURE_META -->\n<p>{first}</p>\n<p>Движение по городу</p>\n<p>{last}</p>"
    result = await evaluate({"case": "bike", "level": "low", "repeat": 1, "ui_ms": 240,
                             "entries": [exchange("классификатор", "function_call"), exchange(text)]})
    assert result["ok"] is passed
    assert result["metrics"]["слова по порядку"] is passed
    assert result["output"] == 50 and result["reasoning"] == 10
    assert result["rub"] == pytest.approx(0.01835)
    assert "классификатор" not in result["text"]


def test_export_displays_generated_markup_as_text():
    rows = [dict(case=case, level=level, repeat=i, text="<script>alert(1)</script>",
                 ok=False, metrics={"формат": False}, ui_ms=123, requests=2,
                 input=10, output=8, reasoning=4, rub=0.01) for case, level, i in schedule(1)]
    html = render(rows)
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "0/5" in html


def test_baseline_matches_by_case_not_file_order():
    prior = [dict(case=c, level=l, repeat=i, prompt=c, model="m", metrics={"язык": True})
             for c, l, i in schedule(1)]
    rows = [dict(r) for r in reversed(prior)]
    rows[0]["metrics"] = {"язык": False}
    prior[0]["metrics"] = {"язык": False}
    compare(rows, prior)
    assert rows[0]["lost"] == ["язык"]
    rows[0]["prompt"] = "другое задание"
    with pytest.raises(ValueError, match="несопоставимы"):
        compare(rows, prior)


def test_route_cost_uses_reported_model_and_unknown_is_not_free():
    entry = exchange("ответ")
    assert price(entry) is None
    entry["response"]["model"] = "deepseek/deepseek-v4-flash-0813"
    assert price(entry) == pytest.approx(0.00135)
    assert identity({"entries": [entry]}) == "deepseek/deepseek-v4-flash-0813"
    entry["response"]["model"] = "deepseek/deepseek-v4-flash-other"
    assert price(entry) is None


def test_screen_only_probes_extra_options_once():
    options = [*PRICES, "другая"]
    assert len(plan(options, "screen", 3)) == 3
    assert len(plan(options, "matrix", 3)) == 60
    with pytest.raises(RuntimeError):
        plan(["другая"], "matrix", 1)


def test_timeout_keeps_http_evidence_without_repeating_paid_action(monkeypatch):
    calls = []
    def timeout(page, case):
        calls.append(case)
        raise model_capture.BrowserTimeout("нет структуры")

    monkeypatch.setattr(model_capture, "open_form", lambda *args: None)
    monkeypatch.setattr(model_capture, "generate", timeout)
    monkeypatch.setattr(model_capture, "read_llm_entries", lambda page: [{"status": 200, "response": {"status": 401}}])
    row = model_capture.capture_model_run(None, "bike", "GigaChat-2", 1)
    assert row["statuses"] == [(200, 401)] and calls == ["bike"]
    assert "error" in row and "entries" not in row


async def test_failed_route_survives_report_without_fabricated_cost(tmp_path, monkeypatch):
    import json
    row = {"error": "Тайм-аут"}
    await model_report.enrich(row)
    assert row["actual"] == "нет ответа" and "rub" not in row
    path = tmp_path / "blind.json"
    monkeypatch.setattr(model_report, "load_inputs", lambda paths: [
        dict(id="a", prompt="Вопрос", text="Ответ", requested="секретная метка")
    ])
    monkeypatch.setattr("sys.argv", ["report", "series.jsonl", "--marks", str(path)])
    model_report.main()
    assert json.loads(path.read_text())["a"]["failed"] is None
    assert "секретная метка" not in path.read_text()
    with pytest.raises(FileExistsError):
        model_report.main()


def test_report_groups_aliases_by_response_and_escapes_reviewer_text():
    row = dict(case="bike", repeat=1, requested="другая", actual="ответ", score=3,
               note="<script>текст</script>", failed=["detail"], ui_ms=1234, rub=None,
               metrics={"язык": True}, text="Заголовок")
    html = report([row, dict(row, requested="ещё одна", score=4, failed=[])], [])
    assert "3.50" in html and "1.234" in html and "0 / 0 / 0 / 1" in html
    assert "<script>" not in html and "&lt;script&gt;" in html


def test_blind_review_is_bound_to_text_and_reused_for_equal_outputs():
    row = dict(entries=[exchange("<p>Поездка</p>")], requested="deepseek/deepseek-v4-pro",
               prompt="Велосипед", level="low")
    prepare_review(row)
    rows = [row, dict(row, repeat=2)]
    marks = blind(rows)
    assert len(marks) == 1
    mark = next(iter(marks.values()))
    assert set(mark) == {"text", "prompt", "failed", "note"}
    with pytest.raises(ValueError):
        apply_review(rows, marks)
    mark["failed"] = ["detail"]
    with pytest.raises(ValueError):
        apply_review(rows, marks)
    mark["note"] = "Нет деталей"
    apply_review(rows, marks)
    assert [r["score"] for r in rows] == [3, 3]
    mark["text"] = "Подмена"
    with pytest.raises(ValueError):
        apply_review(rows, marks)


def test_report_separates_unavailable_route_from_zero_score(tmp_path):
    import json
    path = tmp_path / "sample.jsonl"
    rows = [dict(case=c, requested=m, repeat=i, prompt=prompt(c), level="medium", error="Тайм-аут")
            for c, m, i in matrix(1)]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    loaded = load_inputs([path])
    with pytest.raises(ValueError):
        load_inputs([path, path])
    for row in loaded:
        row["actual"] = identity(row)
    html = report(loaded, [])
    assert "0/20" in html and "Тайм-аут" in html
    assert "0.00" not in html
    path.write_text("".join(json.dumps(row) + "\n" for row in rows[:-1]))
    with pytest.raises(ValueError):
        load_inputs([path])
