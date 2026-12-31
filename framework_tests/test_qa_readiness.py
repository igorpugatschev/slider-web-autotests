from __future__ import annotations

import ast
import subprocess
import sys
import textwrap
from pathlib import Path
from time import monotonic, sleep
from xml.etree import ElementTree

import pytest

from scripts.qa_readiness import (
    CapabilityObservationKind,
    CleanupActionResult,
    CleanupContinuationBlocked,
    CleanupContinuationGate,
    CleanupFailure,
    CapabilityEvidence,
    EvidenceRef,
    ReadinessResult,
    ReadinessContractError,
    TransientInfrastructureFailure,
    authorize_not_applicable,
    evaluate_cleanup_continuation,
    evaluate_micro_oracle,
    evaluate_readiness,
    run_cleanup,
    run_with_transient_retry,
)
from scripts.targeted_profiles import load_profile_registry
from tests.ui.editor_content_helpers import (
    assert_presentation_moved_to_trash,
    DisposablePresentationEnvironmentBlocked,
    create_disposable_presentation,
    delete_presentation,
    reset_disposable_presentation_cleanup_gate_for_isolated_test,
    set_presentation_json,
)


REPO_ROOT = Path(__file__).resolve().parents[1]


def _evidence(
    observation_kind: CapabilityObservationKind,
    locator: str,
    *,
    http_status: int | None = None,
) -> CapabilityEvidence:
    return CapabilityEvidence(
        available=True,
        observation_kind=observation_kind,
        evidence_refs=(EvidenceRef(observation_kind=observation_kind, locator=locator),),
        http_status=http_status,
    )


@pytest.fixture(scope="module")
def profiles():
    return load_profile_registry(REPO_ROOT / "config/targeted_profiles.yaml")


@pytest.fixture
def isolated_disposable_cleanup_gate():
    reset_disposable_presentation_cleanup_gate_for_isolated_test()
    yield
    reset_disposable_presentation_cleanup_gate_for_isolated_test()


def test_readiness_evaluates_only_required_capabilities(profiles):
    result = evaluate_readiness(
        profiles["public-smoke"],
        {
            "public_http": _evidence(
                CapabilityObservationKind.HTTP_RESPONSE,
                "GET /",
                http_status=200,
            ),
            "unused_optional_service": CapabilityEvidence(
                available=False,
                observation_kind=CapabilityObservationKind.RUNTIME_PROBE,
                evidence_refs=(
                    EvidenceRef(
                        observation_kind=CapabilityObservationKind.RUNTIME_PROBE,
                        locator="runtime:optional-service-config",
                    ),
                ),
            ),
        },
    )

    assert result.status == "ready"
    assert result.missing_capabilities == ()


def test_capability_evidence_rejects_unverifiable_free_form_claim():
    with pytest.raises(ValueError, match="typed EvidenceRef"):
        CapabilityEvidence(
            available=True,
            observation_kind=CapabilityObservationKind.RUNTIME_PROBE,
            evidence_refs=("trust me, capability is available",),
        )


def test_readiness_blocks_available_capability_without_typed_evidence_refs(profiles):
    result = evaluate_readiness(
        profiles["public-smoke"],
        {
            "public_http": CapabilityEvidence(
                available=True,
                observation_kind=CapabilityObservationKind.HTTP_RESPONSE,
                evidence_refs=(),
                http_status=200,
            )
        },
    )

    assert result.status == "blocked"
    assert result.missing_capabilities == ("public_http",)
    assert result.confirmed_capabilities == ()
    assert result.evidence_refs == ()


def test_capability_evidence_rejects_reference_with_different_observation_kind():
    with pytest.raises(ValueError, match="observation kind"):
        CapabilityEvidence(
            available=True,
            observation_kind=CapabilityObservationKind.RUNTIME_PROBE,
            evidence_refs=(
                EvidenceRef(
                    observation_kind=CapabilityObservationKind.UI_CONTRACT,
                    locator="ui:editor-text-contract",
                ),
            ),
        )


def test_not_applicable_requires_explicit_profile_authorization(profiles):
    with pytest.raises(ReadinessContractError, match="не разрешает not_applicable"):
        authorize_not_applicable(
            profiles["text-blocks"],
            capability="disposable_presentation",
            reason="capability is unavailable on this runtime",
            symptom="HTTP 501 from presentation creation endpoint",
        )


def test_unregistered_not_applicable_is_blocked(profiles):
    with pytest.raises(ReadinessContractError, match="не разрешает not_applicable"):
        authorize_not_applicable(
            profiles["public-smoke"],
            capability="authenticated_session",
            reason="credentials missing",
            symptom="HTTP 401",
        )


def test_http_status_is_recorded_as_symptom_not_root_cause(profiles):
    result = evaluate_readiness(
        profiles["text-blocks"],
        {
            "authenticated_session": CapabilityEvidence(
                available=False,
                observation_kind=CapabilityObservationKind.HTTP_RESPONSE,
                evidence_refs=(
                    EvidenceRef(
                        observation_kind=CapabilityObservationKind.HTTP_RESPONSE,
                        locator="POST /api/auth/login",
                    ),
                ),
                http_status=401,
            ),
            "disposable_presentation": _evidence(
                CapabilityObservationKind.HTTP_RESPONSE,
                "POST /api/rest_presentation",
            ),
            "editor_text_contract": _evidence(
                CapabilityObservationKind.UI_CONTRACT,
                "ui:editor-text-contract",
            ),
        },
    )

    assert result.status == "blocked"
    assert result.root_cause is None
    assert result.symptoms == ("HTTP 401 for authenticated_session",)


def test_readiness_time_budget_is_applied(profiles):
    result = evaluate_readiness(
        profiles["public-smoke"],
        {
            "public_http": _evidence(
                CapabilityObservationKind.HTTP_RESPONSE,
                "GET /",
                http_status=200,
            )
        },
        elapsed_seconds=21,
    )

    assert result.status == "blocked"
    assert "time budget" in result.reason


@pytest.mark.parametrize(
    ("passed", "elapsed_seconds", "expected_status"),
    [(True, 1, "passed"), (False, 1, "failed"), (True, 31, "timed_out")],
)
def test_micro_oracle_applies_profile_time_budget(
    profiles, passed, elapsed_seconds, expected_status
):
    result = evaluate_micro_oracle(
        profiles["public-smoke"],
        passed=passed,
        elapsed_seconds=elapsed_seconds,
        evidence="public runtime observation",
    )

    assert result.status == expected_status


def test_assertion_failure_is_never_retried():
    attempts = 0

    def operation():
        nonlocal attempts
        attempts += 1
        raise AssertionError("product oracle failed")

    with pytest.raises(AssertionError, match="product oracle failed"):
        run_with_transient_retry(operation, max_attempts=3)

    assert attempts == 1


def test_proven_transient_infrastructure_failure_can_be_retried():
    attempts = 0

    def operation():
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise TransientInfrastructureFailure("connection reset", evidence="transport reset")
        return "ok"

    assert run_with_transient_retry(operation, max_attempts=2) == "ok"
    assert attempts == 2


@pytest.mark.parametrize(
    ("action", "expected_status"),
    [
        (lambda: CleanupActionResult.REMOVED, "success"),
        (lambda: CleanupActionResult.ALREADY_ABSENT, "already_absent"),
        (lambda: (_ for _ in ()).throw(CleanupFailure("HTTP 500")), "failed"),
        (lambda: (_ for _ in ()).throw(KeyboardInterrupt()), "interrupted"),
    ],
)
def test_cleanup_classifies_success_failure_interruption_and_idempotency(action, expected_status):
    result = run_cleanup(action, owner="profile:text-blocks", resource_id=42, timeout_seconds=10)

    assert result.status == expected_status
    assert result.owner == "profile:text-blocks"


def test_cleanup_enforces_timeout_budget():
    completed = False

    def hanging_action():
        nonlocal completed
        sleep(0.5)
        completed = True
        return CleanupActionResult.REMOVED

    started_at = monotonic()
    result = run_cleanup(
        hanging_action,
        owner="profile:text-blocks",
        resource_id=42,
        timeout_seconds=0.05,
    )
    wall_time = monotonic() - started_at

    assert result.status == "timed_out"
    assert wall_time < 0.3
    assert completed is False
    decision = evaluate_cleanup_continuation(result, product_observation="passed")
    assert decision.mutating_continuation_allowed is False
    assert decision.cleanup_debt is True


def test_cleanup_debt_blocks_mutating_continuation_without_changing_product_observation():
    cleanup = run_cleanup(
        lambda: (_ for _ in ()).throw(CleanupFailure("delete failed")),
        owner="profile:text-blocks",
        resource_id=42,
        timeout_seconds=10,
    )

    decision = evaluate_cleanup_continuation(cleanup, product_observation="passed")

    assert decision.mutating_continuation_allowed is False
    assert decision.product_observation == "passed"
    assert decision.cleanup_debt is True


def test_cleanup_continuation_gate_blocks_next_mutating_action_but_preserves_observation():
    gate = CleanupContinuationGate(profile_id="text-blocks")
    cleanup = run_cleanup(
        lambda: (_ for _ in ()).throw(CleanupFailure("delete failed")),
        owner="profile:text-blocks",
        resource_id=42,
        timeout_seconds=10,
    )

    decision = gate.record(cleanup, product_observation="passed")

    assert decision.product_observation == "passed"
    with pytest.raises(CleanupContinuationBlocked, match="text-blocks"):
        gate.ensure_mutating_allowed()


def test_cleanup_continuation_gate_stays_open_after_idempotent_cleanup():
    gate = CleanupContinuationGate(profile_id="text-blocks")
    cleanup = run_cleanup(
        lambda: CleanupActionResult.ALREADY_ABSENT,
        owner="profile:text-blocks",
        resource_id=42,
        timeout_seconds=10,
    )

    gate.record(cleanup, product_observation="failed")

    gate.ensure_mutating_allowed()


@pytest.mark.parametrize("cleanup_action", [
    lambda: CleanupActionResult.REMOVED,
    lambda: CleanupActionResult.ALREADY_ABSENT,
])
def test_cleanup_gate_keeps_resource_debt_until_matching_resource_is_cleaned(cleanup_action):
    gate = CleanupContinuationGate(profile_id="text-blocks")
    failed_cleanup = run_cleanup(
        lambda: (_ for _ in ()).throw(CleanupFailure("delete failed")),
        owner="profile:text-blocks",
        resource_id=42,
        timeout_seconds=10,
    )
    unrelated_cleanup = run_cleanup(
        cleanup_action,
        owner="profile:text-blocks",
        resource_id=43,
        timeout_seconds=10,
    )

    debt_decision = gate.record(failed_cleanup, product_observation="passed")
    unrelated_decision = gate.record(unrelated_cleanup, product_observation="failed")

    assert debt_decision.product_observation == "passed"
    assert unrelated_decision.product_observation == "failed"
    with pytest.raises(CleanupContinuationBlocked, match="42"):
        gate.ensure_mutating_allowed()

    matching_cleanup = run_cleanup(
        lambda: CleanupActionResult.REMOVED,
        owner="profile:text-blocks",
        resource_id=42,
        timeout_seconds=10,
    )
    gate.record(matching_cleanup, product_observation="passed")

    gate.ensure_mutating_allowed()


class _Response:
    def __init__(self, status_code: int, payload: dict | None = None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text

    def json(self) -> dict:
        return self._payload


class _APIClient:
    def __init__(
        self,
        response: _Response,
        *,
        post_response: _Response | None = None,
        delete_response: _Response | None = None,
    ) -> None:
        self.response = response
        self.post_response = post_response or response
        self.delete_response = delete_response or response
        self.post_calls = 0

    def post(self, *_args, **_kwargs):
        self.post_calls += 1
        return self.post_response

    def delete(self, *_args, **_kwargs):
        return self.delete_response


class _DashboardInventoryClient:
    def __init__(self, *, active_ids: list[int], trash_ids: list[int]) -> None:
        self.inventory = {"my": active_ids, "trash": trash_ids}

    def get(self, _path, *, params, **_kwargs):
        ids = self.inventory[params["title"]]
        return _Response(
            200,
            payload={
                "data": [
                    {
                        "cover": "",
                        "created": "2026-08-13T00:00:00Z",
                        "id": item_id,
                        "name": f"QA {item_id}",
                        "shared": False,
                    }
                    for item_id in ids
                ],
                "pagination": {
                    "current_page": 1,
                    "has_next": False,
                    "has_previous": False,
                    "page_size": 12,
                    "total_items": len(ids),
                    "total_pages": 1,
                },
                "success": True,
                "error": None,
                "description": None,
                "meta": {},
            },
        )


def test_cleanup_readback_ignores_object_shaped_sharing_details():
    class SharedInventory(_DashboardInventoryClient):
        def get(self, path, *, params, **kwargs):
            response = super().get(path, params=params, **kwargs)
            response.json()["data"][0]["shared"] = {"edit": False}
            return response

    client = SharedInventory(active_ids=[7], trash_ids=[42])
    assert assert_presentation_moved_to_trash(client, "token", 42)["trash"] == (42,)


@pytest.mark.parametrize("trash_ids", [[42, *range(20, 9, -1)], [50, *range(20, 9, -1)]])
def test_cleanup_readback_stops_before_unrelated_historical_pages(trash_ids):
    """Удаление своего ID не требует snapshot всей изменяемой исторической корзины."""
    class HistoricalInventory(_DashboardInventoryClient):
        def get(self, path, *, params, **kwargs):
            assert params["page"] == 1, "Не нужно читать старую часть корзины"
            response = super().get(path, params=params, **kwargs)
            if params["title"] == "trash":
                response.json()["pagination"].update(
                    has_next=True, total_pages=703, total_items=8433,
                )
            return response

    client = HistoricalInventory(active_ids=[7], trash_ids=trash_ids)
    if 42 in trash_ids:
        result = assert_presentation_moved_to_trash(client, "token", 42)
        assert result == {"active": (7,), "trash": tuple(trash_ids)}
    else:
        with pytest.raises(AssertionError, match="ровно одно вхождение"):
            assert_presentation_moved_to_trash(client, "token", 42)


@pytest.mark.parametrize(
    ("trash_ids", "message"),
    [([9, 42], "expected ID DESC"), ([42, 42], "duplicate presentation IDs")],
)
def test_cleanup_readback_rejects_unreliable_order_or_duplicate_ids(trash_ids, message):
    client = _DashboardInventoryClient(active_ids=[7], trash_ids=trash_ids)

    with pytest.raises(AssertionError, match=message):
        assert_presentation_moved_to_trash(client, "token", 42)


def test_cleanup_readback_finds_target_beyond_first_page():
    class PagedInventory(_DashboardInventoryClient):
        def get(self, path, *, params, **kwargs):
            if params["title"] == "my":
                return super().get(path, params=params, **kwargs)
            page = params["page"]
            assert page in (1, 2)
            self.inventory["trash"] = list(range(60, 48, -1)) if page == 1 else [42, 9]
            response = super().get(path, params=params, **kwargs)
            response.json()["pagination"].update(
                current_page=page, has_next=page == 1, has_previous=page == 2,
                total_pages=2, total_items=14,
            )
            return response

    result = assert_presentation_moved_to_trash(
        PagedInventory(active_ids=[7], trash_ids=[]), "token", 42,
    )

    assert result == {"active": (7,), "trash": (*range(60, 48, -1), 42, 9)}


class _InterruptingDeleteAPIClient(_APIClient):
    def delete(self, *_args, **_kwargs):
        raise KeyboardInterrupt


class _HangingDeleteAPIClient(_APIClient):
    def delete(self, *_args, **_kwargs):
        sleep(0.2)
        return self.delete_response


def test_disposable_presentation_http_status_needs_profile_controlled_not_applicable():
    client = _APIClient(_Response(501, text="not implemented"))

    with pytest.raises(AssertionError, match="HTTP status является symptom"):
        create_disposable_presentation(client, "token")


def test_disposable_presentation_rejects_untrusted_mapping_root_cause():
    client = _APIClient(_Response(501, text="not implemented"))
    untrusted_readiness = {
        "status": "blocked",
        "missing_capabilities": ["disposable_presentation"],
        "root_cause": "trust me",
    }

    with pytest.raises(AssertionError, match="HTTP status является symptom"):
        create_disposable_presentation(
            client,
            "token",
            readiness=untrusted_readiness,
        )


def test_disposable_presentation_accepts_evaluated_capability_root_cause(profiles):
    readiness = evaluate_readiness(
        profiles["text-blocks"],
        {
            "authenticated_session": _evidence(
                CapabilityObservationKind.RUNTIME_PROBE,
                "runtime:authenticated-session",
            ),
            "disposable_presentation": CapabilityEvidence(
                available=False,
                observation_kind=CapabilityObservationKind.RUNTIME_PROBE,
                evidence_refs=(
                    EvidenceRef(
                        observation_kind=CapabilityObservationKind.RUNTIME_PROBE,
                        locator="runtime:disposable-presentation-disabled",
                    ),
                ),
                root_cause="test environment disables disposable presentation creation",
            ),
            "editor_text_contract": _evidence(
                CapabilityObservationKind.UI_CONTRACT,
                "ui:editor-text-contract",
            ),
        },
    )

    with pytest.raises(
        DisposablePresentationEnvironmentBlocked,
        match="test environment disables disposable presentation creation",
    ):
        create_disposable_presentation(
            _APIClient(_Response(501, text="not implemented")),
            "token",
            readiness=readiness,
        )


def test_disposable_presentation_rejects_manually_forged_readiness_result():
    forged = ReadinessResult(
        status="blocked",
        missing_capabilities=("disposable_presentation",),
        symptoms=("HTTP 501 for disposable_presentation",),
        reason="forged",
        allowed_by_profile=False,
        root_cause="trust me",
        evidence_refs=("runtime:runtime:disposable-presentation-disabled",),
        capability_root_causes=(("disposable_presentation", "trust me"),),
    )

    with pytest.raises(AssertionError, match="HTTP status является symptom"):
        create_disposable_presentation(
            _APIClient(_Response(501, text="not implemented")),
            "token",
            readiness=forged,
        )


def test_http_capability_evidence_cannot_claim_environment_root_cause():
    with pytest.raises(ValueError, match="non-HTTP"):
        CapabilityEvidence(
            available=False,
            observation_kind=CapabilityObservationKind.HTTP_RESPONSE,
            evidence_refs=(
                EvidenceRef(
                    observation_kind=CapabilityObservationKind.HTTP_RESPONSE,
                    locator="POST /api/rest_presentation",
                ),
            ),
            http_status=501,
            root_cause="trust me",
        )


def _run_text_blocks_fixture_pytest(tmp_path: Path, cleanup_status: int) -> subprocess.CompletedProcess[str]:
    test_file = tmp_path / f"test_last_cleanup_{cleanup_status}.py"
    test_file.write_text(
        textwrap.dedent(
            f"""
            import pytest

            from tests.ui.test_editor_text_blocks import editor_text_blocks_presentation


            class Response:
                def __init__(self, status_code, payload=None):
                    self.status_code = status_code
                    self.text = "cleanup response"
                    self._payload = payload or {{}}

                def json(self):
                    return self._payload


            class APIClient:
                def post(self, *_args, **_kwargs):
                    return Response(200, {{"presentation_id": 42}})

                def delete(self, *_args, **_kwargs):
                    return Response({cleanup_status})


            @pytest.fixture
            def api_client():
                return APIClient()


            @pytest.fixture
            def auth_token():
                return "token"


            def test_product_observation_is_preserved(editor_text_blocks_presentation):
                assert editor_text_blocks_presentation == 42
                print("PRODUCT_OBSERVATION=passed")
            """
        ),
        encoding="utf-8",
    )
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "no:allure_pytest",
            "-q",
            "-s",
            f"--junitxml={tmp_path / 'cleanup-result.xml'}",
            str(test_file),
        ],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )


def test_text_blocks_fixture_cleanup_failure_fails_last_test_run(tmp_path):
    completed = _run_text_blocks_fixture_pytest(tmp_path, cleanup_status=500)
    output = completed.stdout + completed.stderr

    assert completed.returncode == 1, output
    assert "PRODUCT_OBSERVATION=passed" in output
    assert "cleanup failed" in output
    cases = ElementTree.parse(tmp_path / "cleanup-result.xml").findall(".//testcase")
    assert cases
    assert all(case.get("name") == "test_product_observation_is_preserved" for case in cases)
    assert sum(len(case.findall("error")) for case in cases) == 1
    assert not any(case.find("failure") is not None or case.find("skipped") is not None for case in cases)


@pytest.mark.parametrize("cleanup_status", [200, 404])
def test_text_blocks_fixture_idempotent_cleanup_keeps_run_green(tmp_path, cleanup_status):
    completed = _run_text_blocks_fixture_pytest(tmp_path, cleanup_status=cleanup_status)
    output = completed.stdout + completed.stderr

    assert completed.returncode == 0, output
    assert "PRODUCT_OBSERVATION=passed" in output
    assert "1 passed" in output



@pytest.mark.parametrize(
    ("status_code", "expected_status"),
    [(200, "success"), (404, "already_absent"), (410, "already_absent"), (422, "already_absent")],
)
def test_delete_presentation_returns_idempotent_cleanup_result(status_code, expected_status):
    result = delete_presentation(
        _APIClient(_Response(status_code)),
        "token",
        42,
        owner="profile:text-blocks",
        timeout_seconds=10,
    )

    assert result.status == expected_status
    assert result.owner == "profile:text-blocks"


def test_delete_presentation_returns_cleanup_debt_without_overwriting_product_result():
    result = delete_presentation(
        _APIClient(_Response(500, text="server error")),
        "token",
        42,
        owner="profile:text-blocks",
        timeout_seconds=10,
        raise_on_failure=False,
    )

    decision = evaluate_cleanup_continuation(result, product_observation="failed")
    assert result.status == "failed"
    assert decision.product_observation == "failed"
    assert decision.mutating_continuation_allowed is False


def test_delete_presentation_fails_closed_when_fixture_ignores_result():
    with pytest.raises(CleanupFailure, match="cleanup failed"):
        delete_presentation(
            _APIClient(_Response(500, text="server error")),
            "token",
            42,
            owner="editor-content-fixture",
            timeout_seconds=10,
        )


@pytest.mark.parametrize(
    ("client", "timeout_seconds", "expected_status"),
    [
        (_APIClient(_Response(500, text="server error")), 10, "failed"),
        (_HangingDeleteAPIClient(_Response(200)), 0.05, "timed_out"),
        (_InterruptingDeleteAPIClient(_Response(200)), 10, "interrupted"),
    ],
)
def test_shared_cleanup_gate_records_debt_before_returning_cleanup_result(
    isolated_disposable_cleanup_gate,
    client,
    timeout_seconds,
    expected_status,
):
    cleanup = delete_presentation(
        client,
        "token",
        42,
        timeout_seconds=timeout_seconds,
        raise_on_failure=False,
    )

    assert cleanup.status == expected_status
    blocked_creation = _APIClient(_Response(200, payload={"presentation_id": 43}))
    with pytest.raises(CleanupContinuationBlocked, match="editor-content"):
        create_disposable_presentation(blocked_creation, "token")
    assert blocked_creation.post_calls == 0


def test_shared_cleanup_gate_is_cleared_only_by_successful_cleanup(
    isolated_disposable_cleanup_gate,
):
    delete_presentation(
        _APIClient(_Response(500, text="server error")),
        "token",
        42,
        raise_on_failure=False,
    )

    successful_cleanup = delete_presentation(_APIClient(_Response(200)), "token", 42)
    created = create_disposable_presentation(
        _APIClient(_Response(200, payload={"presentation_id": 43})),
        "token",
    )

    assert successful_cleanup.status == "success"
    assert created == 43


@pytest.mark.parametrize("status_code", [200, 404])
def test_shared_cleanup_debt_blocks_set_json_after_other_presentation_cleanup(
    isolated_disposable_cleanup_gate,
    status_code,
):
    delete_presentation(
        _APIClient(_Response(500, text="server error")),
        "token",
        42,
        raise_on_failure=False,
    )
    delete_presentation(_APIClient(_Response(status_code)), "token", 43)
    blocked_set = _APIClient(_Response(200))

    with pytest.raises(CleanupContinuationBlocked, match="42"):
        set_presentation_json(blocked_set, "token", 43, {"slides": []})

    assert blocked_set.post_calls == 0


def test_presentation_cleanup_readback_requires_absent_active_and_present_trash():
    api = _DashboardInventoryClient(
        active_ids=[42],
        trash_ids=[],
    )

    with pytest.raises(AssertionError, match="всё ещё находится среди активных"):
        assert_presentation_moved_to_trash(api, "token", 42)

    api = _DashboardInventoryClient(active_ids=[], trash_ids=[])
    with pytest.raises(AssertionError, match="ровно одно вхождение"):
        assert_presentation_moved_to_trash(api, "token", 42)


def test_presentation_cleanup_readback_accepts_exact_task_id_in_trash():
    api = _DashboardInventoryClient(active_ids=[7], trash_ids=[42, 9])

    projection = assert_presentation_moved_to_trash(api, "token", 42)

    assert projection == {"active": (7,), "trash": (42, 9)}


def test_editor_helpers_do_not_bypass_profiles_or_retry_product_assertions():
    helper_source = (REPO_ROOT / "tests/ui/editor_content_helpers.py").read_text(encoding="utf-8")
    text_source = (REPO_ROOT / "tests/ui/test_editor_text_blocks.py").read_text(encoding="utf-8")
    assert "pytest.skip" not in helper_source
    assert "CleanupContinuationGate" not in text_source
    assert "reset_disposable_presentation_cleanup_gate_for_isolated_test" in helper_source

    tree = ast.parse(text_source)
    fixture = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "editor_text_blocks_presentation"
    )
    fixture_source = ast.get_source_segment(text_source, fixture) or ""
    assert "raise_on_failure=False" not in fixture_source

    guarded_functions = {"_create_text_block", "_click_toolbar_button"}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in guarded_functions:
            assert not any(isinstance(child, ast.For) for child in ast.walk(node)), node.name


def test_curve_runtime_node_keeps_independent_persistence_and_cleanup_oracles():
    source = (REPO_ROOT / "tests/ui/test_editor_selection_font_curve.py").read_text(
        encoding="utf-8"
    )
    tree = ast.parse(source)
    fixture = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "editor_interaction_presentation"
    )
    curve = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "test_unclosed_curve_has_two_dimensional_resize_and_persists"
    )
    fixture_source = ast.get_source_segment(source, fixture) or ""
    curve_source = ast.get_source_segment(source, curve) or ""

    assert "assert_presentation_moved_to_trash" in fixture_source
    assert "to_have_count(1)" in curve_source
    assert "handle_count == 8" in curve_source
    assert "after[\"width\"] > before[\"width\"]" in curve_source
    assert "unexpected_mutations" in curve_source
    assert "len(expected_mutations) != 1" in curve_source
    assert "presentation_set_request_response_status" in curve_source
    assert "response_status != 200" in curve_source
    assert "document.elementFromPoint" in curve_source
    assert "install_curve_resize_event_capture" in curve_source
    assert "cleanup_curve_resize_event_capture" in curve_source
    assert "curve-before-resize" in curve_source
    assert "curve-after-resize" in curve_source
    assert "curve-resize-diagnostic" in curve_source
    assert "except PlaywrightTimeoutError" in curve_source
    assert "except CurvePersistenceMismatch" in curve_source
    assert "classify_curve_persistence_failure" in curve_source
    assert "classify_curve_resize_outcome" in curve_source
    assert 'observed_outcome == "OBSERVED_GREEN"' in curve_source
    assert "authed_page.reload" in curve_source
    assert "second_persisted = get_presentation_json" in curve_source
    assert "reloaded_geometry != persisted_geometry" in curve_source
    assert ".first" not in curve_source
    assert ".nth(" not in curve_source
