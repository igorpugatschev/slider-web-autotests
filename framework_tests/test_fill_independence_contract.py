"""Проверка чувствительности наблюдений 29496 на локальном холсте."""

import pytest

from tests.ui.fill_independence_helpers import (
    assert_invisible, assert_properties, check_gradient, check_panel_history,
    move_and_resize, open_panel, set_effects,
)


def test_fill_observations_distinguish_border_and_background(browser):
    with browser.new_context() as context:
        page = context.new_page()
        page.set_content("""
        <div class="dropdown-side-menu">
          <div title="Толщина"><input value="2"></div>
          <button>Мягкая</button>
          <div title="Прозрачность"><button class="slider-track">Общая</button></div>
          <div title="Заливка"><button class="color_bubble_big">Заливка</button></div>
          <div title="Граница"><button>Градиент</button></div>
        </div>
        <button aria-label="Без цвета" onclick="fill='transparent'">Нет</button>
        <button onclick="fill='accent2'">Undo action</button>
        <button onclick="fill='transparent'">Redo action</button>
        <button id="border">Контур</button>
        <div id="palette"><button class="slider-track">Граница</button><button>Градиент</button></div>
        <div id="shape" style="position:absolute;top:300px;width:80px;height:60px;left:80px"></div>
        <div id="resizer" class="resize_bottom_right" style="position:absolute;top:360px;left:160px">+</div>
        <script>
          let fill='accent2', clicks=[], drags=[];
          document.onclick=e=>clicks.push(e.target.textContent);
          document.onmousedown=e=>drags.push(e.target.id);
        </script>""")
        node = page.locator("#shape")
        rect = node.bounding_box()
        assert_invisible(page, rect)
        node.evaluate("el=>el.style.outline='1px solid black'")
        with pytest.raises(AssertionError):
            assert_invisible(page, rect)
        move_and_resize(page, node)
        assert page.evaluate("drags") == ["shape", "resizer"]
        panel = open_panel(page, 2)
        set_effects(page, page.locator("#border"), page.locator("#palette"), panel)
        assert page.evaluate("clicks.slice(-4)") == ["Контур", "Граница", "Мягкая", "Общая"]

        def saved(step, condition):
            item = {"backgroundColor": page.evaluate("fill"), "stroke": {"width": 2},
                    "borderGradient": {"isGradient": page.evaluate("clicks.includes('Градиент')")}}
            assert condition(item), step
            return item

        check_panel_history(page, panel, saved, saved("start", lambda i: i["backgroundColor"] == "accent2"))
        page.evaluate("fill='accent1'")
        result = check_gradient(page, page.locator("#border"), page.locator("#palette"), None, lambda _, label: page.evaluate(
            "value=>fill=value", "transparent" if label == "Без цвета" else "accent1"
        ), saved, lambda _: None)
        with pytest.raises(AssertionError, match="stroke"):
            assert_properties(result, {**result, "stroke": {"width": 3}})
