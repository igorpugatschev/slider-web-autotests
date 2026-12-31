"""Первый экран загрузчика: тема и доступность до запуска приложения."""
import pytest
from playwright.sync_api import expect

BUNDLE = "**/frontend/editor-static/assets/index.js*"
EXPECTED_BG = {"light": "rgb(242, 243, 245)", "dark": "rgb(26, 26, 27)"}


@pytest.mark.parametrize('theme', ['light','dark'])
def test_initial_loader_precedes_application_bundle(content_authed_page, ui_base_url, theme):
    page = content_authed_page
    page.add_init_script(f"localStorage.setItem('theme', '{theme}')")
    intercepted = []

    def freeze_bundle(route):
        intercepted.append(route.request.url)
        route.fulfill(status=200, content_type='application/javascript',
                      body='/* bundle paused */')

    page.route(BUNDLE, freeze_bundle)
    try:
        page.goto(ui_base_url+'/dashboard/edit_pres?presentation_id=0',wait_until='domcontentloaded')
        loader=page.locator('#initial-loader')
        expect(loader).to_be_visible()
        expect(loader).to_have_attribute('aria-live','polite')
        expect(loader).to_have_attribute('aria-busy','true')
        expect(page.locator('html')).to_have_attribute('data-theme',theme)
        # Тема до first paint: фон оверлея и colorScheme из inline index.html,
        # а не только атрибут data-theme.
        assert loader.evaluate("n=>getComputedStyle(n).backgroundColor") == EXPECTED_BG[theme]
        expect(page.locator('html')).to_have_css('color-scheme', theme)
        assert loader.bounding_box()['width'] >= page.viewport_size['width']-1
        assert loader.bounding_box()['height'] >= page.viewport_size['height']-1
        assert intercepted, 'Маршрут бандла не перехвачен: PASS может быть ложным'
    finally:
        page.unroute(BUNDLE)
