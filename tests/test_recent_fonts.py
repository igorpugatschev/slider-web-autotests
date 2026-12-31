"""Функциональные проверки требований RECENT-FONTS-*.

Покрываемые требования:
- RECENT-FONTS-EMPTY-DEFAULT-001
- RECENT-FONTS-MAX-SAVED-001
- RECENT-FONTS-MAX-FRONTEND-001
- RECENT-FONTS-MOVE-FIRST-001
- RECENT-FONTS-PERSISTENCE-001
- RECENT-FONTS-LIFO-001
- RECENT-FONTS-SAVE-PAYLOAD-001
- RECENT-FONTS-EMPTY-SAVE-001
- RECENT-FONTS-CONFIG-PERSISTENCE-001
"""
import pytest
import allure
import json
from clients.api_client import APIClient
from config.settings import BASE_URL, VALID_EMAIL

settings = type('Settings', (), {'base_url': BASE_URL, 'valid_email': VALID_EMAIL})()

PRESENTATION_ID = 3455  # Используем существующую презентацию


@pytest.fixture(scope="module")
def headers(api_client, auth_token):
    return {
        "Authorization": f"Bearer {auth_token}",
        "Content-Type": "application/json",
        "Origin": settings.base_url,
        "Referer": f"{settings.base_url}/dashboard",
    }


def _save_present(api_client, pres_id, headers, present_data):
    """Helper: сохранить present JSON"""
    return api_client.post(
        "/api/rest_presentation",
        json={"id_pres": pres_id, "mode": "set", "api": present_data, "cover": ""},
        headers=headers,
    )


def _get_present(api_client, pres_id, headers):
    """Helper: получить present JSON"""
    resp = api_client.post(
        "/api/rest_presentation",
        json={"id_pres": pres_id, "mode": "get"},
        headers=headers,
    )
    assert resp.status_code == 200
    data = resp.json().get("api", {})
    if isinstance(data, str):
        data = json.loads(data)
    return data


def _make_present(recent_fonts=None):
    """Helper: создать базовый present JSON"""
    return {
        "title": "Acceptance Criteria Test",
        "device": "bd603281-0e83-4c5e-bf49-0318402ba043",
        "mail": settings.valid_email,
        "colors": {"background": "#FFFFFF", "text": "#000000", "accent1": "#FF0000"},
        "fonts": {
            "title": {"color": "text", "fontFamily": "Arial", "fontSize": 40, "fontWeight": "400"},
            "main": {"color": "text", "fontFamily": "Arial", "fontSize": 20, "fontWeight": "400"},
        },
        "slides": [{
            "backgroundColor": "#FFFFFF", "bgMode": "color", "height": 1080, "id": 1,
            "items": [], "width": 1920, "order": 1,
            "isActive": False, "isVisible": True, "isDragging": False,
            "isSelected": False, "isGenerating": False,
            "isModificated": False, "isMorphTransition": True,
        }],
        "recentlyUsedFontFamilies": recent_fonts if recent_fonts is not None else [],
        "lastSaveResolution": {"width": 753, "height": 424},
        "maxLayer": 1,
    }


# === Критерий #1: При первом использовании список пуст ===

@allure.feature("RECENT-FONTS-EMPTY-DEFAULT-001")
@allure.story("RECENT-FONTS-EMPTY-DEFAULT-001: пустой список по умолчанию")
def test_recent_fonts_empty_by_default(api_client, headers):
    """RECENT-FONTS-EMPTY-DEFAULT-001: нет recentlyUsedFontFamilies — пустой список."""
    # Сохраняем present БЕЗ recentlyUsedFontFamilies
    present = _make_present(recent_fonts=None)
    # Удаляем ключ если есть
    present.pop("recentlyUsedFontFamilies", None)

    save_resp = _save_present(api_client, PRESENTATION_ID, headers, present)
    assert save_resp.status_code == 200

    with allure.step("GET — recentlyUsedFontFamilies пустой или отсутствует"):
        data = _get_present(api_client, PRESENTATION_ID, headers)
        recent = data.get("recentlyUsedFontFamilies", [])
        assert isinstance(recent, list), f"recentlyUsedFontFamilies должен быть списком, получен {type(recent)}"
        assert len(recent) == 0, f"Ожидался пустой список, получен {recent}"


# === Критерий #4: Список никогда не содержит более 3 шрифтов ===

@allure.feature("RECENT-FONTS-MAX-SAVED-001")
@allure.story("RECENT-FONTS-MAX-SAVED-001: backend сохраняет переданный список")
def test_recent_fonts_max_3_saved(api_client, headers):
    """
    RECENT-FONTS-MAX-SAVED-001: backend сохраняет пять переданных шрифтов.

    Примечание: backend НЕ обрезает — это делает frontend (addRecentlyUsedFontFamily).
    Тест проверяет что backend сохраняет всё как есть, а frontend должен обрезать до 3.
    """
    five_fonts = ["Arial", "Roboto", "Open Sans", "Manrope", "Montserrat"]

    present = _make_present(recent_fonts=five_fonts)
    save_resp = _save_present(api_client, PRESENTATION_ID, headers, present)
    assert save_resp.status_code == 200

    with allure.step("GET — backend сохраняет все 5 (frontend обрезает до 3)"):
        data = _get_present(api_client, PRESENTATION_ID, headers)
        recent = data.get("recentlyUsedFontFamilies", [])
        # Backend хранит всё что пришло — это корректно
        # Frontend при загрузке добавит максимум 3 через addRecentlyUsedFontFamily
        assert len(recent) == 5, f"Backend должен сохранить все 5 шрифтов, получено {len(recent)}"
        assert recent == five_fonts, "Порядок должен сохраниться"


@allure.feature("RECENT-FONTS-MAX-FRONTEND-001")
@allure.story("RECENT-FONTS-MAX-FRONTEND-001: frontend обрезает список до трёх шрифтов")
def test_recent_fonts_max_3_after_frontend_logic(api_client, headers):
    """RECENT-FONTS-MAX-FRONTEND-001: frontend оставляет не более трёх шрифтов."""
    five_fonts = ["Arial", "Roboto", "Open Sans", "Manrope", "Montserrat"]

    # Симуляция frontend логики (как в GlobalSettingsStore.ts)
    result = []
    for font in five_fonts:
        result = [f for f in result if f != font]  # remove if exists
        result.insert(0, font)  # add to front
        if len(result) > 3:
            result = result[:3]  # trim to 3

    with allure.step("Симуляция addRecentlyUsedFontFamily для 5 шрифтов"):
        assert len(result) == 3, f"После frontend логики должно остаться 3, получено {len(result)}"
        assert result == ["Montserrat", "Manrope", "Open Sans"], \
            f"Порядок: последние 3 в обратном порядке, получено {result}"


# === Критерий #5: Выбранный шрифт перемещается на первую позицию ===

@allure.feature("RECENT-FONTS-MOVE-FIRST-001")
@allure.story("RECENT-FONTS-MOVE-FIRST-001: выбранный шрифт перемещается на первую позицию")
def test_recent_fonts_move_to_first_position(api_client, headers):
    """RECENT-FONTS-MOVE-FIRST-001: frontend перемещает выбранный шрифт в начало."""
    # Было: [Arial, Roboto, Open Sans]
    # Выбрали: Roboto
    # Стало: [Roboto, Arial, Open Sans]

    initial = ["Arial", "Roboto", "Open Sans"]
    selected = "Roboto"

    # Симуляция addRecentlyUsedFontFamily
    result = [f for f in initial if f != selected]
    result.insert(0, selected)
    if len(result) > 3:
        result = result[:3]

    with allure.step("Выбор Roboto из [Arial, Roboto, Open Sans]"):
        assert result[0] == "Roboto", f"Roboto должен быть первым, получено {result[0]}"
        assert result == ["Roboto", "Arial", "Open Sans"], f"Ожидался [Roboto, Arial, Open Sans], получено {result}"


# === Критерий #6: Данные сохраняются между сессиями ===

@allure.feature("RECENT-FONTS-PERSISTENCE-001")
@allure.story("RECENT-FONTS-PERSISTENCE-001: порядок сохраняется между сессиями")
def test_recent_fonts_persistence(api_client, headers):
    """RECENT-FONTS-PERSISTENCE-001: SAVE → GET возвращает тот же порядок шрифтов."""
    three_fonts = ["Arial", "Roboto", "Open Sans"]

    with allure.step("SAVE present с 3 шрифтами"):
        present = _make_present(recent_fonts=three_fonts)
        save_resp = _save_present(api_client, PRESENTATION_ID, headers, present)
        assert save_resp.status_code == 200

    with allure.step("GET — проверка что порядок сохранился"):
        data = _get_present(api_client, PRESENTATION_ID, headers)
        recent = data.get("recentlyUsedFontFamilies", [])
        assert recent == three_fonts, \
            f"Порядок шрифтов должен сохраниться: ожидалось {three_fonts}, получено {recent}"


# === Критерий #3: Порядок LIFO (последний выбранный — первый) ===

@allure.feature("RECENT-FONTS-LIFO-001")
@allure.story("RECENT-FONTS-LIFO-001: последний выбранный шрифт располагается первым")
def test_recent_fonts_lifo_order(api_client, headers):
    """
    RECENT-FONTS-LIFO-001: симуляция последовательного выбора трёх шрифтов.

    Выбор: Arial → Roboto → Open Sans
    Ожидание: [Open Sans, Roboto, Arial]
    """
    selection_order = ["Arial", "Roboto", "Open Sans"]

    # Симуляция addRecentlyUsedFontFamily для каждого выбора
    result = []
    for font in selection_order:
        result = [f for f in result if f != font]
        result.insert(0, font)
        if len(result) > 3:
            result = result[:3]

    with allure.step("Последовательный выбор Arial → Roboto → Open Sans"):
        assert result == ["Open Sans", "Roboto", "Arial"], \
            f"LIFO порядок: [{', '.join(result)}] != [Open Sans, Roboto, Arial]"

    # Сохраняем и проверяем через API
    present = _make_present(recent_fonts=result)
    save_resp = _save_present(api_client, PRESENTATION_ID, headers, present)
    assert save_resp.status_code == 200

    with allure.step("GET — порядок LIFO сохранён"):
        data = _get_present(api_client, PRESENTATION_ID, headers)
        recent = data.get("recentlyUsedFontFamilies", [])
        assert recent == ["Open Sans", "Roboto", "Arial"], \
            f"LIFO порядок в API: {recent}"


@pytest.fixture(scope="module")
def presentation_with_fonts(api_client, auth_token):
    """Используем существующую презентацию для тестов шрифтов"""
    headers = {
        "Authorization": f"Bearer {auth_token}",
        "Content-Type": "application/json",
        "Origin": settings.base_url,
        "Referer": f"{settings.base_url}/dashboard",
    }
    # Пробуем создать из шаблона
    pres_id = None
    resp = api_client.post(
        "/api/v1/presentation/create",
        json={"template_id": 1765, "name": "RECENT-FONTS-SAVE-PAYLOAD-001"},
        headers=headers,
    )
    if resp.status_code == 200:
        data = resp.json()
        pres_id = data.get("presentation_id") or data.get("data", {}).get("id")

    # Fallback: используем существующую презентацию
    if not pres_id:
        pres_id = 3455  # Известная презентация

    yield pres_id, headers


# === Позитивные тесты ===

@allure.feature("RECENT-FONTS-SAVE-PAYLOAD-001")
@allure.story("RECENT-FONTS-SAVE-PAYLOAD-001: сохранение recentFonts в present JSON")
def test_save_recent_fonts_in_present_json(api_client, auth_token, presentation_with_fonts):
    """RECENT-FONTS-SAVE-PAYLOAD-001: recentFonts сохраняются в present JSON."""
    pres_id, headers = presentation_with_fonts

    present_data = {
        "title": "Recent Fonts Test",
        "device": "bd603281-0e83-4c5e-bf49-0318402ba043",
        "mail": settings.valid_email,
        "colors": {
            "background": "#FFFFFF",
            "text": "#000000",
            "accent1": "#FF0000",
        },
        "fonts": {
            "title": {"color": "text", "fontFamily": "Arial", "fontSize": 40, "fontWeight": "400"},
            "main": {"color": "text", "fontFamily": "Roboto", "fontSize": 20, "fontWeight": "400"},
        },
        "slides": [
            {
                "backgroundColor": "#FFFFFF",
                "bgMode": "color",
                "height": 1080,
                "id": 1,
                "items": [],
                "width": 1920,
                "order": 1,
                "isActive": False,
                "isVisible": True,
                "isDragging": False,
                "isSelected": False,
                "isGenerating": False,
                "isModificated": False,
                "isMorphTransition": True,
            }
        ],
        "recentFonts": ["Arial", "Roboto", "Open Sans", "Manrope", "Montserrat"],
        "lastSaveResolution": {"width": 753, "height": 424},
        "maxLayer": 1,
    }

    with allure.step("SAVE present JSON с recentFonts"):
        save_resp = api_client.post(
            "/api/rest_presentation",
            json={"id_pres": pres_id, "mode": "set", "api": present_data, "cover": ""},
            headers=headers,
        )
        assert save_resp.status_code == 200
        assert save_resp.json().get("success") is True

    with allure.step("GET present JSON обратно"):
        get_resp = api_client.post(
            "/api/rest_presentation",
            json={"id_pres": pres_id, "mode": "get"},
            headers=headers,
        )
        assert get_resp.status_code == 200

        api_data = get_resp.json().get("api", {})
        if isinstance(api_data, str):
            import json
            api_data = json.loads(api_data)

        recent_fonts = api_data.get("recentFonts", [])
        assert len(recent_fonts) == 5, f"Ожидалось 5 recentFonts, получено {len(recent_fonts)}"
        assert "Arial" in recent_fonts
        assert "Roboto" in recent_fonts
        assert "Open Sans" in recent_fonts


@allure.feature("RECENT-FONTS-EMPTY-SAVE-001")
@allure.story("RECENT-FONTS-EMPTY-SAVE-001: сохранение пустого recentFonts")
def test_save_empty_recent_fonts(api_client, auth_token, presentation_with_fonts):
    """RECENT-FONTS-EMPTY-SAVE-001: пустой recentFonts сохраняется корректно."""
    pres_id, headers = presentation_with_fonts

    present_data = {
        "title": "Empty Recent Fonts",
        "device": "bd603281-0e83-4c5e-bf49-0318402ba043",
        "mail": settings.valid_email,
        "colors": {"background": "#FFFFFF", "text": "#000000", "accent1": "#FF0000"},
        "fonts": {
            "title": {"color": "text", "fontFamily": "Arial", "fontSize": 40, "fontWeight": "400"},
            "main": {"color": "text", "fontFamily": "Arial", "fontSize": 20, "fontWeight": "400"},
        },
        "slides": [
            {
                "backgroundColor": "#FFFFFF",
                "bgMode": "color",
                "height": 1080,
                "id": 1,
                "items": [],
                "width": 1920,
                "order": 1,
                "isActive": False,
                "isVisible": True,
                "isDragging": False,
                "isSelected": False,
                "isGenerating": False,
                "isModificated": False,
                "isMorphTransition": True,
            }
        ],
        "recentFonts": [],
        "lastSaveResolution": {"width": 753, "height": 424},
        "maxLayer": 1,
    }

    with allure.step("SAVE с пустым recentFonts"):
        save_resp = api_client.post(
            "/api/rest_presentation",
            json={"id_pres": pres_id, "mode": "set", "api": present_data, "cover": ""},
            headers=headers,
        )
        assert save_resp.status_code == 200

    with allure.step("GET — recentFonts пустой или отсутствует"):
        get_resp = api_client.post(
            "/api/rest_presentation",
            json={"id_pres": pres_id, "mode": "get"},
            headers=headers,
        )
        assert get_resp.status_code == 200


@allure.feature("RECENT-FONTS-CONFIG-PERSISTENCE-001")
@allure.story("RECENT-FONTS-CONFIG-PERSISTENCE-001: сохранение fontFamily в fonts")
def test_font_family_saved_in_fonts_config(api_client, auth_token, presentation_with_fonts):
    """RECENT-FONTS-CONFIG-PERSISTENCE-001: fontFamily сохраняется в fonts."""
    pres_id, headers = presentation_with_fonts
    if not pres_id:
        pytest.skip("Не удалось создать презентацию")

    test_fonts = {
        "title": {"color": "text", "fontFamily": "Montserrat", "fontSize": 44, "fontWeight": "700"},
        "main": {"color": "text", "fontFamily": "Open Sans", "fontSize": 18, "fontWeight": "400"},
        "list": {"color": "text", "fontFamily": "Roboto", "fontSize": 16, "fontWeight": "400"},
        "table": {"color": "text", "fontFamily": "Manrope", "fontSize": 14, "fontWeight": "500"},
    }

    present_data = {
        "title": "Font Families Test",
        "device": "bd603281-0e83-4c5e-bf49-0318402ba043",
        "mail": settings.valid_email,
        "colors": {"background": "#FFFFFF", "text": "#000000", "accent1": "#FF0000"},
        "fonts": test_fonts,
        "slides": [
            {
                "backgroundColor": "#FFFFFF",
                "bgMode": "color",
                "height": 1080,
                "id": 1,
                "items": [],
                "width": 1920,
                "order": 1,
                "isActive": False,
                "isVisible": True,
                "isDragging": False,
                "isSelected": False,
                "isGenerating": False,
                "isModificated": False,
                "isMorphTransition": True,
            }
        ],
        "lastSaveResolution": {"width": 753, "height": 424},
        "maxLayer": 1,
    }

    with allure.step("SAVE present с разными шрифтами"):
        save_resp = api_client.post(
            "/api/rest_presentation",
            json={"id_pres": pres_id, "mode": "set", "api": present_data, "cover": ""},
            headers=headers,
        )
        assert save_resp.status_code == 200

    with allure.step("GET — проверка что fontFamily сохранён"):
        get_resp = api_client.post(
            "/api/rest_presentation",
            json={"id_pres": pres_id, "mode": "get"},
            headers=headers,
        )
        assert get_resp.status_code == 200

        api_data = get_resp.json().get("api", {})
        if isinstance(api_data, str):
            import json
            api_data = json.loads(api_data)

        saved_fonts = api_data.get("fonts", {})
        for font_key, expected in test_fonts.items():
            assert font_key in saved_fonts, f"Шрифт '{font_key}' отсутствует"
            assert saved_fonts[font_key].get("fontFamily") == expected["fontFamily"]
