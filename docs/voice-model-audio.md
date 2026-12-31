# Штатное распознавание в редакторе

Параметры `fixture-*` проверяют только интерфейс. Для одного прогона укажите
`SLIDER_VOICE_UI_ARCHIVE` (путь к ZIP с проверенной сборки) и
`SLIDER_VOICE_UI_SHA256` (SHA-256 из квитанции скачивания). Без архива эти
параметры пропускаются. Несовпадение суммы прерывает проверку.
Для проверки передачи, прогресса и повтора после обрыва запускайте параметры
без `fixture-`: они продолжают сетевой запрос браузера даже при заданном архиве.

Для параметра `native` используется `data/voice-weather.wav`. Установите зависимости в окружение проекта: `.venv/bin/python -m pip install -c constraints.txt -e '.[audio]'`.

На macOS используются BlackHole 2ch 0.7.1 и `sounddevice==0.5.6` из optional
группы `audio`. Python-пакет устанавливается внутри `.venv`, macOS-wheel
содержит PortAudio (проверенная версия — V19.7.0-devel).
Транзитивные зависимости `cffi==2.1.1`, `pycparser==3.12` закреплены в constraints.
CoreAudio/CoreFoundation — штатные framework macOS, вызываемые через `ctypes`.
Драйвер нельзя разместить в Python `.venv`; административная установка требует
отдельного разрешения оператора.

Источник драйвера: https://existential.audio/downloads/BlackHole2ch-0.7.1.pkg,
SHA256 `57b540f27a3e29c37e310e01bee0fdfab76733087e47f997ef9dccf851400dcf`.
Установка и проверка:

```sh
brew install --cask blackhole-2ch
brew list --cask --versions blackhole-2ch
.venv/bin/python -c 'from utils.virtual_audio import verify_loopback; print(verify_loopback())'
```

Homebrew — только способ установки системного драйвера, не зависимость
исполняемого теста. Если cask указывает не на 0.7.1, нужна отдельная проверка
новой версии; не считать её автоматически принятой.
Адаптер `utils/virtual_audio.py` выбирает ровно одно устройство `BlackHole 2ch`,
никогда не открывает default PortAudio input/output и проверяет тишину/контрольный
сигнал. Временная смена системного входа разрешается оператором явно:

Установите `SLIDER_QA_ALLOW_DEFAULT_INPUT_SWITCH=1` только на время запуска
`tests/ui/test_editor_voice_model.py::test_voice_model[chromium-native]`.
Не запускайте другие аудиотесты в это время. Вход восстанавливается при выходе;
после принудительного завершения процесса проверьте его в настройках macOS.
Фраза подаётся после «Слушаю», квадрата остановки и `audiostart`.
Для AC1 нужен один вызов `SpeechRecognition.start()` без аргументов. В `speech_trace`
проверьте порядок: `start-call` → доверенный `audiostart` → `blackhole-start` →
доверенный `result` → `phrase-visible`. Тест также проверяет фразу под иконкой,
отсутствие предложения загрузить модель и отсутствие запросов ZIP.
В проверках локальной модели WAV подаётся после появления «Слушаю»:
до этого редактор ещё подключает аудиовход. Эти проверки не подтверждают AC1.
Ошибку `network` учитывайте отдельно от успешного распознавания.
