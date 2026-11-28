# DPT: projects, lint, binaries and links

Source: [WladiD/WDDelphiTools](https://github.com/WladiD/WDDelphiTools/tree/master/Projects/DPT), verified revision `77031d711447d9c3da7d3e8552763fa851a3448d` (DPT 1.7). The local example is `D:\tools\WDDelphiTools\Projects\DPT\Source\DPT.dproj`; it was built Win64/Release with selected Delphi 23.0. The separate [SlimForDelphi](https://github.com/WladiD/SlimForDelphi) dependency, revision `12b61b1f86b9f7636fc3815c010d22204ff64387`, usually resides beside WDDelphiTools. Other libraries are WDDelphiTools submodules. For long Windows cache paths, bootstrap passes `git -c core.longpaths=true` only to its own Git/submodule processes; global Git configuration is preserved.

## Installation

```powershell
powershell -ExecutionPolicy Bypass -File scripts/install.ps1 -DelphiPath '<selected-IDE>'
# Existing analysis EXE and explicit linter dependencies:
powershell -ExecutionPolicy Bypass -File scripts/install.ps1 -DelphiPath '<IDE>' `
  -DptExe '<DPT.exe>' -JavaHome '<Java 21+>' -FitNesseHome '<FitNesse>'
```

Normal installation builds DPT from an existing `SourcesRoot/WDDelphiTools` or obtains pinned source in a private cache; Slim source is acquired separately. Adding Slim preserves the project's full search path. The lint adaptation binds its temporary Slim server to `127.0.0.1`; upstream also listens on external interfaces. `dpt_loopback` in `scripts/setup_dependencies.py` reproduces this change. MCP allows Lint only with this adapted executable and a matching recorded SHA-256. An arbitrary `-DptExe` can serve analysis, but is not a verified linter build.

If needed, the installer obtains a **private Temurin JRE 21.0.13.1+2**, validating SHA-256. System Java is preserved. `JAVA_HOME`/PATH changes apply only to the child DPT. FitNesse comes from `SlimForDelphi/FitNesse` (JAR and FitNesseRoot); every lint run gets a private copy. Offline mode requires acquired dependencies or explicit paths. `components.dpt` in installed `INSTALLATION.json` records availability/reasons. Runtime overrides include `--dpt-exe`, `DELPHI_DPT_EXE`, `DELPHI_DPT_JAVA_HOME` and `DELPHI_DPT_FITNESSE_HOME`.

## Tool selection

| Task | MCP / vendor operation |
|---|---|
| Configurations, current configuration, output/search paths | `dpt_project_info`: `DProjPrintConfigs`, `DProjPrintCurConfig`, `DProjPrintOutputFile`, `DProjPrintSearchPaths`; verifies the exact selected root using `PrintPath BDSPath`. |
| One build/run operation | `dpt_build_and_run(project, platform, config, arguments, working_directory)`: vendor `BuildAndRun`, waited exit code or `no_wait=true` with PID. |
| Export build environment | `dpt_export_build_environment(target_directory)`: vendor `ExportBuildEnvironment`, required-file checks and private manifest. |
| RSM debug metadata | `rsm_backend_info` then `rsm_analyze(file, collection, query)`: RsmDesk reader, separate from DCU/source LSP analysis. |
| Open a unit/line in the IDE | `debug_connect(ide_pid)` then `debug_open_unit(file, line)`: OpenUnit functionality through the authenticated ToolsAPI bridge with an explicit PID. Resolve a member with LSP first. |
| Structural/style rules | `dpt_lint(style_file, files)`: vendor `Lint`, project-specific `.pas` style plus `.Linting.wiki`, result, assertion counts and fresh XML. |
| DCU version/platform/dependencies | `dpt_analyze_dcu` / `DcuAnalyze`, without automatic DCU resolution through another IDE's paths. |
| Dependency/order changes | `dpt_diff_dcu` / `DcuDiff`: code 1 means differences. Equality of inspected fields does not establish binary identity. |
| EXE/DLL/BPL contents | `dpt_analyze_executable` / `ExeAnalyze`: inspect `detection` provenance (MAP, TD32 or heuristic). |
| Compiled unit/symbol users | `dpt_index_dcus` then `dpt_query_dcus`: `unit`, `imports_of`, `imported_by`, `references`, `defined_in`. The binary index is separate from source lookup. |

DPT also has `McpDebugger`, register/disassembly operations and an IDE expert. This adapter uses its tested IDE debugger, LSP and Autopilot for already covered tasks. Do not attach two debuggers to one process. Upstream OpenUnit selects the IDE heuristically by process/port; this route uses an explicit PID and the existing secured bridge. DptIdeExpert and its separate Slim listener are unnecessary here.

TaifunUnitStyle encodes one organization's conventions. Choose the project's style instead of imposing it on all Pascal files. Lint does not format sources. `passed=false` with completed assertions identifies findings. Missing Java, zero assertions, FitNesse exceptions, timeout or incomplete XML identifies execution failure. Check stdout/exit code together with fresh XML and counters.

## Build management and CI/CD

`dpt_build_and_run` accepts an absolute `.dproj`, explicit platform/config and an `arguments` array. Working directory defaults to the project directory. `only_if_changed=true` uses DPT's incremental check. Project build hooks and `.DptAiWorkflow` may execute: use the selected trusted project. Prefer ordinary `compile/build` for structured diagnostics; BuildAndRun provides a combined operation.

The installer reproducibly adapts DPT to parse input with Windows `CommandLineToArgvW`, quote launched arguments correctly, set an explicit working directory and preserve exit status. Tests include spaces, Unicode, empty arguments, quotes and trailing backslashes. **Delphi `ParamStr` itself has limitations for empty arguments and quotes**; the target's parser defines its contract. For exact Windows argv, use an appropriate parser in the application rather than assuming the adapter changes its RTL.

A process ID is recorded only after successful CreateProcess; process-creation failure does not get `runtime_exit_code`. In waited mode that field is the application's exit code; nonzero means `success=false`. With `no_wait=true`, `process_id` is returned and target stdout/stderr go to NUL, with stdin closed. A reported PID does not establish continued liveness. After timeout inspect build results, processes and logs; no automatic replay. DLL/BPL execution requires a real host, not BuildAndRun.

`dpt_export_build_environment` requires a new absolute directory outside Git and the selected IDE. DPT copies compiler/runtime files and templates and exports HKCU/HKLM for the selected BDS version. The adaptation derives the numeric version from the chosen toolchain and uses the correct registry view instead of inferring it from the final IDE path component. Checks cover dcc32/dcc64, DPT, templates, registry exports and init BAT. `delphi-mcp-export.json` records source, size and contents. The payload can contain private machine paths and licensed files: keep it local and uncommitted. The destination still needs a valid license and path/build validation. MCP **does not import registry settings, elevate or certify destination readiness**; `destination_validated=false` and `activation_required=true` preserve that distinction.

## RsmDesk for agents

The installer builds vendor GUI `Projects/RsmDesk/Source/RsmDesk.dproj` and the original `DelphiMcpRsmInspector` using the same WDDelphiTools `TRsmReader`. Vendor reader source is not copied into this repository. `--rsm-exe` / `DELPHI_RSM_INSPECTOR_EXE` overrides the inspector; `rsm_backend_info` returns both programs' actual paths. Building the GUI is not automated GUI acceptance. GUI automation requires an Autopilot-instrumented variant; headless analysis is immediately available.

1. Build the intended configuration with remote debug symbols (`DCC_RemoteDebug=true`); retain adjacent EXE/DLL/BPL and matching `.rsm`. This reader cannot use TDS alone.
2. `rsm_analyze(file=<module>, collection="summary")` reports procedure/type/enum/import/source counts.
3. `collection="procedures", query="TMyClass.Execute"` returns procedures and locals. `types` returns members/properties; `enums`, `imports`, `sources` return their corresponding records. `global` requires an exact name. Page large collections using `offset/limit` and `nested_offset/nested_limit`, up to 200.
4. Correlate with source LSP, MAP and the live debugger's stack/evaluator. Module/RSM SHA-256 hashes are recorded and checked after reading. They detect changed files, but **do not verify that a sidecar belongs to a particular build** (`matching_build_verified=false`).

Results are `static_debug_metadata`, `approximate=true`, without runtime values. Zero offset/size may identify an unresolved procedure. `sourceLinkToken` is opaque; type indices and member-stream offsets belong to different domains. Legacy global lookup contains 32-bit metadata, not a verified Win64 runtime address. Confirm module base and symbols before using a number as a breakpoint address. Actual Win32/Win64 tests cover procedures/locals, members, enums, imports, sources, paging and absent globals. Malformed/missing sidecars, timeouts and changed files produce errors.

## The dpt:// protocol

The installer registers **HKCU\Software\Classes\dpt** for the selected Delphi profile without elevation. It saves the previous user registration in `dpt-protocol-before-*.reg` beside the profile; restore by importing that particular backup. `-NoRegisterDptProtocol` preserves the existing protocol; compiler-only installation does not register it.

`dpt_make_url(file=<absolute>, line=42, ide_pid=<optional>)` creates an escaped link such as `dpt://openunit/?file=D%3A%5CWork%5CMyUnit.pas&line=42`. It opens local Pascal source through the selected installation's ToolsAPI. If discovery is absent, that IDE is started; with multiple live IDEs, specify `ide_pid`. Timeout does not automatically replay opening. A recovered bridge verifies actual installation identity. Links do not run builds, commands, arbitrary URIs or replace the active project.

The compatible `member=TMyClass.Execute` parameter requires one unambiguous implementation in disk source. For overloads or unsaved text, resolve through LSP and use an exact `line`. Use the builder/URL encoding, particularly for spaces, non-ASCII names, `+` and `#`. Handler results/errors are written to `%LOCALAPPDATA%/delphi-compiler-mcp/logs/dpt-url-*.json`. The registered command selects one profile and places `--` before the URI; URI arguments cannot replace that installation.

See [TESTING.md](TESTING.md) and [VALIDATION.md](VALIDATION.md) for checks and capability comparisons. Binary indexes and heuristics do not replace compiler overload resolution, source-revision verification or an actual build.
