# Установка и выбор Delphi на другой машине

При первой установке агент задаёт один вопрос: **«Какую версию Delphi использовать и где находится корень этой IDE? Если установлено несколько версий, какую выбрать для этого проекта?»** Полученный ответ является выбором пользователя. Не переносить `D:\Embarcadero RAD Studio\23.0` или `D:\tools` с авторской машины как универсальные пути. При обычной работе повторный вопрос не нужен: использовать сохранённую установку, пока пользователь не выбрал другую.

Версию BDS установщик проверяет по `bin/rsvars.bat`, а не по имени папки. Поэтому Delphi 12 может находиться, например, в `C:\Dev\RAD Studio`, без подкаталога `23.0`. Для смены IDE повторить установку с новым путём; установщик обновит команды MCP и пути в установленном навыке, не изменяя пользовательский PATH и регистрации других версий.

## Один вход для пользователя и агента

Нужны Windows, лицензированная Delphi с нужными Win32/Win64 toolchain, Python 3.10+ и Git для получения отсутствующих исходников. Python/Git установлены в среде большинства кодовых агентов; если их нет, установить из [Python](https://www.python.org/downloads/windows/) и [Git for Windows](https://git-scm.com/download/win). Не выполнять команду `python` из Windows Store alias вместо рабочего интерпретатора.

```powershell
git clone https://github.com/alexeydott/delphi-compiler-mcp
Set-Location .\delphi-compiler-mcp
# Подставить путь, выбранный пользователем:
.\install_mcp_server.bat -DelphiPath 'C:\Dev\RAD Studio' -DelphiVersion '23.0'
```

Без `-DelphiPath` установщик покажет обнаруженные IDE и спросит путь/номер. Агенту лучше сначала получить ответ пользователя в чате и передать явный аргумент. `-DelphiVersion` необязателен, но позволяет отвергнуть ошибочную пару версии и каталога.

Установщик создаёт `.venv`, устанавливает MCP, обнаруживает зависимости, при необходимости получает закреплённые upstream-исходники и собирает их выбранной IDE. Затем собирает пакет ToolsAPI и **64-битный помощник паузы**, размещает их вместе в каталоге с хешем содержимого и регистрирует пакет только для BDS 23.0. Устанавливает навык и автоматически регистрирует MCP, если найден Codex CLI. Для другого клиента выдаёт готовый `mcp_config.json`.

**Пакет IDE сейчас проверен для BDS 23.0 / Win32 IDE.** Для другой выбранной версии не подменять её 23.0: использовать `-CompilerOnly` для компилятора/LSP либо сначала портировать и проверить пакет отладчика под её ABI. Компиляторы, наличие целевых платформ и возможности LSP проверяются по фактической установке.

Полезные параметры:

| Параметр | Назначение |
|---|---|
| `-IdePath` | Синоним `-DelphiPath`. |
| `-Offline` | Использовать существующие установки/закреплённые checkout, без скачивания. |
| `-SourcesRoot` | Где искать соседние `delphi-autopilot`, `DelphiRefactoringLight`, `EurekaLog7`. По умолчанию — родитель checkout MCP. |
| `-LookupHome`, `-AutopilotExe`, `-EurekaLogPath`, `-RefactoringRoot` | Явные пути к уже установленным средствам. Ошибочный явный путь lookup/Autopilot не заменяется случайной установкой. |
| `-BridgeDirectory` | Общий абсолютный каталог discovery для IDE и MCP. |
| `-NoRegisterCodex` | Только файлы/пакет/универсальная конфигурация, без изменения регистрации Codex. |
| `-IndexStdlib` | Создать отсутствующий полный индекс исходников выбранной IDE. Это отдельная длительная операция. Существующая библиотечная база сохраняется. |
| `-CompilerOnly` | Без регистрации пакета IDE; выбранная версия используется для сборки и LSP. |

Полный RTL-индекс по умолчанию не создаётся. Проектный lookup/LSP работает после `lsp_index_workspace`; для CLI-поиска библиотечного API выполнить `library_index_command` из отчёта установки. Не принимать отсутствие индекса за отсутствие объявления. Для индексации используется FTS5, без обязательного Ollama. Не запускать несколько индексаторов одной базы.

## Откуда брать средства

| Средство | Источник и установка | Роль |
|---|---|---|
| Delphi | Собственная установка/лицензия Embarcadero. Путь и версию выбирает пользователь. | DCC/MSBuild, RTL/VCL/FMX, ToolsAPI и штатный `bin/DelphiLSP.exe`. |
| delphi-lookup | Использовать [fork alexeydott/delphi-lookup](https://github.com/alexeydott/delphi-lookup); [JavierusTk](https://github.com/JavierusTk/delphi-lookup) — исходный upstream. Установщик сначала ищет `IDE/tools/delphi-lookup`, затем соседнюю установку; при отсутствии получает закреплённую ревизию fork с submodules и собирает три проекта в приватном каталоге. Нужны `sqlite3.dll`, `vec0.dll` и для hybrid каталог `LSP/*.py`. | CLI, самостоятельный индексный LSP и hybrid: native DelphiLSP + фоновые проектные индексы + read-only библиотечная база. |
| Autopilot | Только [официальный репозиторий](https://github.com/GabrielOnDelphi/Autopilot-for-Delphi) или [официальные releases](https://github.com/GabrielOnDelphi/Autopilot-for-Delphi/releases). Установщик может собрать `Source/McpServer/Autopilot.Mcp.dproj`. | GUI-сценарии, RTTI, диалоги и проверки результата. Исполняемый MCP backend и bridge внутри тестируемого приложения — разные части. |
| DelphiRefactoringLight | [fork alexeydott](https://github.com/alexeydott/DelphiRefactoringLight), [upstream jaenicke](https://github.com/jaenicke/DelphiRefactoringLight). Читать README выбранного checkout; для D12 у этого fork есть `install_D12.cmd` / `install.cmd 23.0`. Не запускать без аргумента установщик, по умолчанию выбирающий другую IDE. | Необязательный IDE expert с семантической проверкой кандидатов. Наш native LSP-мост не требует установки этого expert. Установщик MCP обнаруживает/получает его исходники для справки, но не меняет его регистрацию/горячие клавиши. |
| EurekaLog | [Официальная загрузка](https://www.eurekalog.com/downloads_delphi), полная версия — через личный кабинет владельца лицензии. Выбрать поддержку нужной Delphi; для BDS 23.0 установленная интеграция называется `Packages/Studio29`. | Встраивание runtime/options/debug data, отчёты об ошибках и инструменты анализа. Сторонние лицензионные установщики автоматически не запускаются. |
| EurekaLog Tools Pack | На той же официальной странице есть отдельный бесплатный Tools Pack. Указать фактический корень с `Bin`/`Bin64`. | ModuleInformer, ThreadsSnapshot и другие утилиты без компиляторной интеграции. Состояние `tools_only` не означает возможность `eurekalog_prepare/postprocess`. |
| FastMM, если штатной диагностики недостаточно | [FastMM5](https://github.com/pleriche/FastMM5), для соответствующих старых проектов [FastMM4](https://github.com/pleriche/FastMM4). Это отдельная необязательная замена менеджера, не часть штатного режима MCP. | Расширенные allocation/free stacks, guards и проверки повреждения. См. [сценарии без EurekaLog](DEBUG_WITHOUT_EUREKALOG_RU.md). |

URL и правила выбора ревизий находятся в `scripts/setup_dependencies.py`. Для lookup при загрузке разрешается опубликованный `main` форка в конкретный SHA; он сохраняется в `dependencies/source-lock.json` и в `resolved_sources` отчёта. Offline использует записанный SHA и не угадывает ветку. Поэтому новые изменения main подхватятся после их публикации; незакоммиченные файлы с другой машины не считаются опубликованной версией. Для остальных исходников заданы фиксированные ревизии. Существующие пользовательские установки/репозитории не обновляются и не сбрасываются: `acquisition=existing`, `source_revision=null` честно отличают их от управляемой сборки.

Полученные исходники и локальные сборки хранятся в `%LOCALAPPDATA%/delphi-compiler-mcp/dependencies`; они не включаются в Git этого MCP. Каталог бинарников управляемого lookup включает SHA исходников и выбранную IDE, поэтому обновление не перезаписывает EXE активного старого сеанса. Для lookup установщик создаёт только необходимый alias **сгенерированного** `.res`, не меняя Pascal-исходники. Лицензии каждого upstream остаются применимыми; в частности Autopilot нужно получать от его автора, а не перепубликовывать вместе с MCP.

Для обновления уже установленного lookup читать README выбранной ревизии fork: `git clone --recurse-submodules https://github.com/alexeydott/delphi-lookup.git`, затем `Tools/build-local.ps1 -DelphiRoot '<выбранная IDE>' -InstallDir '<lookup-home>' -Install`. Не запускать с авторскими путями по умолчанию на другой машине. Vendor-скрипт сохраняет предыдущие бинарники и не заменяет базу символов. MCP-bootstrap отмечает `hybrid_available` только при наличии Python-части рядом с EXE. Для hybrid нужен Python 3.11+; мост задаёт абсолютный `DELPHI_LOOKUP_PYTHON`, не ищет другой Python на PATH.

## Что получает агент после установки

Конкретные пути печатаются в конце установки. Они также находятся в:

- `%LOCALAPPDATA%/delphi-compiler-mcp/active-installation.json` — активный выбор IDE/компонентов;
- `%LOCALAPPDATA%/delphi-compiler-mcp/installations/<hash>/dependencies.json` и `mcp_config.json` — отдельный профиль выбранного корня IDE;
- `%USERPROFILE%/.codex/skills/delphi-compiler-mcp/references/INSTALLATION.json` — те же данные рядом с навыком.

Установленная копия инструкций получает реальные пути этой машины. Шаблоны в Git и пример `mcp_config.json` не переписываются под каждого пользователя. Приоритет выбора IDE: явный аргумент, `DELPHI_PATH`, сохранённая установка, затем старый совместимый пример по умолчанию. На новой машине агент не должен полагаться на последний вариант.

1. Прочитать `INSTALLATION.json`, `AGENTS.md`, схемы `tools/list`.
2. Проверить `toolchain_info`: корень, `ide_version`, компиляторы и доступность проверенного пакета.
3. Перезапустить только выбранную IDE для загрузки пакета. При необходимости открыть новый клиентский сеанс для MCP.
4. Проверить `debug_discovery_info`, затем `debug_connect(ide_pid=...)` при нескольких IDE. Не читать/публиковать токены discovery.
5. Перед Pascal-правками искать API lookup, читать актуальный исходник и собирать проект. При отсутствии библиотечной базы сначала построить её по записанной команде.

## Краткие маршруты работы

DPT, OpenUnit, Lint и URL-протокол описаны в [DPT_RU.md](DPT_RU.md). Дополнительные параметры установки: `-DptExe`, `-JavaHome`, `-FitNesseHome`, `-NoRegisterDptProtocol`. Обычная установка собирает адаптированный DPT из исходников с отдельными SlimForDelphi/Java 21/FitNesse, регистрирует только пользовательский `dpt://` и сохраняет прежнюю регистрацию. CLI `RECENT/LATEST` не используется для выбора чужой Delphi; каждый project/lint вызов проверяет выбранный root. Профиль содержит реальные пути и SHA-256 линтера. Для исключения блокировок DPT разворачивается в отдельный каталог с хешем бинарника. Глобальные Java/PATH и регистрации других IDE не меняются.

Опубликованный lookup main проверен на ревизии `c5f93a7890ae1618ee468558f6daa5a6dc8dc059`; bootstrap записывает фактически полученный SHA и разворачивает отдельную папку с EXE и `LSP/*.py`. При повторной online-установке разрешается актуальный main; offline требует уже полученную ревизию. Чужие checkout не сбрасываются. Общую базу библиотек не заменять проектным индексом. Отдельный lookup MCP для этого адаптера не нужен.

Codex-регистрация дополнительно задаёт `tool_timeout_sec=300` для `delphi-compiler-mcp` (либо сохраняет большее значение). `scripts/configure_codex.py` обновляет TOML через сохраняющий комментарии parser и атомарную замену. Путь берётся из `CODEX_HOME` либо `%USERPROFILE%/.codex`. Остальные записи MCP не меняются. У других клиентов вручную выставить лимит больше `request_timeout`, возвращаемого hybrid connect. Параметры восстановления и выбор `bin64/DelphiLSP.exe` для больших моделей описаны в [AGENTS.md](../AGENTS.md#hybrid-recovery-and-client-deadline) и [FAQ_RU.md](FAQ_RU.md).

| Задача | Последовательность |
|---|---|
| Сборка | `toolchain_info` → `compile(project, platform, config)` → проверить `success`, диагностические строки и полный лог. |
| Точка останова/локальные | Debug-сборка → `debug_prepare_project` → source breakpoint → `debug_launch` → `debug_wait_for_stop` → stack/evaluate → continue/step. |
| Пауза Win64 | `debug_pause` → дождаться фактического `stopped`. Помощник находится рядом с BPL; отсутствие файла даёт явную ошибку. Остановка может быть в системном break-in потоке без Pascal-строки; выбрать нужный thread для стека/известных выражений. |
| Навигация | `.delphilsp.json` от выбранной IDE → native `lsp_connect` → definition/hover/implementation/completion. Координаты: 0-based, UTF-16. |
| Поиск символов/кандидатов ссылок | `lsp_index_workspace` → lookup backend → workspace symbols/references. Затем проверить кандидатов актуальным исходником и native definition; не выполнять механический rename по совпадению текста. |
| GUI | Подключить `Autopilot.Bridge.Vcl` или `.Fmx`, search path `Source/Bridge`, define `AUTOPILOT`; вызвать `StartBridge` и завершить `StopBridge`. `gui_backend_info` → attach → явный PID → inspect/click/read/assert. Для IDE нужен её отдельный Autopilot IDE bridge. |
| Ошибка вне IDE | EurekaLog prepare/build/postprocess/module-info → воспроизведение → новый отчёт с совпадающими build/symbol IDs. |
| Нет EurekaLog | Штатные breakpoint/stack/evaluator и методы памяти из [отдельной инструкции](DEBUG_WITHOUT_EUREKALOG_RU.md). |

## Реальные службы и права

SCM-тест запускается отдельно: `python scripts/test_scm.py --prepare` печатает manifest; затем из повышенного процесса выполнить `python scripts/test_scm.py --run <manifest>`. Подготовка не требует администратора. Создание служб требует Windows UAC. Elevated worker включает `SeDebugPrivilege` только в собственном токене для доступа к диагностируемой службе; глобальная политика безопасности не меняется.

Тест создаёт только `DelphiMcpTest_<run-id>_*` под `LocalService`, выдаёт ей доступ только к временной fixture и папке отчётов, проверяет Session 0/PID/account, нормальную остановку и код ошибки/report, затем удаляет службы. При зависании сохраняет snapshot и завершает лишь проверенный PID своей fixture. `--cleanup <manifest>` предназначен только для оставшихся служб того же запуска.

Для сырого `StartServiceCtrlDispatcher` callback поток создан Windows, а не `TThread`. В нашем проверенном EurekaLog-сценарии нужны `System.IsMultiThread := True` до запуска dispatcher и явная активация EurekaLog **в service worker**, с восстановлением его прежнего состояния. Не активировать обработчик во всех чужих системных потоках. Без активации тест выявил fallback RTL-handler → `TThread.Synchronize` → зависание, потому что основной поток занят SCM dispatcher. `SvcMgr`-служба требует своего штатного Service profile и собственного сценария.


DPT build management: `dpt_build_and_run` собирает и запускает выбранный EXE одной операцией, `dpt_export_build_environment` экспортирует частное окружение с manifest. RsmDesk: `rsm_backend_info` и `rsm_analyze` читают процедуры/locals/types/imports/source из RSM, с явными ограничениями статических адресов. Установщик собирает DPT, RsmDesk и inspector; `-RsmExe` / `--rsm-exe` / `DELPHI_RSM_INSPECTOR_EXE` задаёт другой inspector. Подробности, аргументы, exit codes, лицензирование экспорта и provenance: [DPT_RU.md](DPT_RU.md).


После обновления пакета перезапустить нужную IDE. Проверенный порядок запуска, RSM, debugger source paths, design packages и диагностика CPU view: [DEBUG_TROUBLESHOOTING_RU.md](DEBUG_TROUBLESHOOTING_RU.md). Для реального проекта в изолированной IDE доступен `scripts/start_test_ide.py --with-user-packages`; стандартный launcher без этого флага предназначен для минимальных fixtures.
