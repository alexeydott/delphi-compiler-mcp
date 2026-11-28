# DPT: проекты, линтинг, бинарники и ссылки

Исходники: [WladiD/WDDelphiTools](https://github.com/WladiD/WDDelphiTools/tree/master/Projects/DPT), проверенная ревизия `77031d711447d9c3da7d3e8552763fa851a3448d` (DPT 1.7). Локально: `D:\tools\WDDelphiTools\Projects\DPT\Source\DPT.dproj`; сборка Win64/Release выбранной Delphi 23.0 выполнена. Отдельная зависимость [SlimForDelphi](https://github.com/WladiD/SlimForDelphi), проверенная ревизия `12b61b1f86b9f7636fc3815c010d22204ff64387`, обычно лежит рядом с WDDelphiTools. Остальные библиотеки — submodules WDDelphiTools. Для длинных Windows cache paths bootstrap передаёт `git -c core.longpaths=true` только своим Git-процессам и submodules; глобальные настройки Git не меняются.

## Установка

```powershell
powershell -ExecutionPolicy Bypass -File scripts/install.ps1 -DelphiPath '<выбранная IDE>'
# Уже установленный EXE для анализа, собственные среды линтера:
powershell -ExecutionPolicy Bypass -File scripts/install.ps1 -DelphiPath '<IDE>' `
  -DptExe '<DPT.exe>' -JavaHome '<Java 21+>' -FitNesseHome '<FitNesse>'
```

Обычная установка собирает DPT из имеющегося `SourcesRoot/WDDelphiTools` или получает закреплённые исходники в личный cache; исходники Slim получаются отдельно. Полный search path проекта сохраняется при добавлении Slim. Адаптация Lint ограничивает его временный Slim server адресом `127.0.0.1`; исходный DPT слушает также внешние интерфейсы. Изменение воспроизводит `dpt_loopback` в `scripts/setup_dependencies.py`. MCP допускает Lint только для собранного таким образом EXE с совпадающим сохранённым SHA-256. Произвольный `-DptExe` подходит для анализа, но не является подтверждённой сборкой линтера.

Установщик при необходимости получает **частный Temurin JRE 21.0.13.1+2** с проверкой SHA-256. Существующая системная Java не заменяется. `JAVA_HOME`/PATH задаются только дочернему DPT. FitNesse берётся из `SlimForDelphi/FitNesse` (JAR + FitNesseRoot); каждый lint-запуск получает собственную копию. Offline требует уже полученные зависимости или явные пути. Состояние/причина отсутствия зависимости записываются в `components.dpt` установленного `INSTALLATION.json`; в MCP доступны `--dpt-exe`, `DELPHI_DPT_EXE`, `DELPHI_DPT_JAVA_HOME`, `DELPHI_DPT_FITNESSE_HOME`.

## Какой инструмент использовать

| Задача | MCP / исходная возможность DPT |
|---|---|
| Конфигурации, текущая конфигурация, output/search paths | `dpt_project_info` вызывает `DProjPrintConfigs`, `DProjPrintCurConfig`, `DProjPrintOutputFile`, `DProjPrintSearchPaths`; проверяет точный выбранный корень IDE через `PrintPath BDSPath`. |
| Собрать и запустить одной командой | `dpt_build_and_run(project, platform, config, arguments, working_directory)`: vendor `BuildAndRun`, ожидание exit code или `no_wait=true` с PID. |
| Перенести окружение сборки | `dpt_export_build_environment(target_directory)`: vendor `ExportBuildEnvironment`, проверка обязательных файлов и частный manifest. |
| Структура отладочной информации RSM | `rsm_backend_info` → `rsm_analyze(file, collection, query)`: reader RsmDesk, отдельный от DCU/source LSP анализ. |
| Открыть unit/строку в IDE | `debug_connect(ide_pid)` → `debug_open_unit(file, line)`: функционал OpenUnit через существующий аутентифицированный ToolsAPI-мост с явным PID. Сначала найти member через LSP, затем передать его строку. |
| Правила структуры/стиля | `dpt_lint(style_file, files)`: vendor `Lint`, собственная `.pas` style + `.Linting.wiki`, результат/число проверок/новые XML. |
| Версия/платформа и зависимости DCU | `dpt_analyze_dcu` / `DcuAnalyze`, без автоматического поиска DCU в чужой IDE. |
| Изменение зависимостей и их порядка | `dpt_diff_dcu` / `DcuDiff`: код 1 означает найденные различия. Тождество исследованных полей не равно тождеству бинарников. |
| Состав EXE/DLL/BPL | `dpt_analyze_executable` / `ExeAnalyze`: учитывать поле `detection` (MAP, TD32, эвристика). |
| Кто использует unit/символ в скомпилированных библиотеках | `dpt_index_dcus` → `dpt_query_dcus`: `unit`, `imports_of`, `imported_by`, `references`, `defined_in`. Индекс отдельный от source lookup. |

У DPT отдельный `McpDebugger`, регистры/дизассемблирование и собственный IDE expert. Этот адаптер использует проверенный IDE debugger, LSP и Autopilot для уже покрытых задач. Не подключать два отладчика к одному процессу. В upstream OpenUnit IDE выбирается эвристически по процессу/порту; здесь используется точный PID и существующий защищённый bridge. Пакет DptIdeExpert и его отдельный Slim listener для этого маршрута не требуются.

Шаблон TaifunUnitStyle содержит правила конкретной организации; агент выбирает стиль проекта, а не применяет его ко всем Pascal-файлам. Линтер не форматирует исходники. `passed=false` с выполненными assertions — найденные нарушения; отсутствие Java, пустой набор assertions, исключения FitNesse, таймаут или неполные XML — ошибка выполнения. Проверять stdout/exit code вместе со свежими XML и счётчиками.

## Build management и CI/CD

`dpt_build_and_run` принимает абсолютный `.dproj`, явные platform/config и массив `arguments`. Рабочая папка по умолчанию — папка проекта. `only_if_changed=true` использует штатный DPT incremental check. Проектные build hooks и `.DptAiWorkflow` могут выполняться: применять к выбранному доверенному проекту. Базовые `compile/build` остаются предпочтительными для структурированных compiler diagnostics; BuildAndRun полезен как единая операция сборки и запуска.

Установщик воспроизводимо адаптирует DPT: Windows `CommandLineToArgvW` на входе, корректное quoting при запуске, явная рабочая папка и сохранение exit code. Проверены пробелы, Unicode, пустой аргумент, кавычка и завершающий backslash. **Сам Delphi `ParamStr` имеет ограничения обработки пустых аргументов и кавычек**; контракт target-приложения определяется его parser. Для точных Windows argv в приложении использовать соответствующий parser, а не предполагать, что адаптер меняет RTL target.

Фактический PID записывается только после успешного CreateProcess; ошибка создания процесса не получает `runtime_exit_code`. При ожидании `runtime_exit_code` — код приложения; ненулевой код даёт `success=false`. При `no_wait=true` возвращается `process_id`, stdout/stderr target направлены в NUL, stdin также закрыт. Полученный PID не доказывает, что процесс всё ещё жив. После timeout проверить результат сборки/процессы и логи; автоматический повтор запуска запрещён. DLL/BPL запускать через настоящий host, не через BuildAndRun.

`dpt_export_build_environment` требует новый абсолютный каталог вне Git и выбранной IDE. DPT копирует compiler/runtime файлы, шаблоны и экспортирует HKCU/HKLM выбранной BDS-версии. Адаптация берёт числовую версию из выбранного toolchain и правильное registry view, а не из последнего компонента пути IDE. Проверяются dcc32/dcc64, DPT, template, registry exports и init BAT; `delphi-mcp-export.json` фиксирует источник, размер и состав. Эти данные могут содержать частные machine paths и лицензируемые файлы: хранить локально, не коммитить/публиковать. На destination требуется действующая лицензия и проверка путей/сборки. MCP **не импортирует registry, не запускает elevation и не объявляет destination готовой**; `destination_validated=false`, `activation_required=true` сохраняют это различие.

## RsmDesk для агента

Собираются vendor GUI `Projects/RsmDesk/Source/RsmDesk.dproj` и собственный `DelphiMcpRsmInspector`, использующий тот же `TRsmReader` из WDDelphiTools. Vendor reader не копируется в этот репозиторий. `--rsm-exe` / `DELPHI_RSM_INSPECTOR_EXE` переопределяет inspector, реальные пути обеих программ возвращает `rsm_backend_info`. GUI собран; его интерактивное использование не является автоматизированной GUI-проверкой. Для GUI-автоматизации нужен Autopilot-инструментированный вариант; headless анализ доступен сразу.

1. Собрать нужную конфигурацию с remote debug symbols (`DCC_RemoteDebug=true`); сохранить EXE/DLL/BPL и соответствующий `.rsm` рядом. Один TDS без RSM этот reader не разбирает.
2. `rsm_analyze(file=<module>, collection="summary")` показывает число процедур, типов, enums, импортов и source files.
3. `collection="procedures", query="TMyClass.Execute"` возвращает процедуру и locals; `types` — members/properties; `enums`, `imports`, `sources` — соответствующие записи. `global` требует точное имя. Для больших списков использовать `offset/limit` и `nested_offset/nested_limit`, лимит до 200.
4. Сопоставить с source LSP, MAP и stack/evaluator настоящего debugger. SHA-256 модуля/RSM фиксируются и проверяются после чтения; это обнаруживает изменение файлов, но **не доказывает соответствие sidecar конкретной сборке** (`matching_build_verified=false`).

Результат — `static_debug_metadata`, `approximate=true`, без runtime values. Нулевые offset/size могут означать unresolved procedure; `sourceLinkToken` — opaque token, type index и member stream offset принадлежат разным доменам. Legacy global lookup содержит 32-bit metadata и не является достоверным Win64 runtime address. Не ставить breakpoint по такому числу без подтверждения module base и символов. Реальные Win32/Win64 tests проверяют процедуры/locals, members, enums, imports, sources, paging и неизвестный global; malformed/missing sidecars, timeout и изменение файла возвращают ошибку.

## Протокол dpt://

Установщик регистрирует **HKCU\Software\Classes\dpt** для выбранного профиля Delphi. Повышение прав не требуется. Старую пользовательскую регистрацию сохраняет в `dpt-protocol-before-*.reg` рядом с профилем; восстановить можно импортом этого конкретного backup. `-NoRegisterDptProtocol` оставляет протокол без изменения; compiler-only установка его не регистрирует.

`dpt_make_url(file=<absolute>, line=42, ide_pid=<optional>)` формирует экранированную ссылку, например `dpt://openunit/?file=D%3A%5CWork%5CMyUnit.pas&line=42`. Она открывает локальный Pascal-файл через ToolsAPI выбранной установки. При отсутствии discovery запускается её IDE, при нескольких живых IDE указать `ide_pid`; после таймаута открытие не повторяется автоматически. Восстановленный bridge проверяет реальную installation identity. Ссылки не запускают сборки, команды, произвольные URI или проекты вместо текущего проекта.

Совместимый параметр `member=TMyClass.Execute` ищет единственную реализацию в disk source; для перегрузок и несохранённого текста сначала использовать LSP и ссылку с точной `line`. Ссылки нужно получать через builder/URL-encoding, особенно при пробелах, кириллице, `+` и `#`. Результат/ошибка обработчика сохраняется в `%LOCALAPPDATA%/delphi-compiler-mcp/logs/dpt-url-*.json`. Зарегистрированная команда содержит путь к конкретному профилю и `--` перед URI; аргументы URI не подменяют выбранную установку.

Проверки и сравнение возможностей: [TESTING.md](TESTING.md), [VALIDATION.md](VALIDATION.md). Бинарный индекс и эвристические результаты не заменяют разрешение перегрузок компилятором, проверку source revision и реальную сборку.
