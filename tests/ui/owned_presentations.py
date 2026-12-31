"""Владение одноразовыми презентациями одного UI-сценария."""
from __future__ import annotations

import json
from pathlib import Path
from models.dashboard import DashboardPresentationsResponse

from tests.ui.editor_content_helpers import create_disposable_presentation, delete_presentation, get_presentation_json
from tests.ui.editor_regression_helpers import presentation_is_absent
from utils.api_steps import authorized_post


class OwnedPresentationFactory:
    """Создание регистрирует только новый ID; очистка проверяет ID и отсутствие."""
    def __init__(self, api_client, auth_token, resources, journal: Path | None = None):
        self.api_client = api_client
        self.auth_token = auth_token
        self.resources = resources
        self.namespace = resources.namespace
        self.pending: dict[int, None] = {}
        self.uncertain_titles: set[str] = set()
        self.sequence = 0
        self.journal = journal

    def create(self):
        self.sequence += 1
        title = f"{self.namespace}-{self.sequence}"
        self.uncertain_titles.add(title)
        self._write_journal()
        # При обрыве ответа title остаётся в журнале; POST повторять нельзя.
        presentation_id = create_disposable_presentation(
            self.api_client, self.auth_token, title=title,
        )
        self.uncertain_titles.remove(title)
        self.resources.created("presentation", presentation_id)
        self.pending[presentation_id] = None
        self._write_journal()
        return presentation_id

    def duplicate(self, source_id: int):
        """Дублировать только в своём аккаунте, без повтора POST при обрыве."""
        response = authorized_post(self.api_client, "/api/v1/dashboard/presentation/duplicate",
                                   self.auth_token, json={"id_pres": source_id})
        assert response.status_code == 200, f"Копирование: HTTP {response.status_code}"
        payload = response.json()
        copy_id = (payload.get("data") or {}).get("id")
        assert payload.get("success") is True and type(copy_id) is int and copy_id > 0
        assert copy_id != source_id and copy_id not in self.pending, "Нет нового ID копии"
        self.resources.created("presentation", copy_id)
        self.pending[copy_id] = None
        self._write_journal()
        return copy_id

    def delete(self, presentation_id: int, *, owner=None):
        self.resources.require_owned("presentation", presentation_id)
        result = delete_presentation(self.api_client, self.auth_token, presentation_id,
                                     owner=owner or self.namespace)
        if not presentation_is_absent(self.api_client, self.auth_token, presentation_id):
            raise AssertionError("Очистка собственной презентации не подтверждена read-back")
        self.resources.ids.remove(("presentation", str(presentation_id)))
        self.pending.pop(presentation_id)
        self._write_journal()
        return result

    def cleanup_remaining(self):
        failures = []
        if self.uncertain_titles:
            try:
                self._reconcile_uncertain_creation()
            except Exception as error:
                failures.append(type(error).__name__)
        for presentation_id in list(self.pending):
            try:
                self.delete(presentation_id)
            except Exception as error:
                failures.append(type(error).__name__)
        if failures:
            raise AssertionError("Не очищены собственные презентации: " + ", ".join(failures))


    def _write_journal(self):
        if self.journal is None:
            return
        payload = {"namespace": self.namespace, "pending_ids": list(self.pending),
                   "uncertain_titles": sorted(self.uncertain_titles)}
        temporary = self.journal.with_suffix(".tmp")
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False)
        temporary.chmod(0o600)
        temporary.replace(self.journal)

    def _reconcile_uncertain_creation(self):
        page = 1
        seen_pages = set()
        matches = set()
        while True:
            if page in seen_pages:
                raise AssertionError("Повтор страницы при поиске созданного документа")
            seen_pages.add(page)
            response = self.api_client.get(
                "/api/v1/dashboard/presentation", headers={"Authorization": f"Bearer {self.auth_token}"},
                params={"page": page, "limit": 12, "title": "my"},
            )
            if response.status_code != 200:
                raise AssertionError("Не удалось выяснить результат создания презентации")
            payload = DashboardPresentationsResponse.model_validate(response.json())
            if (payload.pagination.current_page != page
                    or payload.pagination.has_next != (page < payload.pagination.total_pages)):
                raise AssertionError("Неверная страница при поиске созданного документа")
            for item in payload.data or []:
                if item.name not in self.uncertain_titles:
                    continue
                document = get_presentation_json(self.api_client, self.auth_token, item.id)
                if document.get("title") != item.name:
                    raise AssertionError("Имя документа не подтверждено независимым чтением")
                self.resources.created("presentation", item.id)
                self.pending[item.id] = None
                matches.add(item.name)
            if not payload.pagination.has_next:
                break
            page += 1
        self.uncertain_titles.difference_update(matches)
        self._write_journal()
        if self.uncertain_titles:
            raise AssertionError("Результат создания не подтверждён; сохранён журнал для восстановления")
