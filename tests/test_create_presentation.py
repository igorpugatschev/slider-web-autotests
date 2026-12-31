# tests/test_create_presentation.py
import json
import pytest
import allure
from clients.api_client import APIClient
from models.presentation import CreatePresentationResponse, PresentationDashboardItem
from utils.json_loader import load_json
from config.settings import DATA_DIR, BASE_URL
from typing import Set
from utils.api_steps import authorized_get, expect_status

# Список всех шаблонов
TEMPLATE_IDS = [1765, 1766, 1767, 1768, 1251]

# Сопоставление ID шаблона с файлом запроса
TEMPLATE_REQUEST_FILES = {
    1765: "create_from_template_1765.json",  # Lemon
    1766: "create_from_template_1766.json",  # Bright business
    1767: "create_from_template_1767.json",  # Business lemon
    1768: "create_from_template_1768.json",  # Prezi
    1251: "create_from_template_1251.json",  # Доп. шаблон
}


@pytest.mark.parametrize("template_id", TEMPLATE_IDS)
def test_create_presentation_from_template_prepared_json(api_client, auth_token, template_id):
    """
    Сценарий создания презентации для всех поддерживаемых шаблонов.
    """

    request_file = TEMPLATE_REQUEST_FILES[template_id]
    request_filepath = DATA_DIR / "presentation_requests" / request_file
    assert request_filepath.exists(), f"Файл запроса {request_file} не найден"

    # --- Шаг 1: Проверить доступность шаблона ---
    with allure.step(f"Проверить доступность шаблона (template_id={template_id})"):
        headers = {"Authorization": f"Bearer {auth_token}", "Content-Type": "application/json"}
        template_check_payload = {"id_pres": template_id, "mode": "get"}
        resp_check = api_client.post("/api/rest_presentation", json=template_check_payload, headers=headers)
        assert resp_check.status_code == 200, f"Шаблон {template_id} недоступен: {resp_check.text}"
        allure.attach(
            resp_check.text[:500] + "...",
            name=f"Фрагмент JSON шаблона {template_id}",
            attachment_type=allure.attachment_type.JSON
        )

    # --- Шаг 2: Получить список презентаций ДО ---
    with allure.step("Получить список презентаций ДО создания"):
        dashboard_headers = {"Authorization": f"Bearer {auth_token}"}
        params = {"page": 1, "limit": 12, "title": "my"}
        resp_before = authorized_get(api_client, "/api/v1/dashboard/presentation", auth_token, params=params)
        expect_status(resp_before, (200,))
        ids_before: Set[int] = {item["id"] for item in resp_before.json().get("data", [])}

    # --- Шаг 3: Создать презентацию ---
    with allure.step(f"Создать презентацию из готового JSON ({request_file})"):
        create_headers = {
            "Authorization": f"Bearer {auth_token}",
            "Content-Type": "application/json",
            "Referer": f"{BASE_URL}/dashboard/edit_pres?presentation_id={template_id}"
        }
        prepared_request_body = load_json(request_filepath)
        response_create = api_client.post("/api/rest_presentation", json=prepared_request_body, headers=create_headers)

    # --- Шаг 4: Проверить результат ---
    with allure.step("Проверить ответ и извлечь presentation_id"):
        assert response_create.status_code == 200, f"Ошибка создания: {response_create.text}"
        create_resp = CreatePresentationResponse(**response_create.json())
        assert create_resp.success is True
        new_presentation_id = create_resp.presentation_id
        allure.attach(str(new_presentation_id), name=f"Новый ID для шаблона {template_id}", attachment_type=allure.attachment_type.TEXT)

    # --- Шаг 5: Проверить появление на дашборде ---
    with allure.step("Убедиться, что новая презентация появилась в списке"):
        resp_after = authorized_get(api_client, "/api/v1/dashboard/presentation", auth_token, params=params)
        expect_status(resp_after, (200,))
        ids_after: Set[int] = {item["id"] for item in resp_after.json().get("data", [])}

        assert new_presentation_id in ids_after, f"Новая презентация (ID={new_presentation_id}) не найдена"
        assert new_presentation_id not in ids_before, f"ID={new_presentation_id} уже существовал ДО"

        # Валидация структуры
        for item in resp_after.json().get("data", []):
            if item["id"] == new_presentation_id:
                validated_item = PresentationDashboardItem(**item)
                assert validated_item.id == new_presentation_id
                break