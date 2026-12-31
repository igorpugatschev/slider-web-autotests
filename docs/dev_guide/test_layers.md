# Lifecycle Layers

Lifecycle layer описывает происхождение и статус тестового контракта. Он не
выбирает окружение: локальный runner для любого layer всегда запускает pytest
против `https://staging.example.internal` с `TEST_ENV=stage`.

## Четыре lifecycle layer

| Layer | Назначение |
| --- | --- |
| `prod_regression` | Принятый контракт, подтверждённый для production baseline. |
| `stage_delta` | Новый или изменённый контракт из разницы `prod..stage` до release conversion. |
| `known_issues` | Принятый известный дефект с одним `xfail(strict=True)` и полными metadata. |
| `quarantine` | Доказанно flaky сценарий, вынесенный в отдельный non-blocking прогон. |

Markers `framework`, `ui`, `ai` и другие orthogonal: они дополняют lifecycle
layer, но не заменяют его и не определяют URL.

`adversarial` и `rate_limit` также являются ортогональными markers. Они не
образуют дополнительные lifecycle layers. `adversarial` отмечает проверки,
которые могут изменять данные, создавать повышенную нагрузку или отправлять
рискованные payload. `rate_limit` является более строгим подмножеством и
требует отдельного подтверждения запуска.

## Registry и migration

`config/test_layers.yaml` — единственный registry. Побеждает наиболее
специфичный selector: parameter instance, затем функция, затем файл. Равная
специфичность является ошибкой.

Новый product test сначала остаётся `stage_delta`; перенос в
`prod_regression` делается только после release conversion. Первый inventory
run не назначает lifecycle layer автоматически: `unclassified` — состояние
migration review, требующее human decision.

`known_issues` требует `issue_id`, `severity`, `owner`, `release_decision`,
`review_by` и ровно один `xfail(strict=True)`. Для `stage_delta` xfail также
допустим только strict, с теми же issue metadata и с
`raises=ExpectedStageDefect` либо subclass из `utils.test_layer_contracts`.
Тело такого теста должно поднимать typed exception только на узком известном
stage-дефекте. Transport errors, skips, cleanup failures и любые unrelated
assertions не должны попадать под xfail. `prod_regression` и `quarantine`
xfail не допускают.

## Команды

```bash
.venv/bin/python scripts/test_layer_inventory.py --check
.venv/bin/python scripts/run_test_layer.py --layer prod_regression
.venv/bin/python scripts/run_test_layer.py --layer stage_delta
.venv/bin/python scripts/run_test_layer.py --layer known_issues -- -rxX
.venv/bin/python scripts/run_test_layer.py --layer quarantine

Опциональный evidence-режим `--runtime-evidence-owner-dir` вместе с
`--runtime-evidence-receipt-name` сохраняет canonical non-credit transcript:
хеш argv, санитизированные ограниченные stdout/stderr, rc и counters только из
pytest attestation. Отсутствующая или повреждённая attestation получает
`EVIDENCE_INTEGRITY_GAP`; rc сам по себе не означает PASS. Обычный CLI без этих
двух параметров не меняется. Файлы создаются только в заранее подготовленном
ignored task-owned каталоге, без перезаписи.

Для permanent `stage_delta` node evidence-режим создаёт
`CREDITED_STAGE_BASELINE_RECEIPT`, только если exact непустой набор nodes
полностью выполнен и прошёл без fail, skip, collection error или stream error.
Такой receipt имеет scope `current_stage_baseline`: он разрешает Controller-у
учесть permanent node и terminal runtime после отдельной связи с принятым
oracle и актуальным source snapshot. Он не переводит node в `prod_regression`,
не подтверждает release/production baseline и сам не выдаёт числовой или
product credit (`credit: 0`, `product_pass_implied: false`). Closed schema:
`config/schemas/permanent-runtime-receipt.schema.json`.

Если runner получил selector parametrized-функции без suffix, child attestation
может вернуть несколько exact expanded node IDs вида `selector[param]`.
Validator принимает их только при полном двунаправленном соответствии: каждый
actual node принадлежит ровно одному запрошенному selector, и каждый selector
дал минимум один actual node. Sibling-prefix, лишний node, пропавший selector и
изменение уже expanded selector отклоняются как `EVIDENCE_INTEGRITY_GAP`.
```

Для migration-only inventory, когда известны только `unclassified` nodes:

```bash
.venv/bin/python scripts/test_layer_inventory.py --write-report --allow-unclassified
```

`--check` не разрешает unclassified, invalid metadata или orphan rules.
Runner загружает локальный `.env` без вывода значений, затем принудительно
задаёт `PYTHON_DOTENV_DISABLED=1`, `TEST_ENV=stage` и URL olddev. У runner нет
production option: `BASE_URL` и `UI_BASE_URL` всегда указывают на olddev. Нет и
поддержки xdist/параллельного pytest. Runner очищает
унаследованный `PYTEST_ADDOPTS` и не принимает forwarded `-m`/`--markexpr`,
`-o`/`--override-ini`, `-n`/`--numprocesses`, `--dist` и `-p` plugin options.
Также запрещены `-c`, `--rootdir`, `--confcutdir`, `--noconftest` и
`--disable-plugin-autoload`. Reporting arguments, например `-rxX`, остаются
допустимыми.

### Временный runtime-probe

Task-scoped probe хранится в ignored `.reports` управляющего процесса и не
становится постоянным pytest node. Запускайте его только через штатный runner:

```bash
PYTHON_BIN="$(./scripts/resolve_venv_python.sh .)"
"$PYTHON_BIN" -m scripts.runtime_probe_runner \
  --probe-file /absolute/path/to/test_feature_probe.py \
  --package-file /absolute/task-owned/path/dispatch-package.json \
  --envelope-file /absolute/task-owned/path/ephemeral-envelope.json \
  --envelope-sha256 '<sha256 canonical envelope bytes>' \
  --framework-base-sha '<exact git HEAD>' \
  --run-identity '<exact attempt/run identity>' \
  --task-owner-dir /absolute/task-owned/path \
  -- --browser chromium -q
```

Runner проверяет до pytest, что probe, package и envelope являются task-owned
regular nonsymlink files; envelope имеет closed schema и canonical UTF-8 JSON,
не истёк и совпадает по envelope/package/probe SHA, framework base SHA и run
identity. Live execution разрешает только envelope schema v2 с точными claims
`deployment_premise=USER_ATTESTATION`,
`reviewed_execution_intent=CONTROLLER_REVIEWED_ONE_ATTEMPT` и
`product_pass_implied=false`. Schema v1 остаётся допустимой только для
collection-only аудита и не авторизует live запуск.

`reviewed_execution_intent` является только integrity/audit metadata и не
является криптографической авторизацией. Plugin descriptor-safe повторно читает
envelope и package bytes, проверяет lifecycle/exact collection и предоставляет
probe read-only fixture
`ephemeral_runtime_context` с тремя authorization claims, `run_identity` и
`envelope_sha256`. Прямой pytest является поддерживаемым ручным интерфейсом и
получает явный статус `NON_CREDITED_DIRECT_RUN`.

Pytest plugin через hooks формирует отдельную guarded machine-readable child
attestation: expected/actual exact node set, collected/executed/passed/failed/
skipped/errors и все envelope/package/framework/run/intent bindings. Runner
descriptor-safe перечитывает её и отклоняет missing, malformed, partial или
несогласованные counters. `rc=0` сам по себе никогда не означает PASS:
all-skipped, `executed=0`, errors или nonzero pytest return code дают non-PASS.
Неполная/mismatched collection проверяется до credited write и вообще не
создаёт `CREDITED_RUNNER_RECEIPT`.

Только штатный runner после HEAD match, descriptor-safe проверки
envelope/package/probe/attestation, environment preflight, exact collection и связанного
pytest invocation создаёт новый task-owned canonical
`CREDITED_RUNNER_RECEIPT`. Receipt связывает все SHA, run identity, reviewed
intent, attestation counters, checks и result classification. Ошибка до завершения проверок receipt
не создаёт. Receipt — process/audit provenance, а не доказательство
криптографической неforgeability для arbitrary local code того же пользователя.
Receipt является revalidatable immutable execution snapshot: повторная
валидация допустима и не означает новую попытку. Attempt consumption ведёт
внешний pilot ledger, а не stateless receipt validator.

Затем runner материализует копию под
`tests/ui/.runtime-probes/`, поэтому pytest автоматически загружает корневые
API fixtures и `tests/ui/conftest.py`. Plugin повторно читает те же guarded
bytes, требует exact collected node set и ровно один lifecycle, pyramid layer и
primary component. Envelope применим только к ignored runtime nodes и не может
переопределить tracked registry. Копия удаляется после любого результата. В самом probe нельзя
объявлять `pytest_plugins`, менять `rootdir` или вручную импортировать
`conftest`.

Guarded input contract поддерживается только на платформах с `O_NOFOLLOW`,
`O_DIRECTORY` и `dir_fd` для `os.open` (macOS/Linux). Task-owner root и каждый
промежуточный каталог открываются отдельно относительно уже проверенного
родительского descriptor через `O_RDONLY|O_DIRECTORY|O_NOFOLLOW`; вся цепочка
descriptor-ов удерживается до завершения чтения и проверки. Конечный файл
открывается относительно последнего directory fd через
`O_RDONLY|O_NOFOLLOW`. Для каждого каталога и файла `fstat` проверяет тип,
точного owner, запрет group/world write и неизменность `(dev, ino)`; файл
дополнительно требует `nlink == 1` и size bound. Bytes и SHA получаются из
одного final descriptor без повторного pathname read. Абсолютный, пустой,
`.`/`..`, backslash/mixed или traversal-компонент завершают preflight
fail-closed. Так же отклоняются symlink/hardlink, необычный тип, чужой owner,
небезопасные permissions, смена descriptor identity или файл больше 8 MiB.
Windows runtime этой security-границей пока не поддерживается.

Threat model: arbitrary code от того же OS user находится вне scope; secret
trust root отсутствует. Product mutation safety обеспечивают fixture ownership,
resource cleanup и test guards, а не plugin secrecy или metadata receipt.

Ephemeral classification и authorization context записываются как framework
audit, но не являются product verdict. Они отделяют пользовательскую premise и
Controller-разрешение одной попытки от результата продукта. Classification записывается с
`permanent_credit: false`: она не добавляет permanent node и не меняет метрики
автоматизации. `--allow-unclassified-test-layers` остаётся только механизмом
collect-only inventory migration; live runner его не передаёт, а runtime pytest
с этим флагом завершается ошибкой.

## Adversarial gate

Обычный runtime не выполняет tests с marker `adversarial` или `rate_limit`.
Когда test дошёл до plugin deselection, pytest сообщает его как `deselected`;
full adversarial files с module-level physical guard могут завершиться safe
`skipped` ещё до применения markers. Это ограничение не применяется к
`--collect-only` и structured inventory: аудит должен видеть все nodes, даже
когда их запуск запрещён.

Adversarial runtime разрешается только через runner и требует одновременно:

- `--include-adversarial`;
- хотя бы один точный `--adversarial-selector`;
- `--confirm-isolated-data`;
- положительный `--max-adversarial-nodes`;
- `--include-rate-limit` для tests с marker `rate_limit`.

Selector должен быть относительным pytest path/nodeid внутри `tests/`,
начинаться с файла `test_*.py` и не содержать traversal, управляющие символы
или pytest options. Значения вида `--base-url=...`, `-n2`, `-pno:...`,
абсолютные пути и `tests/../...` отклоняются до построения subprocess argv.

Пример подготовки команды без запуска:

```bash
.venv/bin/python scripts/run_test_layer.py \
  --layer stage_delta \
  --include-adversarial \
  --adversarial-selector 'tests/test_security_xss.py::test_xss_payload' \
  --confirm-isolated-data \
  --max-adversarial-nodes 1 \
  --dry-run
```

Runner передаёт pytest только явно перечисленные selectors, устанавливает
`ADVERSARIAL_DATA_SCOPE=isolated`, добавляет внутренний physical runtime
sentinel `SLIDER_TEST_LAYER_ADVERSARIAL_RUNTIME_SENTINEL` и сохраняет
фиксированную цель `https://staging.example.internal`. Node cap вычисляется после
штатного отбора lifecycle `-m`, `-k` и других collection deselection hooks, то
есть ограничивает реально остающиеся к исполнению adversarial nodes.

## Граница гарантии

Единственный поддерживаемый execution path для adversarial runtime —
`scripts/run_test_layer.py`. Именно runner является обязательной границей
безопасности: он фиксирует olddev, очищает `PYTEST_ADDOPTS`, запрещает xdist и
изменение plugin/config, валидирует selectors и не запускает subprocess без
полного opt-in.

Project plugin загружается через `pyproject.toml` и защищает raw pytest, пока
plugin активен. В этом режиме он требует полный opt-in,
`ADVERSARIAL_DATA_SCOPE=isolated`, точные `TEST_ENV=stage`,
`BASE_URL=https://staging.example.internal` и `UI_BASE_URL=https://staging.example.internal`;
он также останавливает xdist и переданные попытки изменить target или
plugin/config. Обычный `--noconftest` не отключает явно загруженный project
plugin и завершается stop gate.

Physical sentinel является третьим слоем защиты и находится в самих
adversarial tests через `utils.test_layer_contracts.adversarial_runtime_guard`.
Для full adversarial files guard вызывается на module level; для mixed files
он ставится декоратором только на конкретные adversarial functions.
`--collect-only` всегда разрешён, чтобы inventory видел node. Runtime без
sentinel делает safe skip до test body даже при raw запуске с
`-p no:utils.pytest_test_layers`. Runner передаёт sentinel только при
`--include-adversarial`; обычные layer-прогоны удаляют inherited sentinel из
окружения.

Раннер сам добавляет `-o testpaths=tests`, поэтому guard вырезает ровно эту пару
аргументов (`_without_runner_override`) и только при выставленном sentinel:
любая другая `-o`-опция или та же пара без sentinel остаются обходом и
завершаются stop gate. Без этого исключения санкционированный adversarial-прогон
блокировался собственным guard-ом.

Граница честная, а не криптографическая: процесс пользователя контролирует
argv, environment и Python-код, поэтому намеренный локальный bypass всё ещё
может подделать sentinel или изменить файл. Такой запуск не является
поддерживаемым QA execution path. Defense-in-depth здесь нужен для защиты от
случайного raw pytest и plugin-disabled запуска, а не для противодействия
владельцу процесса.

Превышение cap при активном plugin завершает collection с
`ADVERSARIAL NODE BUDGET EXCEEDED`. Само наличие marker или переменной
окружения не является разрешением на запуск.
