"""Контракты миграции старых сценариев: чужая очистка, аварии, точный состав."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import json
import os
import subprocess
import threading
from unittest.mock import Mock

import pytest
from utils.concurrent_runs import OwnedResources
from tests.ui.owned_presentations import OwnedPresentationFactory
from scripts.build_browser_plan import ROOT, build_plan
from tests.ui.helpers import ui_owned_document as ui_owned


@pytest.mark.parametrize("template_group", ["Готовые шаблоны", "Мои шаблоны"])
def test_draft_without_picker_requires_ready_editor(monkeypatch, template_group):
    """В старом редакторе панель скрыта. Незагруженный холст не является готовым документом."""
    page = Mock()
    dialog = page.get_by_role.return_value.filter.return_value
    dialog.get_by_role.return_value.get_attribute.return_value = (
        "https://example.com/dashboard/edit_pres?presentation_id=41"
    )
    canvas = Mock()
    page.locator.side_effect = lambda selector: canvas if selector == "#editorLayer" else Mock()
    unavailable = Mock()
    unavailable.to_be_visible.side_effect = AssertionError("Холст отсутствует")
    monkeypatch.setattr(ui_owned, "expect", lambda element: unavailable if element is canvas else Mock())
    with pytest.raises(AssertionError, match="Холст отсутствует"):
        ui_owned.open_ui_draft(page, "https://example.com", require_picker=False,
                              template_group=template_group)
    unavailable.to_be_visible.side_effect = None
    assert ui_owned.open_ui_draft(page, "https://example.com", require_picker=False,
                                 template_group=template_group) == 41
    dialog.get_by_role.assert_any_call("radio", name=template_group, exact=True)


@pytest.mark.parametrize("returned_id", [41, 82])
@pytest.mark.parametrize("template_group", ["Готовые шаблоны", "Мои шаблоны"])
def test_failed_ui_preparation_deletes_only_created_copy(monkeypatch, returned_id, template_group):
    """Ошибка UI-подготовки не разрешает удаление шаблона-источника."""
    source_id = 41
    listeners = {}
    deleted = []
    page = SimpleNamespace(
        on=lambda event, callback: listeners.update({event: callback}),
        remove_listener=lambda event, callback: listeners.pop(event),
    )
    draft = Mock(return_value=source_id)
    monkeypatch.setattr(ui_owned, "open_ui_draft", draft)
    monkeypatch.setattr(ui_owned, "close_templates_panel", lambda *_: None)
    monkeypatch.setattr(ui_owned, "_create_text_block", lambda *_: "text")
    monkeypatch.setattr(ui_owned, "_record_document", lambda *_: None)
    monkeypatch.setattr(ui_owned, "delete_presentation",
                        lambda _client, _token, pid, **_: deleted.append(pid))

    def failed_save(*_):
        listeners["response"](SimpleNamespace(
            url="https://example.com/api/rest_presentation",
            request=SimpleNamespace(method="POST", post_data_json={"mode": "set", "id_pres": 0}),
            json=lambda: {"success": True, "presentation_id": returned_id},
        ))
        raise RuntimeError("Пользовательская подготовка прервана")

    monkeypatch.setattr(ui_owned, "_type_and_save_text", failed_save)
    with pytest.raises(RuntimeError, match="подготовка прервана"):
        ui_owned.create_ui_document(page, "https://example.com", object(), "fake-token",
                                    template_group=template_group)

    assert draft.call_args.kwargs["template_group"] == template_group
    assert deleted == ([] if returned_id == source_id else [returned_id])
    assert not listeners


@pytest.fixture
def lifecycle(monkeypatch):
    created = []; deleted = []; next_ids = iter(range(100, 200))
    def create(client, token, **kwargs):
        value = next(next_ids); created.append((value, kwargs["title"])); return value
    def delete(client, token, value, **kwargs):
        deleted.append(value); return SimpleNamespace(status="success")
    monkeypatch.setattr("tests.ui.owned_presentations.create_disposable_presentation", create)
    monkeypatch.setattr("tests.ui.owned_presentations.delete_presentation", delete)
    monkeypatch.setattr("tests.ui.owned_presentations.presentation_is_absent", lambda *args: True)
    return created, deleted


def factory(namespace="slider-test-chrome-node"):
    return OwnedPresentationFactory(object(), "synthetic-token", OwnedResources(namespace))


@pytest.mark.parametrize("returned_id", [42, None, True, -1, 123])
def test_duplicate_cleanup_never_targets_seed(lifecycle, monkeypatch, returned_id):
    from tests.ui import owned_presentations
    response = SimpleNamespace(status_code=200, json=lambda: {"success": True, "data": {"id": returned_id}})
    monkeypatch.setattr(owned_presentations, "authorized_post", lambda *a, **kw: response)
    documents = factory()
    if returned_id == 123:
        assert documents.duplicate(42) == 123
    else:
        with pytest.raises(AssertionError):
            documents.duplicate(42)
    assert 42 not in documents.pending
    documents.cleanup_remaining()
    assert not documents.pending


def test_foreign_id_never_reaches_delete(lifecycle):
    _, deleted = lifecycle
    with pytest.raises(ValueError): factory().delete(42)
    assert deleted == []


def test_create_registers_namespace_and_cleanup_proves_absence(lifecycle):
    created, deleted = lifecycle; owned = factory()
    value = owned.create()
    owned.resources.require_owned("presentation", value)
    assert created == [(value, owned.namespace + "-1")]
    assert owned.delete(value).status == "success"
    assert deleted == [value] and owned.pending == {} and owned.resources.ids == set()
    with pytest.raises(ValueError): owned.delete(value)
    assert deleted == [value]


def test_failure_before_explicit_finally_cleans_only_created_ids(lifecycle):
    _, deleted = lifecycle; owned = factory()
    first = owned.create(); second = owned.create()
    try:
        raise RuntimeError("Ошибка подготовки UI")
    except RuntimeError:
        owned.cleanup_remaining()
    assert deleted == [first, second]
    assert owned.pending == {}


def test_cleanup_readback_failure_is_not_success(lifecycle, monkeypatch):
    owned = factory(); value = owned.create()
    monkeypatch.setattr("tests.ui.owned_presentations.presentation_is_absent", lambda *args: False)
    with pytest.raises(AssertionError, match="не подтверждена"): owned.delete(value)
    assert value in owned.pending
    with pytest.raises(AssertionError, match="Не очищены"): owned.cleanup_remaining()


def test_cleanup_attempts_remaining_owned_ids_after_one_failure(lifecycle, monkeypatch):
    owned = factory(); first = owned.create(); second = owned.create(); calls = []
    def delete(client, token, value, **kwargs):
        calls.append(value)
        if value == first: raise RuntimeError("Сбой удаления")
        return SimpleNamespace(status="success")
    monkeypatch.setattr("tests.ui.owned_presentations.delete_presentation", delete)
    with pytest.raises(AssertionError): owned.cleanup_remaining()
    assert calls == [first, second] and list(owned.pending) == [first]


def test_concurrent_factories_have_disjoint_data_and_namespaces(lifecycle):
    one = factory("slider-test-chrome-node"); two = factory("slider-test-yandex-node")
    barrier = threading.Barrier(2)
    def run(owned):
        value = owned.create(); barrier.wait(timeout=5)
        owned.resources.require_owned("presentation", value)
        other = two if owned is one else one
        with pytest.raises(ValueError): other.resources.require_owned("presentation", value)
        owned.delete(value); return value
    with ThreadPoolExecutor(max_workers=2) as executor:
        values = list(executor.map(run, (one, two)))
    assert len(set(values)) == 2 and len({name for _, name in lifecycle[0]}) == 2


def test_creation_title_does_not_modify_shared_fixture(monkeypatch):
    from tests.ui import editor_content_helpers as helpers
    source = {"api": {"title": "original"}, "mode": "set", "id_pres": 0}
    requests = []
    monkeypatch.setattr(helpers, "load_json", lambda path: source)
    monkeypatch.setattr(helpers._DISPOSABLE_PRESENTATION_CLEANUP_GATE, "ensure_mutating_allowed", lambda: None)
    class Client:
        def post(self, path, **kwargs):
            requests.append(kwargs["json"])
            return SimpleNamespace(status_code=200, json=lambda: {"presentation_id": 100})
    helpers.create_disposable_presentation(Client(), "synthetic-token", title="slider-chrome-run")
    helpers.create_disposable_presentation(Client(), "synthetic-token")
    assert requests[0]["api"]["title"] == "slider-chrome-run"
    assert requests[1]["api"]["title"] == source["api"]["title"] == "original"


def test_builder_preserves_all_38_exact_nodes_without_machine_specific_data():
    plan = build_plan("editor-independent", "/path/to/chrome", "/path/to/yandex", "/path/to/edge")
    assert len(plan["nodes"]) == len(set(plan["nodes"])) == 38
    assert all(node.startswith("tests/ui/") and "[chromium" in node for node in plan["nodes"])
    assert plan["profiles"]["chrome"]["account_prefix"] == "VALID"
    assert plan["profiles"]["yandex"]["account_prefix"] == "SECOND"
    assert plan["profiles"]["edge"]["account_prefix"] == "THIRD"
    assert "password" not in json.dumps(plan).lower()


def test_all_38_existing_nodes_collect_with_real_ownership_fixture_closures(tmp_path):
    plan = build_plan("editor-independent", "/path/to/chrome", "/path/to/yandex", "/path/to/edge")
    expected = plan["nodes"]
    ledger = tmp_path / "collection.json"
    result = subprocess.run([str(ROOT / ".venv/bin/python"), "-m", "pytest", "-p", "utils.pytest_browser_matrix",
                             "--collect-only", "-q", *expected], cwd=ROOT,
                            env={**os.environ, "PYTHON_DOTENV_DISABLED": "1", "SLIDER_MATRIX_LEDGER": str(ledger),
                                 "SLIDER_MATRIX_NODES": json.dumps(expected)}, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr + result.stdout[-2000:]
    receipt = json.loads(ledger.read_text())
    assert receipt["collected"] == expected
    assert receipt["reports"] == []  # Collection не выдаётся за выполнение.


def test_pending_resource_journal_survives_before_ui_and_becomes_empty_after_cleanup(lifecycle, tmp_path):
    journal = tmp_path / "resources.json"
    owned = OwnedPresentationFactory(object(), "synthetic-token", OwnedResources("unique-run"), journal)
    value = owned.create()
    assert json.loads(journal.read_text())["pending_ids"] == [value]
    assert journal.stat().st_mode & 0o077 == 0
    owned.delete(value)
    assert json.loads(journal.read_text())["pending_ids"] == []
    assert "synthetic-token" not in journal.read_text()


def test_uncertain_create_is_reconciled_without_retrying_post(lifecycle, monkeypatch):
    from tests.ui import owned_presentations as module
    calls = []
    def interrupted(*args, **kwargs):
        calls.append("create"); raise RuntimeError("Ответ потерян после создания")
    monkeypatch.setattr(module, "create_disposable_presentation", interrupted)
    class Client:
        def get(self, *args, **kwargs):
            data = {"success": True, "meta": {}, "data": [
                {"id": 123, "name": "own-run-1", "cover": "", "created": "", "shared": False},
                {"id": 456, "name": "foreign-run-1", "cover": "", "created": "", "shared": False}],
                "pagination": {"current_page":1,"page_size":12,"total_pages":1,"total_items":2,"has_next":False,"has_previous":False}}
            return SimpleNamespace(status_code=200, json=lambda: data)
    monkeypatch.setattr(module, "get_presentation_json", lambda *args: {"title":"own-run-1"})
    owned = OwnedPresentationFactory(Client(), "synthetic-token", OwnedResources("own-run"))
    with pytest.raises(RuntimeError): owned.create()
    owned.cleanup_remaining()
    assert calls == ["create"] and lifecycle[1] == [123]
    assert owned.uncertain_titles == set()


def test_uncertain_create_without_proof_is_not_reported_as_clean(lifecycle, monkeypatch, tmp_path):
    from tests.ui import owned_presentations as module
    monkeypatch.setattr(module, "create_disposable_presentation", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("Нет ответа")))
    owned = OwnedPresentationFactory(object(), "synthetic-token", OwnedResources("unique-run"), tmp_path / "resources.json")
    with pytest.raises(RuntimeError): owned.create()
    with pytest.raises(AssertionError): owned.cleanup_remaining()
    assert json.loads((tmp_path / "resources.json").read_text())["uncertain_titles"] == ["unique-run-1"]
    assert lifecycle[1] == []


def test_plan_builder_cli_writes_private_plan_and_never_overwrites(tmp_path):
    output = tmp_path / "plan.json"
    command = [str(ROOT / ".venv/bin/python"), "-m", "scripts.build_browser_plan", "--suite", "editor-independent",
               "--chrome", "/path/to/chrome", "--yandex", "/path/to/yandex",
               "--edge", "/path/to/edge", "--output", str(output)]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["browser_executions"] == 114
    original = output.read_bytes()
    assert output.stat().st_mode & 0o077 == 0
    repeated = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    assert repeated.returncode != 0 and output.read_bytes() == original


class _RecordingDeleteClient:
    """Подставной клиент: возвращает заранее заданные ответы DELETE по порядку."""

    def __init__(self, statuses):
        self.statuses = list(statuses)
        self.calls = []

    def delete(self, path, **kwargs):
        self.calls.append(path)
        status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        return SimpleNamespace(status_code=status, text=f"<html>{status}</html>")


def _delete_fixture(monkeypatch):
    from tests.ui import editor_content_helpers as helpers
    monkeypatch.setattr(helpers._DISPOSABLE_PRESENTATION_CLEANUP_GATE, "ensure_mutating_allowed", lambda: None)
    monkeypatch.setattr(helpers._DISPOSABLE_PRESENTATION_CLEANUP_GATE, "record", lambda *args, **kwargs: None)
    monkeypatch.setattr(helpers, "_cleanup_sleep", lambda seconds: None)
    return helpers


def test_cleanup_retries_transient_gateway_error(monkeypatch):
    helpers = _delete_fixture(monkeypatch)
    client = _RecordingDeleteClient([502, 200])
    result = helpers.delete_presentation(client, "synthetic-token", 4242)
    assert result.status == "success"
    assert len(client.calls) == 2, client.calls


def test_cleanup_reports_debt_after_transient_attempts(monkeypatch):
    from scripts.qa_readiness import CleanupFailure
    helpers = _delete_fixture(monkeypatch)
    client = _RecordingDeleteClient([502])
    with pytest.raises(CleanupFailure, match="502"):
        helpers.delete_presentation(client, "synthetic-token", 4242)
    assert len(client.calls) == helpers.CLEANUP_ATTEMPTS, client.calls


def test_cleanup_does_not_retry_non_transient_failure(monkeypatch):
    from scripts.qa_readiness import CleanupFailure
    helpers = _delete_fixture(monkeypatch)
    client = _RecordingDeleteClient([500])
    with pytest.raises(CleanupFailure, match="500"):
        helpers.delete_presentation(client, "synthetic-token", 4242)
    assert len(client.calls) == 1, client.calls


def test_cleanup_absent_presentation_is_never_retried(monkeypatch):
    helpers = _delete_fixture(monkeypatch)
    client = _RecordingDeleteClient([404])
    result = helpers.delete_presentation(client, "synthetic-token", 4242)
    assert result.status == "already_absent"
    assert len(client.calls) == 1, client.calls
