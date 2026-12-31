"""Контракт наблюдателя: текст слайда не доказывает распознавание."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from playwright.sync_api import sync_playwright

from tests.ui.test_editor_voice_model import _capture, _check_geometry, _check_native_trace, _download, PHRASE


def test_native_phrase_requires_trusted_result_after_audio():
    trace = [{"type": "start-call", "argc": 0}, {"type": "audiostart", "trusted": True},
             {"type": "blackhole-start"}, {"type": "result", "trusted": True}, {"type": "phrase-visible"}]
    _check_native_trace(trace)
    for invalid in (trace[:2] + trace[3:], trace[:2] + [trace[3], trace[2], trace[4]],
                    trace[:3] + [{"type": "result", "trusted": False}, trace[4]],
                    trace + [{"type": "offer"}], trace + [trace[0]]):
        with pytest.raises(AssertionError):
            _check_native_trace(invalid)


def test_voice_geometry_detects_old_top_and_keeps_progress_delta():
    facts = {"progress": {"viewport": [1728, 900], "box": ["DIV", 1317, 615, 379, 269]},
             "error": {"viewport": [1728, 1000], "box": ["DIV", 626, 10, 476, 74]}}
    for frame in facts.values():
        frame["size"] = frame["box"][3:5]
    _check_geometry(facts)
    assert facts["progress"]["delta"] == [-2, 4, 0, 0]
    for dx, dy in ((-4, 4), (4, -4), (-2, 3.641), (-2, 3.6)):
        facts["progress"]["box"][1:3] = [1319 + dx, 611 + dy]
        _check_geometry(facts)
    for dx, dy in ((-4.01, 0), (4.01, 0), (0, -4.01), (0, 4.01)):
        facts["progress"]["box"][1:3] = [1319 + dx, 611 + dy]
        with pytest.raises(AssertionError, match="progress"):
            _check_geometry(facts)
    facts["progress"]["box"][1:3] = [1319, 611]
    _check_geometry(facts)
    facts["progress"]["size"][1] = 272
    with pytest.raises(AssertionError, match="progress"):
        _check_geometry(facts)
    facts["progress"]["size"][1] = 269
    facts["error"]["box"][2] = 11
    with pytest.raises(AssertionError, match="error"):
        _check_geometry(facts)


@pytest.mark.parametrize("name,x,y,w,h", [("offer", 674, 284, 380, 332), ("ready", 1317, 676, 379, 207)])
def test_voice_only_vertical_subpixel_shift_is_allowed(name, x, y, w, h):
    frame = {"viewport": [1728, 900], "box": ["DIV", x, y, w, h], "size": [w, h]}
    for dy in (-0.999, 0, 0.999):
        frame["box"][2] = y + dy
        _check_geometry({name: frame})
    for dx, dy, width in ((0, -1, w), (0, 1, w), (0.1, 0, w), (0, 0, w + 1)):
        frame["box"][1:3] = [x + dx, y + dy]
        frame["size"] = [width, h]
        with pytest.raises(AssertionError, match=name):
            _check_geometry({name: frame})


def test_voice_evidence_requires_transcript_and_correct_surface(tmp_path):
    # Полный набор уже может держать цикл Playwright в основном потоке.
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(_check_voice_surface, tmp_path).result()


def _check_voice_surface(tmp_path):
    with sync_playwright() as runtime:
        browser = runtime.chromium.launch()
        page = browser.new_page(offline=True)
        page.set_content("""
          <div id="modeToggleButtons"><button></button><button></button>
          <button onclick="window.activeVoice=true;document.querySelector('output').textContent='Нажмите и говорите'">Голосовой курсор</button></div>
          <div id="editorLayer"><div id="board" data-cur-board="current" style="height:200px"
            onclick="if(window.activeVoice) {console.log('Старт записи');document.querySelector('output').textContent='Сегодня хорошая погода'}">
            Сегодня хорошая погода</div></div>
          <output class="voice_transcription_box"></output>""")
        transcript = page.locator("output")
        assert not PHRASE.search(transcript.inner_text())
        facts = {"requests": 0, "native": True}
        _download(page, None, "native", tmp_path, facts)
        assert facts.pop("phrase") and not facts["requests"]
        _download(page, None, "natural", tmp_path, facts)
        _capture(page, transcript, "recognized", tmp_path, facts)
        assert facts["phrase"] and facts["requests"] == 0
        assert facts["recognized"]["text"] == "Сегодня хорошая погода"
        assert facts["recognized"]["box"][3] > 0
        assert (tmp_path / "recognized.png").stat().st_size > 0
        browser.close()


def test_playback_reports_both_recording_and_output_failures(tmp_path, monkeypatch):
    from utils import virtual_audio

    monkeypatch.setattr(virtual_audio, "play_wav", lambda path: path.read_bytes())
    playback = virtual_audio.WavPlayback(tmp_path / "нет-записи.wav")
    playback.start()
    with pytest.raises(ExceptionGroup) as failure:
        try:
            raise AssertionError("Запись не началась")
        finally:
            playback.finish()
    recording, output = failure.value.exceptions
    assert isinstance(recording, AssertionError)
    assert isinstance(output, FileNotFoundError)


def test_native_audio_restores_input_and_preserves_output():
    import os
    import sys
    if sys.platform != "darwin" or os.getenv("SLIDER_QA_ALLOW_DEFAULT_INPUT_SWITCH") != "1":
        pytest.skip("Нужно разрешение оператора на временное переключение входа macOS")
    import fcntl
    from pathlib import Path
    from utils.virtual_audio import CoreAudio, WavPlayback, isolated_default_input, verify_loopback
    from tests.ui.test_editor_voice_model import WAV

    with (Path.home() / ".slider-qa-blackhole.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        audio = CoreAudio()
        before = audio.default("dIn "), audio.default("dOut")
        assert verify_loopback()["signal_rms"] > 1000
        with isolated_default_input():
            assert audio.default("dIn ") == audio.blackhole()
            playback = WavPlayback(WAV)
            playback.start()
            playback.finish()
        assert (audio.default("dIn "), audio.default("dOut")) == before
