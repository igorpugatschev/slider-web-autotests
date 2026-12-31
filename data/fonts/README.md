# Тестовые файлы пользовательских шрифтов

Набор разделён на два каталога, чтобы негативные образцы не попадали в
положительные прогоны и в массовую загрузку:

- `positive/` — только файлы, пригодные для успешной загрузки; расширение
  соответствует сигнатуре, каталог таблиц SFNT целый, у семейства есть имя.
- `negative/` — намеренно непригодные образцы для проверки отказов.
- в корне `data/fonts` не должно быть шрифтовых бинарников: гейт
  `framework_tests/test_font_fixture_set.py` это проверяет.

## Положительный набор

Все файлы взяты из официальных источников по зафиксированным commit SHA.
Лицензии лежат в `licenses/` и должны оставаться рядом с бинарными файлами при
распространении набора. Новые шрифты добавляются только из официального
источника с пином commit и лицензией; произвольные/непроверенные файлы в набор
не принимаются.

| Файл | Назначение | Источник | SHA-256 | Лицензия |
| --- | --- | --- | --- | --- |
| `Inter-Italic-Variable.ttf` | Переменный Italic для проверки blob-дубликатов в IDB | Google Fonts `ofl/inter`, commit `e44c4b0` | `acd98e64795781b2058f07b18475e0ecee2a0fe2b42a49e2f9e37d0d6bf66ce6` | `licenses/Inter-OFL.txt` |
| `Inter-Italic-VariableFont_opsz-wght.ttf` | Переменный Inter Italic | Вложение задачи 28746 (метаданные Inter Italic) | `6136f73372fedc37b80fd1a8ec3e21734073ff17376f3672718f186779672e7a` | `licenses/Inter-OFL.txt` |
| `Inter-VariableFont_opsz-wght.ttf` | Переменный Inter Regular для двух styles одного family | Вложение задачи 28746 (метаданные Inter Regular) | `0be2399ea925f1f83ff974764761da9860ec50742ed29a5d4c1ffd0c5c7ac3a8` | `licenses/Inter-OFL.txt` |
| `Lato-Bold.ttf` | Статический полужирный для мульти-начертательного сценария | Google Fonts `ofl/lato/Lato-Bold.ttf`, commit `e44c4b0` | `8a0aace75d33794eece4b28187bfc1df0bbd2888b5d8a56e01788c8d65d16be1` | `licenses/Lato-OFL.txt` |
| `Lato-BoldItalic.ttf` | Полужирный курсив того же семейства | Google Fonts `ofl/lato/Lato-BoldItalic.ttf`, commit `e44c4b0` | `62c1b7f0d2e74b45960154c3520efc337b553db0961bfdc950d5618334596cc8` | `licenses/Lato-OFL.txt` |
| `Lato-Italic.ttf` | Курсив того же семейства | Google Fonts `ofl/lato/Lato-Italic.ttf`, commit `e44c4b0` | `e399c44efe1387100531d26c7e4800c5d12251b890d6654a3098c7c679cb1786` | `licenses/Lato-OFL.txt` |
| `Lato-Regular.ttf` | Статический TrueType, основное начертание | Google Fonts `ofl/lato/Lato-Regular.ttf`, commit `e44c4b0` | `d636e4683231f931eda222d588e944d082bfd3bdba02f928bee461c0f185b251` | `licenses/Lato-OFL.txt` |
| `Manrope-Regular.woff` | Положительный WOFF | Связанный `slider-ai-frontend-landing/public/fonts/Manrope` | `8c90ee5ec2d2c1e9cba8a5da76c40374f5262f7dad1b002676b5c9107e557dda` | `licenses/Manrope-OFL.txt` |
| `Manrope-Regular.woff2` | Положительный WOFF2 | Тот же связанный репозиторий | `2796e69348318ea72bd9de02b5a6f35d9c4627d23ba40fda6aaff464e97cd98b` | `licenses/Manrope-OFL.txt` |
| `NotoSansArabic.ttf` | Нелатинский текст, переменные оси `wght`/`wdth` | Google Fonts `ofl/notosansarabic`, commit `e44c4b0` | `63111b5b2e074dd48cc67692e0a2726d86ee94c1c37fe8598257b7b4e87e869e` | `licenses/NotoSansArabic-OFL.txt` |
| `OpenSans-Variable-wdth-wght.ttf` | Переменный TrueType с осями `wght` 300–800 и `wdth` 75–100 | Google Fonts `ofl/opensans/OpenSans[wdth,wght].ttf`, commit `e44c4b0` | `36643644f318a812aab2d2ed3bb98f8cf0872527f835fe9398d95fe6b9adb878` | `licenses/OpenSans-OFL.txt` |
| `RobotoFlex.ttf` | Переменный TrueType: `opsz`, `wght`, `wdth` и ещё 10 осей | Google Fonts `ofl/robotoflex`, commit `e44c4b0` | `9b523f7d82593df0107173849ebb8c817471a1df4b4fb2c3cbf40cfd810c8281` | `licenses/RobotoFlex-OFL.txt` |
| `SourceSerif4-Regular.otf` | Настоящий OpenType/CFF без переменных осей | Adobe `source-serif` OTF, commit `80d3f88` | `edf160d0d584deee8a3bb2c3371b2a7624ca63580fbe02c57c1f4c91e84d8787` | `licenses/SourceSerif4-LICENSE.md` |
| `SourceSerif4-Regular.ttf` | Статический TrueType для базового сценария | Adobe `source-serif` TTF, commit `80d3f88` | `e5a4ee6a3d87bb9024796be390c6771e2a0eb1883dae25effaf57ca01668e24b` | `licenses/SourceSerif4-LICENSE.md` |

## Негативные образцы

| Файл | Что проверяет | SHA-256 |
| --- | --- | --- |
| `invalid-content.ttf` | текстовый буфер без сигнатуры шрифта | `207746e1022d5b1c565673f4fc0964510682023ca15f852db3c6eff7ff4e08c9` |
| `mismatch-ttf-content-as-otf.otf` | TrueType-содержимое под расширением `.otf` (несовпадение формата) | `d636e4683231f931eda222d588e944d082bfd3bdba02f928bee461c0f185b251` |
| `truncated-font.ttf` | первые 600 байт валидного TTF (усечённый файл) | `a20bec77c1cf2b0dafbf8bc8b40f4e22dc762b4164766c05961480ab40aec289` |

Негативные образцы генерируются из положительных файлов (копия с другим
расширением, усечение, невалидный буфер), поэтому отдельные «повреждённые»
шрифты скачивать не нужно.

## Состояние покрытия

- `tests/test_font_file_validation.py` — API-матрица форматов и отказов
  (включая негативный образец `negative/mismatch-ttf-content-as-otf.otf`).
- `tests/ui/test_editor_font_file_validation.py` — согласованность UI и API.
- `tests/ui/test_editor_custom_fonts.py` — загрузка/применение/сохранение
  `positive/Lato-Regular.ttf`, отказ по несовпадению расширения, восстановление IDB.
- `tests/ui/test_editor_template_custom_font_generation.py` — семейство `Lato`
  из четырёх файлов, шаблон и презентация из шаблона.
- `tests/ui/test_editor_user_fonts.py` — экспорт/импорт, preview, public,
  межконтурное копирование (проверяемые случаи помечены known_issues).
