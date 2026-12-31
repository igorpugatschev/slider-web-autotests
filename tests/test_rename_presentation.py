import pytest
import allure
import json
from clients.api_client import APIClient
from models.dashboard import DashboardPresentationsResponse
from typing import Dict, Any
from config.settings import BASE_URL
from utils.api_steps import authorized_get


def _truncate_title(title: str, max_length: int = 50) -> str:
    if len(title) <= max_length:
        return title
    return title[:max_length - 8] + "_trunc"


@allure.feature("Presentation Management")
@allure.story("Rename presentation via dashboard and editor")
def test_rename_presentation_dashboard_and_editor(api_client: APIClient, auth_token: str, tmp_path):
    headers = {"Authorization": f"Bearer {auth_token}"}
    response_json_path = tmp_path / "response.json"
    body_json_path = tmp_path / "body.json"

    # === Шаг 1: Получить список презентаций ===
    with allure.step("1. Получить список презентаций на дашборде"):
        resp = authorized_get(api_client, "/api/v1/dashboard/presentation", auth_token, params={"page": 1, "limit": 12, "title": "my"})
        assert resp.status_code == 200, f"Не удалось загрузить дашборд: {resp.text}"
        dashboard_resp = DashboardPresentationsResponse(**resp.json())
        assert dashboard_resp.success is True
        assert dashboard_resp.data and len(dashboard_resp.data) > 0, "Нет презентаций на дашборде"

        first_item = dashboard_resp.data[0]
        original_id = first_item.id
        original_name = first_item.name

        allure.attach(str(original_id), "ID выбранной презентации", allure.attachment_type.TEXT)
        allure.attach(original_name, "Оригинальное имя", allure.attachment_type.TEXT)

    # === Шаг 2: Переименовать через дашборд ===
    with allure.step("2. Переименовать презентацию на дашборде"):
        new_name_dashboard = _truncate_title(f"{original_name}_renamed_from_dashboard")
        payload = {"id_pres": original_id, "title": new_name_dashboard}
        rename_headers = {
            **headers,
            "Origin": BASE_URL,
            "Referer": f"{BASE_URL}/dashboard/presentations"
        }
        rename_resp = api_client.post(
            "/api/v1/presentation/rename",
            json=payload,
            headers=rename_headers
        )
        assert rename_resp.status_code == 200, f"Ошибка переименования (дашборд): {rename_resp.text}"
        assert rename_resp.json()["success"] is True

    # === Шаг 3: Получить JSON структуры презентации и сохранить в файл ===
    with allure.step("3. Получить JSON структуры презентации и сохранить response.json"):
        json_payload = {"id_pres": original_id, "mode": "get"}
        json_headers = {
            **headers,
            "Origin": BASE_URL,
            "Referer": f"{BASE_URL}/dashboard/edit_pres?presentation_id={original_id}"
        }
        json_resp = api_client.post(
            "/api/rest_presentation",
            json=json_payload,
            headers=json_headers
        )
        assert json_resp.status_code == 200, f"Не удалось загрузить JSON презентации: {json_resp.text}"

        with open(response_json_path, "w", encoding="utf-8") as f:
            json.dump(json_resp.json(), f, ensure_ascii=False, indent=2)

        presentation_json: Dict[str, Any] = json_resp.json()
        assert "api" in presentation_json
        assert "title" in presentation_json["api"]
        assert presentation_json["api"]["title"] == new_name_dashboard

    # === Шаг 4: Подготовить и отправить тело запроса из файла ===
    with allure.step("4. Создать body.json на основе response.json и переименовать в редакторе"):
        with open(response_json_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        data.pop("presentation_id", None)
        data.pop("success", None)
        data["id_pres"] = original_id
        data["mode"] = "set"
        data["cover"] = ""

        new_name_editor = _truncate_title(f"{original_name}_renamed_from_editor")
        data["api"]["title"] = new_name_editor

        with open(body_json_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        editor_headers = {
            **headers,
            "Origin": BASE_URL,
            "Referer": f"{BASE_URL}/dashboard/edit_pres?presentation_id={original_id}"
        }
        with open(body_json_path, "rb") as f:
            update_resp = api_client.post(
                "/api/rest_presentation",
                content=f.read(),
                headers={**editor_headers, "Content-Type": "application/json"}
            )

        assert update_resp.status_code == 200, f"Ошибка сохранения в редакторе: {update_resp.text}"
        update_data = update_resp.json()
        assert update_data["success"] is True, f"Сервер отклонил сохранение: {update_resp.text}"
        assert update_data["presentation_id"] == original_id

    # === Шаг 5: Проверить имя на дашборде ===
    with allure.step("5. Убедиться, что имя на дашборде соответствует новому из редактора"):
        resp_final = authorized_get(api_client, "/api/v1/dashboard/presentation", auth_token, params={"page": 1, "limit": 12, "title": "my"})
        assert resp_final.status_code == 200, f"Не удалось перезагрузить дашборд: {resp_final.text}"
        final_dashboard = DashboardPresentationsResponse(**resp_final.json())
        assert final_dashboard.success is True

        found = False
        for item in final_dashboard.data or []:
            if item.id == original_id:
                assert item.name == new_name_editor, \
                    f"Ожидалось имя '{new_name_editor}' на дашборде, получено: {item.name}"
                found = True
                break

        assert found, f"Презентация с ID={original_id} не найдена на дашборде после переименования"

    allure.attach(new_name_editor, "Итоговое имя презентации", allure.attachment_type.TEXT)
