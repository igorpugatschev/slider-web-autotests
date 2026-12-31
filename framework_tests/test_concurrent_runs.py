"""Контракты изоляции и конкурентного учёта без обращения к рабочему стенду."""
from pathlib import Path
import json
import os
import subprocess
import threading
import pytest
from utils.concurrent_runs import ResourceLease, OwnedResources, account_key, identifier, summarize
from scripts.run_browser_matrix import validate_plan, run_browsers
from utils.pytest_browser_matrix import validate_browser_identity


def terminal(browser="chrome"):
    return {"browser": browser, "returncode": 0, "ledger": {"finished": True, "exitstatus": 0,
            "collected": ["a"], "browser": {"brand": browser}, "reports": [{"nodeid": "a", "when": when, "outcome": "passed"}
                                          for when in ("setup", "call", "teardown")]}}


def test_three_complete_browsers_pass():
    result = summarize(["a"], [terminal(), terminal("yandex"), terminal("edge")])
    assert result["status"] == "PASS" and result["planned"] == result["passed"] == 3


@pytest.mark.parametrize("failure", ["missing", "duplicate_browser", "crash", "timeout", "teardown", "setup", "skip", "duplicate_call", "extra_node", "wrong_collection", "unfinished", "wrong_brand"])
def test_incomplete_or_failed_execution_never_passes(failure):
    children = [terminal(), terminal("yandex")]
    second = children[1]
    if failure == "missing": children.pop()
    elif failure == "duplicate_browser": second["browser"] = "chrome"
    elif failure == "crash": second["ledger"] = None; second["returncode"] = -9
    elif failure == "timeout": second["returncode"] = 124
    elif failure == "wrong_brand": second["ledger"]["browser"]["brand"] = "chrome"
    elif failure == "unfinished": second["ledger"]["finished"] = False
    elif failure == "wrong_collection": second["ledger"]["collected"] = ["b"]
    elif failure == "duplicate_call": second["ledger"]["reports"].append(dict(second["ledger"]["reports"][1]))
    elif failure == "extra_node": second["ledger"]["reports"].append({"nodeid": "b", "when": "call", "outcome": "passed"})
    else:
        phase = "call" if failure == "skip" else failure
        next(p for p in second["ledger"]["reports"] if p["when"] == phase)["outcome"] = "skipped" if failure == "skip" else "failed"
    assert summarize(["a"], children)["status"] != "PASS"


def test_shared_identity_is_normalized_without_disclosing_email():
    key = account_key("https://staging.example.internal/", " User@Example.invalid ")
    assert key == account_key("https://staging.example.internal", "user@example.invalid")
    assert "example" not in key


def test_foreign_data_cannot_be_deleted():
    data = OwnedResources("run-chrome-test")
    with pytest.raises(ValueError): data.require_owned("presentation", 7)
    assert data.created("presentation", 7) == 7
    data.require_owned("presentation", 7)
    calls = []
    data.cleanup("presentation", 7, calls.append)
    assert calls == [7]
    with pytest.raises(ValueError): data.cleanup("presentation", 7, calls.append)
    with pytest.raises(ValueError): data.require_owned("folder", 7)


@pytest.mark.parametrize("value", ["../escape", "a/b", "", "x" * 81])
def test_namespace_rejects_path_injection(value):
    with pytest.raises(ValueError): identifier(value)


def test_lease_exhaustion_release_and_process_crash(tmp_path):
    root = tmp_path / "leases"
    with ResourceLease(root, "account"):
        with pytest.raises(RuntimeError):
            with ResourceLease(root, "account"): pass
    with ResourceLease(root, "account"): pass
    code = "from pathlib import Path; from utils.concurrent_runs import ResourceLease; import os; x=ResourceLease(Path(os.environ['LEASE_TEST_ROOT']), 'account'); x.__enter__(); os._exit(9)"
    result = subprocess.run([str(Path('.venv/bin/python').absolute()), "-c", code], env={**os.environ, "LEASE_TEST_ROOT": str(root)}, capture_output=True)
    assert result.returncode == 9
    with ResourceLease(root, "account"): pass


def plan_and_env(tmp_path):
    binaries = []
    for name in ("chrome", "yandex", "edge"):
        path = tmp_path / name; path.write_text("#!/bin/sh\nexit 0\n"); path.chmod(0o700); binaries.append(str(path))
    plan = {"nodes": ["tests/ui/test_public_smoke.py::test_login_form_visible[chromium]"],
            "timeout_seconds": 20, "profiles": {name: {"executable": binary, "account_prefix": prefix}
                for name, binary, prefix in zip(("chrome", "yandex", "edge"), binaries, ("VALID", "SECOND", "THIRD"))}}
    env = {"BASE_URL": "http://127.0.0.1:1234", "VALID_EMAIL": "one@example.invalid", "VALID_PASSWORD": "fake-one",
           "SECOND_EMAIL": "two@example.invalid", "SECOND_PASSWORD": "fake-two",
           "THIRD_EMAIL": "three@example.invalid", "THIRD_PASSWORD": "fake-three"}
    return plan, env


@pytest.mark.parametrize(("brand", "user_agent"), [
    ("chrome", "Mozilla/5.0 Chrome/158.0 Safari/537.36"),
    ("yandex", "Mozilla/5.0 Chrome/158.0 YaBrowser/25.0 Safari/537.36"),
    ("edge", "Mozilla/5.0 Chrome/158.0 Safari/537.36 Edg/158.0"),
    ("firefox", "Mozilla/5.0 Gecko/20100101 Firefox/145.0"),
])
def test_browser_identity_accepts_exact_brand(brand, user_agent):
    validate_browser_identity(brand, user_agent)


@pytest.mark.parametrize(("brand", "user_agent"), [
    ("chrome", "Mozilla/5.0 Chrome/158.0 YaBrowser/25.0 Safari/537.36"),
    ("chrome", "Mozilla/5.0 Chrome/158.0 Safari/537.36 Edg/158.0"),
    ("yandex", "Mozilla/5.0 Chrome/158.0 Safari/537.36"),
    ("yandex", "Mozilla/5.0 Chrome/158.0 Safari/537.36 Edg/158.0"),
    ("edge", "Mozilla/5.0 Chrome/158.0 Safari/537.36"),
    ("edge", "Mozilla/5.0 Chrome/158.0 YaBrowser/25.0 Safari/537.36"),
])
def test_browser_identity_rejects_another_brand(brand, user_agent):
    with pytest.raises(ValueError):
        validate_browser_identity(brand, user_agent)


@pytest.mark.parametrize("defect", ["duplicate_account", "duplicate_binary", "missing_account", "duplicate_node", "directory", "production", "split_target", "unknown_profile"])
def test_plan_preflight_rejects_unsafe_inputs(tmp_path, defect):
    plan, env = plan_and_env(tmp_path)
    validate_plan(plan, env)
    if defect == "duplicate_account": env["SECOND_EMAIL"] = env["VALID_EMAIL"].upper()
    elif defect == "duplicate_binary": plan["profiles"]["yandex"]["executable"] = plan["profiles"]["chrome"]["executable"]
    elif defect == "missing_account": del env["SECOND_PASSWORD"]
    elif defect == "duplicate_node": plan["nodes"] *= 2
    elif defect == "directory": plan["nodes"] = ["tests/ui/"]
    elif defect == "production": env["BASE_URL"] = "https://slider-ai.ru"
    elif defect == "split_target": env["UI_BASE_URL"] = "http://localhost:1234"
    else: plan["profiles"]["firefox"] = plan["profiles"].pop("chrome")
    with pytest.raises(ValueError): validate_plan(plan, env)


def test_plan_accepts_pytest_unicode_parameter_without_loosening_path_rules(tmp_path):
    plan, env = plan_and_env(tmp_path)
    plan["nodes"] = [r"tests/ui/test_public_smoke.py::test_login_form_visible[chromium-\u0426]"]
    validate_plan(plan, env)
    plan["nodes"] = [r"tests/ui/sub\test_public_smoke.py::test_login_form_visible[chromium]"]
    with pytest.raises(ValueError):
        validate_plan(plan, env)


def test_firefox_required_for_expanded_plan():
    children = [terminal(b) for b in ("chrome", "edge", "yandex")]
    assert summarize(["a"], children, firefox=True)["status"] != "PASS"
    assert summarize(["a"], children + [terminal("firefox")], firefox=True)["status"] == "PASS"
    with pytest.raises(ValueError):
        validate_browser_identity("firefox", "Chrome/120")


@pytest.mark.parametrize("extra", ["EMPTY", "TEST"])
def test_service_or_aliased_slot_rejected_before_launch(tmp_path, extra):
    plan, env = plan_and_env(tmp_path)
    env["SLIDER_UI_SLOTS"] = json.dumps(["VALID", "SECOND", "THIRD", extra])
    env.update(TEST_EMAIL=env["VALID_EMAIL"], TEST_PASSWORD="fixture")
    with pytest.raises(ValueError):
        validate_plan(plan, env)


@pytest.mark.parametrize("defect", [None, "missing", "wrong_brand", "setup"])
def test_four_slots_cover_each_pair_once_or_block(tmp_path, monkeypatch, defect):
    plan, env = plan_and_env(tmp_path)
    env.update(TEST_EMAIL="four@example.invalid", TEST_PASSWORD="fake-four",
               SLIDER_UI_SLOTS=json.dumps(["VALID", "SECOND", "THIRD", "TEST"]))
    plan["nodes"] = [f"tests/ui/test_sample.py::test_{i}[chromium]" for i in range(9)]
    active = set()
    lock = threading.Lock()
    seen = []
    barrier = threading.Barrier(4)

    def child(browser, profile, nodes, directory, environment, timeout, cancelled):
        slot = profile["account_prefix"]
        with lock:
            assert slot not in active
            active.add(slot)
            first = len(seen) < 4
            seen.append((browser, slot, nodes))
        if first:
            barrier.wait(timeout=5)
        result = terminal(browser)
        ledger = result["ledger"]
        ledger["collected"] = nodes
        ledger["reports"] = [{**r, "nodeid": n} for n in nodes for r in ledger["reports"]]
        if browser == "edge" and nodes[0] == plan["nodes"][0]:
            if defect == "missing":
                result["ledger"] = None
            if defect == "wrong_brand":
                ledger["browser"]["brand"] = "chrome"
            if defect == "setup":
                ledger["reports"][0]["outcome"] = "failed"
        with lock:
            active.remove(slot)
        return result

    monkeypatch.setattr("scripts.run_browser_matrix.run_child", child)
    root = tmp_path / "run"
    root.mkdir()
    children = run_browsers(plan, root, env)
    result = summarize(plan["nodes"], children)
    assert (result["status"] == "PASS") == (defect is None)
    if not defect:
        assert result["passed"] == 27
        assert len({slot for _, slot, _ in seen}) == 4
        assert len({slot for brand, slot, _ in seen if brand == "chrome"}) >= 2


@pytest.mark.parametrize("lanes", [1, 2, 3])
def test_short_matrix_overlaps_all_lanes_without_duplicate_cases(tmp_path, monkeypatch, lanes):
    plan, env = plan_and_env(tmp_path)
    plan["profiles"]["firefox"] = {"account_prefix": "TEST", "executable": "firefox"}
    plan["nodes"] = [f"tests/ui/test_sample.py::test_{i}[chromium]" for i in range(4)]
    slots = ["VALID", "SECOND", "THIRD", "TEST", *(f"UI{i}" for i in range(5, 4 * lanes + 1))]
    env["SLIDER_UI_SLOTS"] = json.dumps(slots)
    for slot in slots:
        env[slot + "_EMAIL"] = slot + "@example.invalid"
        env[slot + "_PASSWORD"] = "fixture"
    barrier = threading.Barrier(len(slots))
    seen = []

    def child(browser, profile, nodes, *args):
        seen.append((browser, profile["account_prefix"]))
        barrier.wait(timeout=5)
        result = terminal(browser)
        ledger = result["ledger"]
        ledger["collected"] = nodes
        ledger["reports"] = [{**r, "nodeid": n} for n in nodes for r in ledger["reports"]]
        return result

    monkeypatch.setattr("scripts.run_browser_matrix.run_child", child)
    root = tmp_path / "matrix"
    root.mkdir()
    children = run_browsers(plan, root, env)
    assert summarize(plan["nodes"], children, firefox=True)["passed"] == 16
    assert sorted(s for _, s in seen) == sorted(slots)
    assert sorted(b for b, _ in seen) == sorted(list(plan["profiles"]) * lanes)


def test_task_ui_file_requires_parallel_plan_or_reason():
    from tests.ui.conftest import validate_ui_schedule
    with pytest.raises(pytest.UsageError, match="UI_SERIAL_REASON_REQUIRED"):
        validate_ui_schedule([1, 2], {})
    validate_ui_schedule([1, 2], {"SLIDER_UI_SERIAL_REASON": "Один общий ресурс аккаунта"})


def test_children_overlap_and_never_share_credentials_or_artifacts(tmp_path, monkeypatch):
    plan, env = plan_and_env(tmp_path)
    env.update(SKETCHFAB_API_TOKEN="sketchfab-test-secret", ADMIN_TOKEN="admin-test-secret",
               THIRD_API_KEY="third-test-secret")
    barrier = threading.Barrier(3)
    seen = []
    class Child:
        returncode = 0
        def __init__(self, command, **kwargs):
            child_env = kwargs["env"]
            assert "SECOND_PASSWORD" not in child_env
            assert "ADMIN_TOKEN" not in child_env
            assert "THIRD_API_KEY" not in child_env
            assert child_env["SKETCHFAB_API_TOKEN"] == "sketchfab-test-secret"
            assert child_env["PYTHON_DOTENV_DISABLED"] == "1"
            seen.append((child_env["VALID_EMAIL"], child_env["SLIDER_MATRIX_LEDGER"], command))
            Path(child_env["SLIDER_MATRIX_LEDGER"]).write_text(json.dumps(terminal()["ledger"]))
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def wait(self, **kwargs): barrier.wait(timeout=5); return 0
    monkeypatch.setattr("scripts.run_browser_matrix.subprocess.Popen", Child)
    monkeypatch.setattr("scripts.browser_matrix_watchdog.stop_process_tree", lambda child: None)
    output = tmp_path / "output"
    output.mkdir()
    results = run_browsers(plan, output, env)
    assert len({email for email, _, _ in seen}) == 3
    assert len({ledger for _, ledger, _ in seen}) == 3
    assert all(result["returncode"] == 0 for result in results)


@pytest.mark.parametrize("count", [3, 4])
def test_real_browser_matrix_against_loopback(tmp_path, count):
    """Настоящие headless-браузеры; сервер и аккаунты только фиктивные."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    executables = {
        "chrome": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "yandex": "/Applications/Yandex.app/Contents/MacOS/Yandex",
        "edge": "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    }
    if count == 4:
        from concurrent.futures import ThreadPoolExecutor
        from playwright.sync_api import sync_playwright
        def firefox_binary():
            with sync_playwright() as driver:
                return driver.firefox.executable_path
        with ThreadPoolExecutor(max_workers=1) as worker:
            executables["firefox"] = worker.submit(firefox_binary).result()
    if not all(Path(path).is_file() for path in executables.values()):
        pytest.skip("Брендированные браузеры не установлены на этом исполнителе")
    actors = {
        "one@example.invalid": "one",
        "two@example.invalid": "two",
        "three@example.invalid": "three",
    }
    if count == 4:
        actors["four@example.invalid"] = "four"
    documents = {}
    created_documents = []
    owned_overlap = threading.Barrier(count)
    metrics = {"peak_pending_documents": 0}
    data_lock = threading.Lock()
    overlap = threading.Barrier(count)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args): pass
        def reply(self, body, content_type="application/json", cookie=None):
            encoded = body.encode(); self.send_response(200); self.send_header("Content-Type", content_type)
            if cookie: self.send_header("Set-Cookie", cookie)
            self.send_header("Content-Length", str(len(encoded))); self.end_headers(); self.wfile.write(encoded)
        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/api/v1/auth/login":
                actor = actors[data["email"]]
                self.reply(json.dumps({"success": True, "meta": {}, "data": {"access_token": actor, "token_type": "bearer", "expires_in": 3600}}), cookie=f"actor={actor}; Path=/; HttpOnly")
            elif self.path == "/api/rest_presentation":
                actor = self.headers.get("Authorization", "").removeprefix("Bearer ")
                with data_lock:
                    if data["mode"] == "set" and data["id_pres"] == 0:
                        value = 100 + len(created_documents)
                        documents[value] = actor
                        metrics["peak_pending_documents"] = max(metrics["peak_pending_documents"], len(documents))
                        created_documents.append((value, actor, data["api"]["title"]))
                        response = {"presentation_id": value}
                    else:
                        assert data["id_pres"] not in documents
                        response = {"success": False, "error": "No presentation"}
                if data["mode"] == "set" and data["id_pres"] == 0:
                    owned_overlap.wait(timeout=20)
                self.reply(json.dumps(response))
            else: raise AssertionError("Неожиданный POST")
        def do_DELETE(self):
            value = int(self.path.rsplit("/", 1)[1])
            actor = self.headers.get("Authorization", "").removeprefix("Bearer ")
            with data_lock:
                assert documents.pop(value) == actor
            self.reply('{"success":true}')
        def do_GET(self):
            if self.path == "/api/v1/user":
                actor = self.headers.get("Authorization", "").removeprefix("Bearer ")
                self.reply(json.dumps({"data": {"email": next(email for email, token in actors.items() if token == actor)}}))
            elif self.path == "/auth/login":
                overlap.wait(timeout=20)
                self.reply('''<html><form onsubmit="event.preventDefault();fetch('/api/v1/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email:this.email.value,password:this.password.value})}).then(()=>location.href='/dashboard')"><input name="email" aria-label="Электронная почта"><label>Пароль<input name="password" type="password"></label><button class="Auth__submit">Попробовать</button></form><a href="/auth/forgot_password">Восстановить пароль</a><button>Яндекс</button><button>ВКонтакте</button></html>''', "text/html; charset=utf-8")
            elif self.path.startswith("/dashboard/edit_pres?"):
                from urllib.parse import parse_qs, urlsplit
                value = int(parse_qs(urlsplit(self.path).query)["presentation_id"][0])
                assert "actor=" + documents[value] in self.headers.get("Cookie", "")
                self.reply('''<html><div class="editor" id="editorLayer"><button data-modal-type="media" onclick="document.querySelector('.menu_item').hidden=false">Медиа</button><button data-modal-type="text" onclick="document.querySelector('#text').hidden=false">Текст</button><div class="menu_item" hidden>Загрузить</div><div id="text" hidden>Основной текст</div></div><script>document.onkeydown=e=>{if(e.key==='Escape')document.querySelector('.menu_item').hidden=true}</script></html>''', "text/html; charset=utf-8")
            else: self.reply('{}')
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    try:
        plan, env = plan_and_env(tmp_path)
        if count == 4:
            plan["profiles"]["firefox"] = {"account_prefix": "TEST"}
            env.update(TEST_EMAIL="four@example.invalid", TEST_PASSWORD="fake-four")
        for name, binary in executables.items(): plan["profiles"][name]["executable"] = binary
        env.update(BASE_URL=f"http://127.0.0.1:{server.server_port}", UI_BASE_URL=f"http://127.0.0.1:{server.server_port}")
        plan["timeout_seconds"] = 60
        plan["nodes"].append("tests/ui/test_editor_overlay_lifecycle.py::test_media_overlay_cannot_intercept_next_toolbar_action[chromium]")
        validate_plan(plan, env)
        plan_path = tmp_path / "matrix.json"
        plan_path.write_text(json.dumps(plan))
        output = tmp_path / "results"
        process = subprocess.run([str(Path(".venv/bin/python").absolute()), "-m", "scripts.run_browser_matrix",
                                  "--plan", str(plan_path), "--output", str(output)],
                                 env={**os.environ, **env}, capture_output=True, text=True, timeout=90)
        summaries = list(output.glob("run-*/summary.json"))
        assert len(summaries) == 1, (process.returncode, process.stdout, process.stderr)
        result = json.loads(summaries[0].read_text())
        assert process.returncode == 0 and result["status"] == "PASS", result
        assert result["passed"] == result["planned"] == count * 2
        for brand in executables:
            steps = [s for s in result["lifecycle"] if s["browser"] == brand]
            assert {"call", "teardown", "browser_close"} <= {s["phase"] for s in steps}
            assert all(s["status"] == "completed" and s["duration_ms"] >= 0 for s in steps)
        assert documents == {}
        assert len(created_documents) == count
        assert metrics["peak_pending_documents"] == count
        assert {actor for _, actor, _ in created_documents} == set(actors.values())
        assert len({title for _, _, title in created_documents}) == count
        assert {child["ledger"]["browser"]["brand"] for child in result["children"]} == set(executables)
        assert all(child["ledger"]["browser"]["headless"] for child in result["children"])
        assert result["credit"] == 0
        histories = {}
        for report in summaries[0].parent.glob("**/allure/*-result.json"):
            entry = json.loads(report.read_text())
            if "test_media_overlay" in entry.get("name", ""):
                histories[report.relative_to(summaries[0].parent).parts[0]] = entry["historyId"]
                assert any(p["name"] == "browser_brand" for p in entry["parameters"])
        assert len(set(histories.values())) == count
        journals = list(summaries[0].parent.glob("**/devtools/scenarios/*/resources.json"))
        assert len(journals) == count
        assert len({json.loads(journal.read_text())["namespace"] for journal in journals}) == count
        for journal in journals:
            assert json.loads(journal.read_text())["pending_ids"] == []
        assert all(secret not in summaries[0].read_text() for secret in env.values() if secret.startswith("fake-"))
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=5)


@pytest.mark.parametrize("ledger", ["broken", [], {"reports": "broken"}, {"browser": None, "reports": []}])
def test_corrupted_ledger_is_not_pass(ledger):
    child = terminal("yandex"); child["ledger"] = ledger
    assert summarize(["a"], [terminal(), child])["status"] != "PASS"


def test_canonical_server_identity_cannot_bypass_another_lease(tmp_path, monkeypatch):
    from contextlib import ExitStack
    from types import SimpleNamespace
    from utils.pytest_browser_matrix import matrix_account_lease
    target = "http://localhost:1234"
    root = tmp_path / "leases"
    monkeypatch.setenv("SLIDER_MATRIX_LEASE_ROOT", str(root))
    monkeypatch.setenv("BASE_URL", target)
    monkeypatch.setenv("VALID_EMAIL", "alias@example.invalid")
    class Client:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def get(self, *args, **kwargs):
            return SimpleNamespace(status_code=200, json=lambda: {"data": {"email": "canonical@example.invalid"}})
    monkeypatch.setattr("clients.api_client.APIClient", Client)
    monkeypatch.setattr("utils.auth.login_access_token", lambda *args, **kwargs: "fake-token")
    with ExitStack() as stack:
        config = SimpleNamespace(_matrix_reports=[], _matrix_leases=stack)
        with ResourceLease(root, account_key(target, "canonical@example.invalid")):
            with pytest.raises(RuntimeError, match="занят"):
                next(matrix_account_lease.__wrapped__(SimpleNamespace(config=config)))
    with ResourceLease(root, account_key(target, "alias@example.invalid")): pass


def test_collection_rejects_missing_node_before_browser(tmp_path, monkeypatch):
    from scripts.run_browser_matrix import check_collection

    node = "tests/ui/test_public_smoke.py::test_missing[chromium]"

    def collect(command, **kwargs):
        assert "--collect-only" in command
        assert "VALID_PASSWORD" not in kwargs["env"]
        return subprocess.CompletedProcess(command, 4, stderr=f"ERROR: not found: /project/{node}\n".encode())

    monkeypatch.setattr("scripts.run_browser_matrix.subprocess.run", collect)
    issue = check_collection([node], tmp_path, {"VALID_PASSWORD": "test-secret"})
    assert issue == {"status": "BLOCKED", "phase": "collection", "code": "NODE_NOT_FOUND",
                     "nodeids": [node], "returncode": 4}


def test_collection_reports_owned_fixture_rejection(tmp_path, monkeypatch):
    from scripts.run_browser_matrix import check_collection

    node = "tests/ui/test_public_smoke.py::test_login_form_visible[chromium]"

    def collect(command, **kwargs):
        ledger = Path(kwargs["env"]["SLIDER_MATRIX_LEDGER"])
        ledger.write_text(json.dumps({"issue": {
            "phase": "collection", "code": "OWNED_FIXTURE_MISSING", "nodeid": node,
        }}))
        return subprocess.CompletedProcess(command, 4, stderr=b"")

    monkeypatch.setattr("scripts.run_browser_matrix.subprocess.run", collect)
    assert check_collection([node], tmp_path, {}) == {
        "status": "BLOCKED", "phase": "collection", "code": "OWNED_FIXTURE_MISSING", "nodeid": node,
    }


def test_summary_keeps_other_browser_pass_and_reports_exact_retry():
    chrome, yandex = terminal("chrome"), terminal("yandex")
    yandex["returncode"] = 1
    yandex["ledger"]["exitstatus"] = 1
    yandex["ledger"]["reports"][1].update(outcome="failed", code="TEST_ASSERTION")
    result = summarize(["a"], [yandex, chrome])
    assert result["passed"] == result["failed"] == 1
    assert result["retry_nodeids"] == {"chrome": [], "yandex": ["a"]}
    assert result["first_issue"] == {"browser": "yandex", "nodeid": "a", "phase": "call",
                                     "code": "TEST_ASSERTION", "evidence_ref": "yandex/allure"}


@pytest.mark.parametrize("blocked", [True, False])
def test_main_starts_browsers_only_after_collection(tmp_path, monkeypatch, blocked):
    from scripts import run_browser_matrix as matrix

    plan, env = plan_and_env(tmp_path)
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan))
    monkeypatch.setattr(matrix.sys, "argv", ["matrix", "--plan", str(plan_path), "--output", str(tmp_path)])
    monkeypatch.setattr(matrix, "dotenv_values", lambda _: env)
    for name in ("BASE_URL", "UI_BASE_URL", "VALID_EMAIL", "VALID_PASSWORD", "SECOND_EMAIL", "SECOND_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(matrix, "check_collection", lambda *_: {
        "status": "BLOCKED" if blocked else "PASS",
        "phase": "collection",
    })
    invoked = []

    def children(*args):
        invoked.append(args)
        return []

    monkeypatch.setattr(matrix, "run_browsers", children)
    assert matrix.main() == 1
    assert bool(invoked) is not blocked
    report = json.loads(next(tmp_path.glob("run-*/summary.json")).read_text())
    assert report["status"] == ("BLOCKED_COLLECTION" if blocked else "INCOMPLETE_OR_FAILED")


def test_matrix_reports_failure_types_without_raw_messages(monkeypatch):
    from types import SimpleNamespace
    from utils import pytest_browser_matrix as plugin

    monkeypatch.setenv("SLIDER_MATRIX_LEDGER", "enabled")
    monkeypatch.setattr(plugin, "_reports", [])
    for phase, message in (("call", "AssertionError: secret details"), ("setup", "secret details"),
                           ("call", "ValueError: secret details")):
        plugin.pytest_runtest_logreport(SimpleNamespace(
            nodeid="test", when=phase, outcome="failed", failed=True, duration=0.05,
            longrepr=SimpleNamespace(reprcrash=SimpleNamespace(message=message)),
        ))
    assert [row["code"] for row in plugin._reports] == [
        "TEST_ASSERTION", "TEST_SETUP_ERROR", "TEST_EXCEPTION",
    ]
    assert "secret" not in str(plugin._reports)


def test_matrix_journal_is_readable_before_session_finishes(tmp_path, monkeypatch):
    from contextlib import ExitStack
    from types import SimpleNamespace
    from utils import pytest_browser_matrix as plugin

    path = tmp_path / "ledger.json"
    monkeypatch.setenv("SLIDER_MATRIX_LEDGER", str(path))
    config = SimpleNamespace(_matrix_collected=["a"], _matrix_browser={"brand": "chrome"},
                             _matrix_leases=ExitStack(), _matrix_reports=[])
    monkeypatch.setattr(plugin, "_config", config, raising=False)
    monkeypatch.setattr(plugin, "_reports", [])
    plugin.pytest_runtest_logstart("a", None)
    assert json.loads(path.read_text())["current_nodeid"] == "a"
    for phase in ("setup", "call", "teardown"):
        plugin.pytest_runtest_logreport(SimpleNamespace(nodeid="a", when=phase, outcome="passed", failed=False, duration=0.1))
    live = json.loads(path.read_text())
    assert live["finished"] is False and len(live["reports"]) == 3
    assert sum(row["duration_ms"] for row in live["reports"]) == 300
    plugin.pytest_sessionfinish(SimpleNamespace(config=config), 0)
    assert json.loads(path.read_text())["finished"] is True


def test_watchdog_reports_first_failure_once_and_stops_only_setup_cascade(tmp_path, capsys):
    from scripts.browser_matrix_watchdog import BrowserProgress

    progress = BrowserProgress("chrome", ["a", "b"])
    ledger = terminal()["ledger"]
    ledger["collected"] = ["a", "b"]
    ledger["reports"] = [{"nodeid": "a", "when": "setup", "outcome": "failed", "code": "TEST_SETUP_ERROR"}]
    assert progress.update(ledger, tmp_path) is False
    assert progress.update(ledger, tmp_path) is False
    ledger["reports"].append({"nodeid": "b", "when": "setup", "outcome": "failed", "code": "TEST_SETUP_ERROR"})
    assert progress.update(ledger, tmp_path) is True
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert sum(event["event"] == "first_error" for event in events) == 1
    assert json.loads((tmp_path / "progress.json").read_text())["errors"] == 2
    calls = BrowserProgress("edge", ["a", "b"])
    for row in ledger["reports"]:
        row["when"] = "call"
    assert calls.update(ledger, tmp_path) is False


def test_cancelled_matrix_keeps_verified_completed_scenarios():
    children = [terminal(brand) for brand in ("chrome", "yandex", "edge")]
    children[0]["ledger"]["finished"] = False
    children[0]["returncode"] = 130
    result = summarize(["a"], children)
    assert result["status"] != "PASS"
    assert result["passed"] == 3
    assert result["first_issue"]["code"] == "UNVERIFIED_BROWSER_OR_COLLECTION"


@pytest.mark.skipif(os.name == "nt", reason="POSIX process group; Windows требует отдельного runtime evidence")
@pytest.mark.parametrize("reason", ["cancel", "timeout", "leader_exit"])
def test_watchdog_reaps_owned_descendants_and_preserves_unrelated_process(tmp_path, reason):
    import sys
    import time
    from scripts.browser_matrix_watchdog import watch_child

    pid_file = tmp_path / "descendant"
    descendant = "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"
    script = (
        "import subprocess,sys,time; from pathlib import Path; "
        f"p=subprocess.Popen([sys.executable,'-c',{descendant!r}]); "
        f"Path({str(pid_file)!r}).write_text(str(p.pid)); "
        + ("sys.exit(0)" if reason == "leader_exit" else "time.sleep(60)")
    )
    unrelated = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    child = subprocess.Popen([sys.executable, "-c", script], start_new_session=True)
    try:
        deadline = time.monotonic() + 5
        while not pid_file.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert pid_file.exists(), "Дочерний процесс не подтвердил старт"
        cancelled = threading.Event()
        if reason == "cancel":
            cancelled.set()
        code = watch_child(child, tmp_path, "chrome", ["a"], 0 if reason == "timeout" else 5,
                           cancelled, lambda _: None)
        assert code == {"cancel": 130, "timeout": 124, "leader_exit": 0}[reason]
        assert child.poll() is not None
        descendant_pid = int(pid_file.read_text())
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            result = subprocess.run(["ps", "-p", str(descendant_pid), "-o", "stat="],
                                    capture_output=True, text=True)
            if not result.stdout.strip() or result.stdout.strip().startswith("Z"):
                break
            time.sleep(0.02)
        else:
            pytest.fail("Watchdog оставил собственный дочерний процесс работающим")
        assert unrelated.poll() is None
    finally:
        from scripts.browser_matrix_watchdog import stop_process_tree
        stop_process_tree(child)
        unrelated.terminate()
        unrelated.wait(timeout=5)


def test_watchdog_cancellation_signal_restores_previous_handler():
    import signal
    from scripts.browser_matrix_watchdog import cancellation_scope

    before = signal.getsignal(signal.SIGTERM)
    with cancellation_scope() as cancelled:
        os.kill(os.getpid(), signal.SIGTERM)
        assert cancelled.is_set()
    assert signal.getsignal(signal.SIGTERM) == before
