# tests/test_delete_presentation.py
import pytest
import allure
from clients.api_client import APIClient
from models.dashboard import SimpleSuccessResponse, DashboardPresentationsResponse
from typing import Set, Optional
from utils.api_steps import authorized_get, authorized_delete


def get_presentation_ids(api_client: APIClient, auth_token: str, title: str) -> Set[int]:
    """Вспомогательная функция для получения множества ID презентаций по фильтру (title)."""
    params = {"page": 1, "limit": 12, "title": title}  # Увеличиваем limit, чтобы захватить все
    response = authorized_get(api_client, "/api/v1/dashboard/presentation", auth_token, params=params)
    assert response.status_code == 200, f"Не удалось получить список презентаций (title={title})"

    data = DashboardPresentationsResponse(**response.json())
    return {item.id for item in data.data} if data.data else set()


@allure.feature("Presentation Management")
@allure.story("Delete a presentation and verify it moves to trash")
def test_delete_presentation_moves_to_trash(api_client, auth_token):
    """
    Сценарий удаления презентации:
    1. Получить ID всех презентаций на дашборде и в корзине.
    2. Выбрать презентацию для удаления (должна быть на дашборде и отсутствовать в корзине).
    3. Удалить выбранную презентацию.
    4. Убедиться, что она исчезла с дашборда и появилась в корзине.
    """

    # --- Шаг 1: Получить начальное состояние ---
    with allure.step("Получить начальные списки презентаций и корзины"):
        my_pres_ids_before = get_presentation_ids(api_client, auth_token, "my")
        trash_ids_before = get_presentation_ids(api_client, auth_token, "trash")

        allure.attach(str(my_pres_ids_before), name="ID на дашборде ДО", attachment_type=allure.attachment_type.TEXT)
        allure.attach(str(trash_ids_before), name="ID в корзине ДО", attachment_type=allure.attachment_type.TEXT)

    # --- Шаг 2: Выбрать презентацию для удаления ---
    with allure.step("Выбрать презентацию для удаления"):
        # Находим презентацию, которая есть на дашборде, но отсутствует в корзине
        candidate_ids = my_pres_ids_before - trash_ids_before
        if not candidate_ids:
            pytest.skip("Нет презентаций для удаления (все либо в корзине, либо дашборд пуст)")

        presentation_to_delete_id = candidate_ids.pop()
        allure.attach(str(presentation_to_delete_id), name="ID удаляемой презентации",
                      attachment_type=allure.attachment_type.TEXT)

    # --- Шаг 3: Удалить презентацию ---
    with allure.step(f"Удалить презентацию (ID={presentation_to_delete_id})"):
        headers = {"Authorization": f"Bearer {auth_token}"}
        delete_url = f"/api/v1/dashboard/presentation/{presentation_to_delete_id}"
        response_delete = authorized_delete(api_client, delete_url, auth_token)

        assert response_delete.status_code == 200, f"Удаление не удалось: {response_delete.text}"
        delete_resp = SimpleSuccessResponse(**response_delete.json())
        assert delete_resp.success is True, "Операция удаления вернула success=false"

    # --- Шаг 4: Проверить конечное состояние ---
    with allure.step("Проверить, что презентация переместилась в корзину"):
        my_pres_ids_after = get_presentation_ids(api_client, auth_token, "my")
        trash_ids_after = get_presentation_ids(api_client, auth_token, "trash")

        allure.attach(str(my_pres_ids_after), name="ID на дашборде ПОСЛЕ", attachment_type=allure.attachment_type.TEXT)
        allure.attach(str(trash_ids_after), name="ID в корзине ПОСЛЕ", attachment_type=allure.attachment_type.TEXT)

        # Проверки
        assert presentation_to_delete_id not in my_pres_ids_after, \
            f"Презентация (ID={presentation_to_delete_id}) всё ещё на дашборде после удаления"
        assert presentation_to_delete_id in trash_ids_after, \
            f"Презентация (ID={presentation_to_delete_id}) не найдена в корзине после удаления"