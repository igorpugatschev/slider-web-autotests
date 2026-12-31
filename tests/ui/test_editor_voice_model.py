"""Голосовой курсор: штатный ввод, загрузка, фон, восстановление и повторный вход."""
import base64
import hashlib
import os
import sys
import time
import json
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect, sync_playwright

from clients.api_client import APIClient
from tests.ui.conftest import build_role_auth_storage_state
from utils.auth import login_access_token
from tests.ui.editor_content_helpers import wait_for_presentation_json
from tests.ui.helpers.editor_entry import open_presentation
from tests.ui.helpers.ui_owned_document import create_ui_document, dispose_ui_document
from tests.ui.test_editor_text_blocks import _create_text_block, _type_and_save_text

pytestmark = [pytest.mark.ui, pytest.mark.stage_delta, pytest.mark.concurrent_safe("owned")]
MODEL = "**/static/models/slider-ai-voice-to-text-model.zip"
PHRASE = re.compile(r"сегодня\s+хорошая\s+погода", re.I)
WAV = Path(__file__).resolve().parents[2] / "data" / "voice-weather.wav"
FIREFOX_AUDIO = {
    "media.navigator.streams.fake": True,
    "media.navigator.permission.disabled": True,
    # Виртуальный вход Firefox не соединяет контексты с разной частотой.
    "media.cubeb.force_sample_rate": 16000,
}


def _voice(page, *, reopened=None, directory=None, click=True):
    # У кнопки нет доступного имени, проверяем назначение по подсказке.
    button = page.locator("#modeToggleButtons button").nth(2)
    expect(button).to_be_visible()
    expect(button).to_be_enabled()
    button.hover()
    expect(page.get_by_text("Голосовой курсор", exact=True).first).to_be_visible()
    if reopened is not None:
        enable = page.get_by_role("button", name="Включить", exact=True)
        reopened["before_click"] = {"tool": "Голосовой курсор", "enabled": button.is_enabled(),
                                    "enable_buttons": enable.count()}
        page.screenshot(path=directory / "reopened-before-click.png")
        expect(page.get_by_role("dialog", name="Загрузить голосовую модель?")).to_have_count(0)
        expect(page.get_by_role("region", name="Голосовая модель")).to_have_count(0)
    button.click()
    if click:
        board = page.locator('#editorLayer #board[data-cur-board="current"]')
        board.hover(position={"x": 40, "y": 40})
        expect(page.locator(".voice_transcription_box")).to_have_text("Нажмите и говорите")
        with page.expect_console_message(lambda msg: msg.text == "Старт записи", timeout=10000):
            _record(page)


def _record(page):
    board = page.locator('#editorLayer #board[data-cur-board="current"]')
    board.click(position={"x": 40, "y": 40})


def _check_geometry(facts):
    # Сравниваем с экземплярами Figma. Размеры DOM в целых CSS-пикселях,
    # положение — по DOMRect. Решение №6093 относится только к позиции загрузки.
    frames = {"offer": (674, 284, 380, 332), "progress": (1319, 611, 379, 269),
              "ready": (1317, 676, 379, 207), "success": (664, 10, 400, 74),
              "error": (626, 10, 476, 74)}
    differences = {}
    for name, expected in frames.items():
        if name not in facts:
            continue
        frame = facts[name]
        assert frame["viewport"][:2] == [1728, 1000 if name == "error" else 900]
        actual = frame["box"][1:5]
        frame["delta"] = [a - b for a, b in zip(actual, expected)]
        measured = (*actual[:2], *frame["size"])
        tolerance = 4 if name == "progress" else 0
        dx, dy = frame["delta"][:2]
        y_matches = abs(dy) < 1 if name in ("offer", "ready") else abs(dy) <= tolerance
        if measured[2:] != expected[2:] or abs(dx) > tolerance or not y_matches:
            differences[name] = (measured, expected)
    assert not differences, differences


def _capture(page, target, name, directory, facts):
    expect(target).to_be_visible(timeout=540000 if name == "success" else 30000)
    facts[name] = target.evaluate("""el => {
      const style = node => {
        const {x,y,width,height} = node.getBoundingClientRect();
        const s = getComputedStyle(node);
        return [node.tagName,x,y,width,height,s.fontSize,s.color,s.backgroundColor,s.borderRadius];
      };
      return {viewport:[innerWidth,innerHeight,devicePixelRatio,visualViewport.scale],
              size:[el.offsetWidth,el.offsetHeight],
              text:el.innerText, box:style(el), parts:[...el.querySelectorAll('*')].map(style)}
    }""")
    page.screenshot(path=directory / f"{name}.png")
    if facts.get("responsive"):
        original = page.viewport_size
        for width, height in ((1440, 900), (1366, 768)):
            page.set_viewport_size({"width": width, "height": height})
            expect(target).to_be_in_viewport(ratio=1)
            page.screenshot(path=directory / f"{name}-{width}.png")
        page.set_viewport_size(original)


def _check_native_trace(trace):
    """Связываем фразу с единственной записью и фактической подачей WAV."""
    assert not any(e["type"] in ("offer", "error") for e in trace), trace
    calls = [e for e in trace if e["type"] == "start-call"]
    assert len(calls) == 1 and calls[0]["argc"] == 0, trace
    events = [e["type"] for e in trace if e.get("trusted") or
              e["type"] in ("start-call", "blackhole-start", "phrase-visible")]
    for earlier, later in (("start-call", "audiostart"), ("audiostart", "blackhole-start"),
                           ("blackhole-start", "result"), ("result", "phrase-visible")):
        assert earlier in events and later in events and events.index(earlier) < events.index(later), events


def _recognize(page, facts):
    box = page.locator(".voice_transcription_box")
    expect(box).to_contain_text(PHRASE, timeout=30000)
    facts["phrase"] = True
    expect(page.get_by_role("dialog", name="Загрузить голосовую модель?")).to_have_count(0)


def _download(page, doc, kind, directory, facts, *, playback=None):
    offer = page.get_by_role("dialog", name="Загрузить голосовую модель?")
    card = page.get_by_role("region", name="Голосовая модель")
    pending = []

    def release(route):
        if facts.get("source") != "UI_FIXTURE":
            route.continue_()
            return
        assert kind in ("denied", "reopen", "background", "error")
        body = Path(os.environ["SLIDER_VOICE_UI_ARCHIVE"]).read_bytes()
        facts["archive_sha256"] = hashlib.sha256(body).hexdigest()
        assert facts["archive_sha256"] == os.environ["SLIDER_VOICE_UI_SHA256"]
        route.fulfill(status=200, content_type="application/zip", body=body,
                      headers={"Content-Length": str(len(body))})

    def hold(route):
        facts["requests"] += 1
        if kind.endswith("error") and facts["requests"] == 2:
            release(route)
            return
        pending.append(route)

    page.route(MODEL, hold)
    _voice(page, click=playback is None)
    if kind == "native":
        if not facts["native"]:
            pytest.skip("AC1: в профиле отсутствует штатный API распознавания")
        if playback is not None:
            box = page.locator(".voice_transcription_box")
            board = page.locator('#editorLayer #board[data-cur-board="current"]')
            board.hover(position={"x": 40, "y": 40})
            expect(box).to_have_text("Нажмите и говорите")
            expect(page.locator('div[style*="10000"] > svg[width="48"]:has(rect[rx="20"]):has(path)').first).to_be_visible()
            page.evaluate("voiceTrace.push({type:'idle-microphone', ms:performance.now()})")
            page.screenshot(path=directory / "idle.png")
            page.evaluate("""() => {
              const check = () => {
                const square = document.querySelector('svg[width="100"]:has(rect[rx="28"]) rect[width="16"][height="16"]');
                const box = document.querySelector('.voice_transcription_box');
                if (square?.getClientRects().length && box?.getClientRects().length &&
                    box.innerText.trim()==='Слушаю' && getComputedStyle(box).visibility==='visible' &&
                    getComputedStyle(square).visibility==='visible') {
                  voiceTrace.push({type:'listening-square',ms:performance.now()});
                } else requestAnimationFrame(check);
              };
              document.addEventListener('pointerdown', () => {
                voiceTrace.push({type:'board-click',ms:performance.now()});check();
              }, {once:true,capture:true});
            }""")
            _record(page)
            page.wait_for_function("voiceTrace.some(e=>e.type==='listening-square')", timeout=10000)
            expect(box).to_have_text("Слушаю")
            page.evaluate("voiceTrace.push({type:'release-wave', ms:performance.now()})")
            facts["listening_confirmed_ns"] = time.monotonic_ns()
            page.wait_for_function("voiceTrace.some(e=>e.trusted && ['audiostart','error'].includes(e.type))", timeout=15000)
            assert page.evaluate("voiceTrace.some(e=>e.trusted && e.type==='audiostart') && !voiceTrace.some(e=>e.type==='error')")
            expect(box).to_have_text("Слушаю")
            expect(page.locator('svg[width="100"]:has(rect[rx="28"]) rect[width="16"][height="16"]').first).to_be_visible()
            from utils.virtual_audio import CoreAudio
            audio = CoreAudio()
            assert audio.default("dIn ") == audio.blackhole()
            facts["audio_start_ns"] = time.monotonic_ns()
            page.evaluate("voiceTrace.push({type:'blackhole-start',ms:performance.now()})")
            playback.start()
            page.screenshot(path=directory / "listening.png")
        _recognize(page, facts)
        if playback is not None:
            expect(box).to_be_visible()
            page.evaluate("voiceTrace.push({type:'phrase-visible',ms:performance.now()})")
            page.screenshot(path=directory / "phrase.png")
        assert facts["requests"] == 0
        return
    if kind == "natural" and not offer.is_visible():
        expect(offer.or_(page.locator(".voice_transcription_box").filter(has_text=PHRASE)).first).to_be_visible(timeout=45000)
        if not offer.is_visible():
            _recognize(page, facts)
            assert not pending
            return
    _capture(page, offer, "offer", directory, facts)
    expect(offer.get_by_role("button", name="Отмена")).to_be_enabled()
    expect(offer.get_by_role("button", name="Загрузить", exact=True)).to_be_enabled()
    assert facts["requests"] == 0
    if kind == "cancel":
        offer.get_by_role("button", name="Отмена").click()
        expect(offer).to_be_hidden()
        assert not pending
        _record(page)
    with page.expect_request(MODEL):
        offer.get_by_role("button", name="Загрузить", exact=True).click()
    expect(offer).to_be_hidden()
    _capture(page, card, "progress", directory, facts)
    expect(card).to_contain_text("Загружаем голосовую модель")
    expect(card.get_by_role("button", name="Загружать в фоне")).to_be_enabled()
    expect(card.get_by_role("button", name="Отмена")).to_be_enabled()
    expect(card.locator("strong")).to_have_text(re.compile(r"\d+%"))
    if kind == "cancel":
        card.get_by_role("button", name="Отмена").click()
        expect(card).to_be_hidden()
        pending.pop().abort()
        expect(page.get_by_role("alert").filter(has_text="Не удалось скачать")).to_have_count(0)
        return
    if kind in ("background", "background-error"):
        card.get_by_role("button", name="Загружать в фоне").click()
        expect(card).to_be_hidden()
        page.locator("#modeToggleButtons button").first.click()
        text_id = _create_text_block(page, "Основной текст", "main")
        marker = f"Фоновая загрузка {doc.id}"
        _type_and_save_text(page, text_id, marker)
        wait_for_presentation_json(page, doc.client, doc.token, doc.id,
                                   lambda p: marker in str(p["slides"]), description=marker)
        facts["saved"] = True
        expect(card).to_be_hidden()
        assert facts["requests"] == len(pending) == 1
    if kind.endswith("error"):
        page.set_viewport_size({"width": 1728, "height": 1000})
        pending.pop().abort("connectionreset")
        alert = page.get_by_role("alert").filter(has_text="Не удалось скачать модель")
        _capture(page, alert, "error", directory, facts)
        expect(alert).to_contain_text("Проверьте подключение к серверу и попробуйте снова")
        page.set_viewport_size({"width": 1728, "height": 900})
        if kind == "background-error":
            _voice(page)
        else:
            _record(page)
        with page.expect_request(MODEL):
            offer.get_by_role("button", name="Загрузить", exact=True).click()
    else:
        if kind == "enable":
            card.evaluate("""el => {
                const state = window.voiceVisibility = {hidden: false, ready: false, frames: 0,
                    right: true, minLeft: innerWidth, maxRight: 0};
                function check() {
                    const box = el.getBoundingClientRect();
                    state.frames++;
                    state.minLeft = Math.min(state.minLeft, box.left);
                    state.maxRight = Math.max(state.maxRight, box.right);
                    state.right &&= box.left >= innerWidth / 2 && box.right <= innerWidth;
                    state.hidden ||= !el.isConnected || !box.width || !box.height ||
                        box.top < 0 || box.bottom > innerHeight ||
                        getComputedStyle(el).visibility !== 'visible' || getComputedStyle(el).opacity === '0';
                    state.ready = el.innerText.includes('Голосовая модель загружена');
                    if (!state.ready && !state.hidden) requestAnimationFrame(check);
                }
                check();
            }""")
        release(pending.pop())
    if kind == "background":
        toast = page.get_by_role("status").filter(has_text="Голосовая модель загружена")
        _capture(page, toast, "success", directory, facts)
        expect(toast).to_contain_text("Голосовой курсор доступен.")
        expect(card).to_have_count(0)
        if facts.get("visual"):
            assert facts["requests"] == 1
            return
        _voice(page)
    else:
        # При одновременной загрузке архива ожидание зависит от канала стенда.
        ready = card.get_by_text("Голосовая модель загружена", exact=True)
        if not kind.endswith("error") and facts.get("source") != "UI_FIXTURE":
            expect(card.locator("progress")).not_to_have_attribute("value", "0", timeout=90000)
            if card.locator("progress").count():
                facts["progress_seen"] = card.evaluate("e => e.querySelector('progress')?.value")
                page.screenshot(path=directory / "downloading.png")
        expect(ready).to_be_visible(timeout=540000)
        if kind == "enable":
            page.wait_for_function("voiceVisibility.ready || voiceVisibility.hidden")
            facts["visibility"] = page.evaluate("voiceVisibility")
            visibility = facts["visibility"]
            assert visibility["frames"] >= 2 and visibility["right"]
            assert visibility["ready"] and not visibility["hidden"]
        _capture(page, card, "ready", directory, facts)
        for label in ("Включить", "Закрыть"):
            expect(card.get_by_role("button", name=label, exact=True)).to_be_enabled()
        if facts.get("visual"):
            assert kind == "error" and facts["requests"] == 2
            return
        if kind == "reopen":
            card.get_by_role("button", name="Закрыть").click()
            expect(card).to_be_hidden()
            page.goto(f"{facts['base']}/dashboard/presentations", wait_until="commit")
            open_presentation(page, facts["base"], doc.id)
            assert facts["requests"] == 1
            _voice(page, reopened=facts, directory=directory)
            expect(offer).to_have_count(0)
            expect(card).to_have_count(0)
        else:
            enable = card.get_by_role("button", name="Включить")
            if kind == "denied":
                message = "Ошибка распознавания: Разрешите редактору использовать микрофон."
                with page.expect_console_message(
                    # При холодном запуске worker и capture.js загружаются до запроса микрофона.
                    lambda m: m.type == "error" and m.text.strip() == message, timeout=60000
                ) as application_error:
                    enable.click()
                facts["handled_denial"] = application_error.value.text.strip()
            else:
                enable.click()
            expect(card).to_be_hidden()
    box = page.locator(".voice_transcription_box")
    if kind == "denied":
        expect(box).to_have_text("Нажмите и говорите", timeout=15000)
        facts["idle_after_denial"] = True
        assert not facts["errors"]
        page.screenshot(path=directory / "denied.png")
        expect(offer).to_be_hidden()
        if not facts.get("restart_firefox"):
            page.context.grant_permissions(["microphone"], origin=facts["base"].rstrip("/"))
            _record(page)
            expect(box).to_have_text("Слушаю", timeout=20000)
            _recognize(page, facts)
            _record(page)
            expect(box).to_have_text("Нажмите и говорите")
            facts["recovered"] = True
    elif kind == "silence" or facts.get("tone"):
        expect(box).to_have_text("Слушаю", timeout=20000)
        _record(page)
        expect(box).to_have_text("Нажмите и говорите")
        expect(offer).to_be_hidden()
    else:
        # На холодном старте модель загружается до 60 с. Время распознавания
        # отсчитываем отдельно, когда редактор уже принимает звук.
        expect(box).to_have_text("Слушаю", timeout=60000)
        _recognize(page, facts)
    assert facts["requests"] == (2 if kind.endswith("error") else 1)


@pytest.mark.parametrize("cases", ["natural", "native", "cancel", "enable", "reopen", "background,error",
                                   "background-error", "denied", "silence", "visual-background,visual-error",
                                   "fixture-reopen", "fixture-denied", "fixture-visual-background,fixture-visual-error"])
def test_voice_model(cases, browser_name, browser_type_launch_args, browser_context_args,
                     browser, tmp_path_factory, primary_ui_role, ui_base_url, auth_token, api_client,
                     qa_owned_resources, qa_artifact_dir):
    """Независимые документы, кэш и микрофон; отключение штатного API только для локальной ветви."""
    if cases.startswith("fixture-") and not os.getenv("SLIDER_VOICE_UI_ARCHIVE"):
        pytest.skip("Для вспомогательного UI нужен ZIP с проверенной сборки и его SHA-256")
    documents = {}
    states = {}

    def run(kind):
        auth_storage_state = states[kind]
        directory = qa_artifact_dir / kind
        fixture = kind.startswith("fixture-")
        kind = kind.removeprefix("fixture-")
        visual = kind.startswith("visual-")
        kind = kind.removeprefix("visual-")
        directory.mkdir(parents=True, exist_ok=True)
        facts = {"base": ui_base_url, "requests": 0, "events": [], "errors": [],
                 "source": "UI_FIXTURE" if fixture else "LIVE_STAGE",
                 "visual": visual, "responsive": visual}
        launch = dict(browser_type_launch_args)
        if kind == "denied":
            # Автоподтверждение в Chromium даёт живой поток даже при состоянии denied.
            if browser_name == "chromium":
                launch["args"] = [*launch.get("args", []), "--use-fake-device-for-media-stream",
                                  f"--use-file-for-fake-audio-capture={WAV}"]
            else:
                launch["firefox_user_prefs"] = {
                    **launch.get("firefox_user_prefs", {}),
                    "media.navigator.streams.fake": True,
                    "permissions.default.microphone": 2,
                }
        elif browser_name == "chromium":
            if kind == "native":
                launch["args"] = [*launch.get("args", []), "--use-fake-ui-for-media-stream"]
                assert not any("fake-device" in a or "fake-audio" in a for a in launch["args"])
            else:
                launch["args"] = [*launch.get("args", []), "--use-fake-device-for-media-stream",
                                  "--use-fake-ui-for-media-stream", f"--use-file-for-fake-audio-capture={WAV}"]
        elif browser_name == "firefox" and kind not in ("silence", "cancel"):
            facts["tone"] = kind == "natural"
            launch["firefox_user_prefs"] = {**launch.get("firefox_user_prefs", {}), **FIREFOX_AUDIO}
        with sync_playwright() as pw, APIClient() as client, TemporaryDirectory() as profile:
            video = {"record_video_dir": directory} if kind in ("denied", "background", "error") or (
                kind == "natural" and browser_name == "firefox") else {}
            options = {**browser_context_args, **video, "viewport": {"width": 1728, "height": 900}}
            facts["restart_firefox"] = kind == "denied" and browser_name == "firefox"
            if facts["restart_firefox"]:
                browser = None
                context = pw.firefox.launch_persistent_context(profile, **{**launch, **options})
                state = json.loads(Path(auth_storage_state).read_text())
                context.add_cookies(state["cookies"])
            else:
                browser = getattr(pw, browser_name).launch(**launch)
                context = browser.new_context(**{**options, "storage_state": auth_storage_state})
            page = context.new_page()
            doc = None
            try:
                if facts["restart_firefox"]:
                    page.goto(ui_base_url.rstrip("/") + "/robots.txt")
                    for origin in state["origins"]:
                        if origin["origin"] == ui_base_url.rstrip("/"):
                            assert page.evaluate("location.origin") == origin["origin"]
                            page.evaluate("items => items.forEach(i => localStorage.setItem(i.name,i.value))",
                                          origin["localStorage"])
                if kind == "denied" and browser_name == "chromium":
                    context.grant_permissions([])
                elif kind == "silence":
                    page.add_init_script("""navigator.mediaDevices.getUserMedia = async () => {
                        const ctx = new AudioContext({sampleRate: 16000});
                        await ctx.resume();
                        return ctx.createMediaStreamDestination().stream;
                    }""")
                elif kind not in ("natural", "native", "cancel", "denied"):
                    # Вместо тестового тона подаём WAV на вход настоящего распознавателя.
                    audio = base64.b64encode(WAV.read_bytes()).decode("ascii")
                    page.add_init_script("""
                      const microphone = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
                      navigator.mediaDevices.getUserMedia = async ({audio}) => {
                        if (!audio) throw new Error('Ожидался запрос микрофона');
                        const input = await microphone({audio});
                        input.getTracks().forEach(track => track.stop());
                        const ctx = new AudioContext({sampleRate: 16000});
                        await ctx.resume();
                        const src = ctx.createBufferSource();
                        const out = ctx.createMediaStreamDestination();
                        src.buffer = await ctx.decodeAudioData(
                          Uint8Array.from(atob('%s'), c => c.charCodeAt(0)).buffer);
                        src.connect(out);
                        // До onListening редактор ещё подключает AudioWorklet.
                        const listener = new MutationObserver(() => {
                          if (document.querySelector('.voice_transcription_box')?.innerText.trim() !== 'Слушаю') return;
                          listener.disconnect();
                          src.start();
                        });
                        listener.observe(document.body, {subtree:true, childList:true, characterData:true});
                        return out.stream;
                      };
                    """ % audio)
                    facts["audio"] = "WAV через Web Audio после получения доступа к микрофону"
                if kind not in ("natural", "native") and not (kind == "denied" and browser_name == "firefox"):
                    page.add_init_script("delete window.SpeechRecognition; delete window.webkitSpeechRecognition")
                page.on("console", lambda m: facts["events"].append(m.text[:90])
                        if m.text.startswith(("Старт записи", "Ошибка распознавания:", "Last hash:",
                                              "Клик для записи", "Текст распознан:")) else None)
                page.on("pageerror", lambda e: facts["errors"].append(
                    re.sub(r"https?://\S+|[\w.-]+@[\w.-]+|[\w-]{32,}", "…", str(e))[:150]))
                page.on("response", lambda r: facts["events"].append([r.url.split("/")[-1], r.status])
                        if "/asr/" in r.url or r.url.endswith("model.zip") else None)
                page.on("requestfailed", lambda r: facts["events"].append(r.failure)
                        if "/asr/" in r.url or r.url.endswith("model.zip") else None)
                def network(request, status):
                    path = urlsplit(request.url).path
                    facts.setdefault("network", []).append(
                        [request.resource_type, re.sub(r"[\w-]{32,}", "…", path)[:120], status])

                def watch_session(tab, phase):
                    def navigation(frame):
                        if frame == tab.main_frame and urlsplit(frame.url).path.rstrip("/") in ("/logout", "/auth/login"):
                            facts["auth_lost"] = phase
                            tab.close()

                    tab.on("framenavigated", navigation)
                    tab.on("response", lambda r: network(r.request, r.status)
                           if r.status >= 400 or r.request.resource_type in ("xhr", "fetch") else None)
                    tab.on("requestfailed", lambda r: network(r, r.failure))

                watch_session(page, "initial")
                started = time.monotonic()
                def observe_load(request, event):
                    if request.resource_type in ("document", "script", "stylesheet", "xhr", "fetch"):
                        path = urlsplit(request.url).path
                        facts.setdefault("load", []).append([
                            round((time.monotonic() - started) * 1000), event, request.resource_type,
                            re.sub(r"[\w-]{32,}", "…", path.rsplit("/", 1)[-1])[:80]])
                page.on("request", lambda r: observe_load(r, "start"))
                page.on("requestfinished", lambda r: observe_load(r, "end"))
                if kind == "native":
                    page.add_init_script("""(() => {
                      const trace = window.voiceTrace = [];
                      const log = (type, data={}) => trace.push({type, ms:performance.now(), ...data});
                      const seen = new WeakSet();
                      const events = ['start','audiostart','audioend','soundstart','soundend',
                        'speechstart','speechend','result','nomatch','error','end'];
                      for (const ctor of new Set([window.SpeechRecognition,window.webkitSpeechRecognition])) {
                        if (!ctor) continue;
                        const start = ctor.prototype.start;
                        ctor.prototype.start = function(...args) {
                          if (!seen.has(this)) {
                            seen.add(this);
                            for (const type of events) this.addEventListener(type, event => {
                              const data = {trusted:event.isTrusted};
                              if (type === 'error') data.code = event.error;
                              if (type === 'result') data.count = event.results.length;
                              log(type,data);
                            });
                          }
                          log('start-call',{lang:this.lang,argc:args.length});
                          return Reflect.apply(start,this,args);
                        };
                      }
                      const observer = new MutationObserver(() => {
                        const title = document.getElementById('voice-model-title');
                        if (title && title.getClientRects().length) {
                          log('offer'); observer.disconnect();
                        }
                      });
                      observer.observe(document,{subtree:true,childList:true,attributes:true});
                    })()""")
                doc = create_ui_document(page, ui_base_url, client, auth_token, template=True)
                documents[kind] = doc
                facts["document"] = doc.id
                if kind == "denied":
                    facts["microphone"] = page.evaluate("""async () => {
                        const permission = await navigator.permissions.query({name: 'microphone'});
                        try {
                            const stream = await navigator.mediaDevices.getUserMedia({audio: true});
                            stream.getTracks().forEach(track => track.stop());
                            return [permission.state, 'live'];
                        } catch (error) {
                            return [permission.state, error.name];
                        }
                    }""")
                    assert facts["microphone"] == ["denied", "NotAllowedError"]
                if facts.get("tone"):
                    facts["microphone"] = page.evaluate("""async () => {
                        const stream = await navigator.mediaDevices.getUserMedia({audio: {channelCount: 1}});
                        try {
                            const track = stream.getAudioTracks()[0];
                            const ctx = new AudioContext();
                            const rate = ctx.sampleRate;
                            await ctx.close();
                            return {state: track.readyState, enabled: track.enabled, rate};
                        } finally {
                            stream.getTracks().forEach(track => track.stop());
                        }
                    }""")
                    assert facts["microphone"] == {"state": "live", "enabled": True, "rate": 16000}
                facts["native"] = page.evaluate("!!(window.SpeechRecognition || window.webkitSpeechRecognition)")
                if kind == "cancel":
                    assert not facts["native"]
                page.keyboard.press("Escape")
                _download(page, doc, kind, directory, facts, playback=playback)
                if kind == "native":
                    trace = page.evaluate("window.voiceTrace")
                    _check_native_trace(trace)
                if facts["restart_firefox"]:
                    # Firefox применяет настройки доступа при запуске. Оставляем профиль с кэшем модели.
                    inspect_cache = """async () => {
                        const name = 'slider-asr-zipformer-ru-v0.54-e18123e-sherpaw-0.3.0';
                        if (!(await caches.has(name))) return {};
                        const cache = await caches.open(name);
                        const sizes = {};
                        for (const req of await cache.keys()) {
                            const path = new URL(req.url).pathname.split('/asr/zipformer-ru-v0.54/')[1];
                            if (path) sizes[path] = (await (await cache.match(req)).arrayBuffer()).byteLength;
                        }
                        return sizes;
                    }"""
                    sizes = {"runtime/asr.wasm": 13788938, "models/encoder.onnx": 26214060,
                             "models/decoder.onnx": 1326289, "models/joiner.onnx": 259417, "models/tokens.txt": 6388}
                    facts["cache_before"] = page.evaluate(inspect_cache)
                    assert facts["cache_before"] == sizes
                    cookies = context.cookies()
                    context.close()
                    launch["firefox_user_prefs"].update({**FIREFOX_AUDIO, "permissions.default.microphone": 1})
                    context = pw.firefox.launch_persistent_context(profile, **{**launch, **options})
                    context.add_cookies(cookies)
                    page = context.pages[0] if context.pages else context.new_page()
                    page.bring_to_front()
                    watch_session(page, "restart")
                    page.on("worker", lambda worker: facts.setdefault("workers", []).append(urlsplit(worker.url).path))
                    page.on("response", lambda r: facts["events"].append([urlsplit(r.url).path, r.status])
                            if "/asr/" in r.url else None)
                    page.on("console", lambda m: facts["events"].append(m.text[:90])
                            if m.text.startswith(("Старт записи", "Клик для записи", "Ошибка распознавания:")) else None)
                    page.on("pageerror", lambda e: facts["errors"].append(e.name))
                    page.on("request", lambda r: facts.update(requests=facts["requests"] + 1)
                            if urlsplit(r.url).path.endswith("slider-ai-voice-to-text-model.zip") else None)
                    await_origin = ui_base_url.rstrip("/")
                    open_presentation(page, await_origin, doc.id)
                    facts["permission_after"] = page.evaluate("""async () => {
                        const stream = await navigator.mediaDevices.getUserMedia({audio:true});
                        const track = stream.getAudioTracks()[0];
                        const state = track.readyState;
                        track.stop();
                        return state;
                    }""")
                    assert facts["permission_after"] == "live"
                    facts["restart_focused"] = page.evaluate("document.hasFocus() && !document.hidden")
                    assert facts["restart_focused"]
                    facts["cache_after"] = page.evaluate(inspect_cache)
                    facts["offer_before_click"] = page.get_by_role("dialog", name="Загрузить голосовую модель?").is_visible()
                    page.evaluate("""() => {
                        const t = performance.now();
                        const events = window.voiceRestart = [];
                        const log = type => events.push([type, Math.round(performance.now()-t)]);
                        const NativeWorker = window.Worker;
                        window.Worker = class extends NativeWorker {
                            constructor(...args) {
                                super(...args);
                                if (!String(args[0]).includes('recognizer.mjs')) return;
                                log('worker');
                                this.addEventListener('message', e => {
                                    if (['ready','error'].includes(e.data?.type)) log(e.data.type);
                                });
                                this.addEventListener('error', () => log('worker-error'));
                            }
                        };
                        let previous = '';
                        new MutationObserver(() => {
                            const text = document.querySelector('.voice_transcription_box')?.innerText.trim();
                            const state = document.querySelector('#voice-model-title') ? 'offer' :
                                text === 'Слушаю' ? 'listening' : text === 'Нажмите и говорите' ? 'idle' : '';
                            if (state && state !== previous) log(state);
                            previous = state;
                        }).observe(document.body, {subtree:true, childList:true, characterData:true});
                    }""")
                    _voice(page)
                    facts["record_click_accepted"] = True
                    box = page.locator(".voice_transcription_box")
                    expect(box).to_have_text("Слушаю", timeout=60000)
                    expect(page.locator('svg[width="100"]:has(rect[rx="28"]) rect[width="16"][height="16"]').first).to_be_visible()
                    assert facts["cache_after"] == sizes
                    assert not facts["offer_before_click"]
                    page.screenshot(path=directory / "recovered.png")
                    _record(page)
                    expect(box).to_have_text("Нажмите и говорите")
                    assert facts["requests"] == 1
                    facts["recovered"] = True
                assert not facts["errors"]
                if visual:
                    _check_geometry(facts)
            except Exception as exc:
                facts["failure"] = type(exc).__name__
                if facts.get("auth_lost"):
                    raise AssertionError(f"Завершена сессия: {facts['auth_lost']}") from exc
                facts["failed_operation"] = str(exc).split(":", 1)[0][:60] if type(exc).__name__ == "TimeoutError" else None
                if not page.is_closed() and facts["failed_operation"] != "Page.goto":
                    try:
                        page.screenshot(path=directory / "failure.png", timeout=5000)
                    except Exception as screenshot_error:
                        facts["screenshot_error"] = type(screenshot_error).__name__
                raise
            finally:
                if facts.get("cache_after") is not None and not page.is_closed():
                    facts["restart_trace"] = page.evaluate("window.voiceRestart || []")
                    facts["restart_offer"] = page.locator("#voice-model-title").is_visible()
                if kind == "native" and not page.is_closed():
                    facts["speech_trace"] = page.evaluate("window.voiceTrace || []")
                    facts["offer_visible"] = page.get_by_role("dialog", name="Загрузить голосовую модель?").is_visible()
                (directory / "voice.json").write_text(json.dumps(facts, ensure_ascii=False))
                context.close()
                if browser is not None:
                    browser.close()

    # Таймер очистки требует основного потока.
    with ExitStack() as cleanup:
        # После ротации refresh старый снимок уже непригоден для следующего документа.
        for case in cases.split(","):
            states[case] = build_role_auth_storage_state(
                browser, browser_name, tmp_path_factory, role_spec=primary_ui_role, directory_name="voice_auth")
            cleanup.callback(Path(states[case]).unlink, missing_ok=True)
        assert len(set(states.values())) == len(states)
        playback = None
        if cases == "native":
            if browser_name != "chromium" or sys.platform != "darwin":
                pytest.skip("Для AC1 нужен проверенный профиль Chromium с BlackHole на macOS")
            if os.getenv("SLIDER_QA_ALLOW_DEFAULT_INPUT_SWITCH") != "1":
                pytest.skip("AC1 требует разрешения на временную смену аудиовхода")
            import fcntl
            from utils.virtual_audio import WavPlayback, isolated_default_input, verify_loopback

            # Общий вход macOS: сериализуем профили даже в разных checkout.
            lock = cleanup.enter_context((Path.home() / ".slider-qa-blackhole.lock").open("a"))
            fcntl.flock(lock, fcntl.LOCK_EX)
            verify_loopback()
            cleanup.enter_context(isolated_default_input())
            playback = WavPlayback(WAV)
            cleanup.callback(playback.finish)
        # При параллельной матрице шесть холодных загрузок редактора исчерпывают канал стенда.
        with ThreadPoolExecutor(max_workers=int(os.getenv("SLIDER_VOICE_DOCUMENT_WORKERS", "2"))) as pool:
            futures = [pool.submit(run, kind) for kind in cases.split(",")]
        for doc in documents.values():
            qa_owned_resources.created("presentation", doc.id)
            doc.client = api_client
            cleanup.callback(qa_owned_resources.cleanup, "presentation", doc.id,
                             lambda _, owned=doc: dispose_ui_document(owned))
        if documents:
            cleanup_token = login_access_token(api_client, email_variable=primary_ui_role.email_variable,
                                               password_variable=primary_ui_role.password_variable,
                                               role_label=primary_ui_role.role_label)
            for doc in documents.values():
                doc.token = cleanup_token
        for future in futures:
            future.result()
