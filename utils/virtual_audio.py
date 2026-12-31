"""Изолированный PCM-вход BlackHole; физический микрофон не открывается."""
from array import array
from contextlib import contextmanager
import ctypes as ct
import math
import signal
import sys
import threading
import time
import wave


class PropertyAddress(ct.Structure):
    _fields_ = [("selector", ct.c_uint32), ("scope", ct.c_uint32), ("element", ct.c_uint32)]


def fourcc(value):
    return int.from_bytes(value.encode("ascii"), "big")


class CoreAudio:
    def __init__(self):
        if sys.platform != "darwin":
            raise RuntimeError("Адаптер BlackHole поддерживает только macOS")
        self.audio = ct.CDLL("/System/Library/Frameworks/CoreAudio.framework/CoreAudio")
        self.cf = ct.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        self.cf.CFStringGetCString.argtypes = [ct.c_void_p, ct.c_char_p, ct.c_long, ct.c_uint32]
        self.cf.CFRelease.argtypes = [ct.c_void_p]

    def read(self, device, selector, value):
        address = PropertyAddress(fourcc(selector), fourcc("glob"), 0)
        size = ct.c_uint32(ct.sizeof(value))
        status = self.audio.AudioObjectGetPropertyData(
            device, ct.byref(address), 0, None, ct.byref(size), ct.byref(value))
        if status:
            raise RuntimeError(f"CoreAudio read {selector}: {status}")
        return value

    def default(self, selector):
        return self.read(1, selector, ct.c_uint32()).value

    def set_input(self, device):
        address = PropertyAddress(fourcc("dIn "), fourcc("glob"), 0)
        value = ct.c_uint32(device)
        status = self.audio.AudioObjectSetPropertyData(1, ct.byref(address), 0, None, 4, ct.byref(value))
        if status or self.default("dIn ") != device:
            raise RuntimeError(f"Не удалось подтвердить системный вход: {status}")

    def blackhole(self):
        address = PropertyAddress(fourcc("dev#"), fourcc("glob"), 0)
        size = ct.c_uint32()
        status = self.audio.AudioObjectGetPropertyDataSize(1, ct.byref(address), 0, None, ct.byref(size))
        if status:
            raise RuntimeError(f"CoreAudio devices: {status}")
        devices = (ct.c_uint32 * (size.value // 4))()
        self.read(1, "dev#", devices)
        matches = []
        for device in devices:
            name = self.read(device, "lnam", ct.c_void_p())
            buffer = ct.create_string_buffer(512)
            try:
                if not self.cf.CFStringGetCString(name, buffer, 512, 0x08000100):
                    raise RuntimeError("Не удалось прочитать имя аудиоустройства")
                if buffer.value.decode("utf-8") == "BlackHole 2ch":
                    matches.append(device)
            finally:
                self.cf.CFRelease(name)
        if len(matches) != 1:
            raise RuntimeError("Требуется ровно одно устройство BlackHole 2ch")
        return matches[0]


@contextmanager
def isolated_default_input():
    """Только по разрешению оператора; восстановление входа даже при ошибке теста."""
    audio = CoreAudio()
    previous, output = audio.default("dIn "), audio.default("dOut")
    target = audio.blackhole()
    previous_handler = None
    if threading.current_thread() is threading.main_thread():
        def terminate(signum, frame):
            raise SystemExit(128 + signum)
        previous_handler = signal.signal(signal.SIGTERM, terminate)
    try:
        audio.set_input(target)
        yield {"input_device_id": target, "previous_input_id": previous, "output_device_id": output}
    finally:
        try:
            audio.set_input(previous)
            if audio.default("dOut") != output:
                raise RuntimeError("Во время теста изменился системный аудиовыход")
        finally:
            if previous_handler is not None:
                signal.signal(signal.SIGTERM, previous_handler)


def blackhole_portaudio_device():
    import sounddevice as sd
    matches = [index for index, device in enumerate(sd.query_devices())
               if device["name"] == "BlackHole 2ch"
               and device["max_input_channels"] >= 2 and device["max_output_channels"] >= 2]
    if len(matches) != 1:
        raise RuntimeError("PortAudio: требуется ровно один двунаправленный BlackHole 2ch")
    return matches[0]


def verify_loopback():
    """Отрицательный контроль тишины и сигнал 997 Гц, без записи физического звука."""
    import sounddevice as sd
    device = blackhole_portaudio_device()
    captured = []
    cursor = 0
    rate = 48000
    tone = array("h", (int(6000 * math.sin(2 * math.pi * 997 * frame / rate))
                       for frame in range(rate // 2) for _ in range(2))).tobytes()
    payload = bytes(rate * 4 // 4) + tone + bytes(rate * 4 // 4)

    def transfer(data, output, frames, timing, status):
        nonlocal cursor
        captured.append(bytes(data))
        chunk = payload[cursor:cursor + len(output)]
        output[:] = chunk + bytes(len(output) - len(chunk))
        cursor += len(output)

    with sd.RawStream(device=(device, device), channels=2, samplerate=rate,
                      dtype="int16", callback=transfer):
        time.sleep(1.25)
    samples = array("h", b"".join(captured))
    silence = samples[:rate // 5]
    signal = samples[rate:rate + rate // 5]
    rms = lambda values: math.sqrt(sum(value * value for value in values) / max(len(values), 1))
    result = {"device": "BlackHole 2ch", "silence_rms": rms(silence), "signal_rms": rms(signal)}
    if not silence or not signal or result["silence_rms"] > 10 or result["signal_rms"] < 1000:
        raise RuntimeError(f"Изоляция loopback не подтверждена: {result}")
    return result


def play_wav(path):
    """Синхронная подача WAV только в явно выбранный BlackHole, без динамиков."""
    import sounddevice as sd
    device = blackhole_portaudio_device()
    with wave.open(str(path), "rb") as source:
        if source.getsampwidth() != 2 or source.getnchannels() not in (1, 2):
            raise ValueError("Нужен PCM16 WAV, mono или stereo")
        channels = source.getnchannels()
        rate = source.getframerate()
        data = source.readframes(source.getnframes())
    if channels == 1:
        data = array("h", (sample for value in array("h", data) for sample in (value, value))).tobytes()
    # Короткая фиксированная команда подготовлена до старта: между порциями
    # PCM нет файлового ввода и преобразования в Python.
    with sd.RawOutputStream(device=device, channels=2, samplerate=rate,
                            dtype="int16", latency="high") as stream:
        if stream.write(data):
            raise RuntimeError("Аудиовыход прервался: buffer underflow")


class WavPlayback:
    def __init__(self, path):
        self.path, self.error, self.thread = path, None, None

    def start(self):
        def run():
            try:
                play_wav(self.path)
            except Exception as error:
                self.error = error
        self.thread = threading.Thread(target=run)
        self.thread.start()

    def finish(self):
        if self.thread:
            self.thread.join(timeout=30)
            if self.thread.is_alive():
                raise RuntimeError("Подача WAV не завершилась за 30 секунд")
        if self.error:
            primary_error = sys.exception()
            if primary_error is not None and primary_error is not self.error:
                raise BaseExceptionGroup(
                    "Ошибка проверки и ошибка подачи аудио",
                    [primary_error, self.error],
                )
            raise self.error
