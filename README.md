# Delphi Compiler MCP

Local MCP server for **Delphi builds, real IDE debugging, optional EurekaLog diagnostics, LSP navigation and Autopilot GUI scenarios**. Win32/Win64 and remote Linux64 targets support launch, source breakpoints, stepping, inspection and observed pause/resume. Linux requires its selected SDK/PAServer profile. The ToolsAPI package runs in the 32-bit BDS 23.0 IDE.

Start with **[AGENTS.md](AGENTS.md)** for client-independent workflows and the GUI, DLL, console and service scenarios. **[docs/VALIDATION.md](docs/VALIDATION.md)** records what was actually tested and the remaining limits.

For a complete agent investigation, use **[docs/AGENT_WORKFLOW.md](docs/AGENT_WORKFLOW.md)**: isolated lookup indexing, compiler navigation, persistent Debug/F9 instrumentation, autonomous startup dialogs and GUI control, breakpoint inspection, and complementary DPT/RSM/memory diagnostics. `scripts/prepare_agent_project.py` previews/applies project settings without rewriting application startup.

## Install on Windows

`list_build_platforms` reports available Win32/Win64/Linux64 compiler and RTL
payloads in the selected Delphi. Agents must ask for the target unless it is
already selected by the task. Linux64 build/debug setup and actual remote launch
requirements are in [docs/LINUX_DEBUG.md](docs/LINUX_DEBUG.md).

For code search and missing-index recovery, follow
[docs/LOOKUP_SEARCH.md](docs/LOOKUP_SEARCH.md). Installation deploys a dedicated
`delphi-lookup` skill as well as the build/debug skill. It explains MCP scopes,
CLI project/library DBs and Windows sandbox path redirection.

Python 3.10+, Git and a licensed Delphi installation are required. **First ask which Delphi version and IDE root the user wants.** Reuse an explicit choice already made; the example path below belongs to this development workstation and is not a universal default. Detailed setup, dependency sources and usage: **[docs/INSTALL.md](docs/INSTALL.md)**.

```powershell
.\scripts\install.ps1 -DelphiPath 'D:\Embarcadero RAD Studio\23.0' -DelphiVersion '23.0'
```

Without `-DelphiPath`, the installer lists registered versions and asks for a root or list number. It validates the selected version from IDE metadata, reuses installed companions or builds public sources in LocalAppData, creates `.venv`, builds the package and Win64 pause helper, installs the skill and registers Codex when its CLI is available. Lookup uses the [alexeydott fork](https://github.com/alexeydott/delphi-lookup): the managed build pins a reviewed lookup/DelphiAST pair. Use `-UpdateLookup` to build and activate it without replacing existing EXEs or the shared database. See [lookup updates and migration](docs/LOOKUP_UPDATES.md). `-Offline` disables downloads; `-NoRegisterCodex` skips client registration. The native package supports BDS 23.0; another IDE requires `-CompilerOnly` or a separately validated package.

The selected root and discovered component paths are saved in `%LOCALAPPDATA%\delphi-compiler-mcp\active-installation.json`, the installed skill's `references/INSTALLATION.json`, and a generated per-installation `mcp_config.json`. Installed agent references are adapted to those paths. Use that generated configuration for other MCP clients. An explicit path/environment overrides the saved selection. No other workstation's paths need to be copied.

The package/helper are installed together in an immutable hash-specific directory under LocalAppData. Registration changes only the selected, supported IDE's Known Packages. Start/restart that IDE to load the package; a running IDE retains its old package. A fresh client session may be needed to discover newly registered tools.

Normal BDS 23.0 installation also builds and registers the official Autopilot IDE bridge in its own hash-specific directory. `components.ide_autopilot` records the actual package and required restart. `-SkipIdeAutopilot` opts out without unregistering existing packages; compiler-only installation skips it. The IDE bridge and MCP executable do not automatically instrument application projects: use the workflow's Debug configuration and guarded early application startup.

No global Python/PATH/compiler changes are made. Other IDE versions are not registered. `toolchain_info` verifies the selected absolute compiler paths and child-only `rsvars.bat` environment; an invalid selected installation fails instead of using PATH.

To uninstall this tool's debugger and IDE Autopilot registrations, close relevant IDEs, run `.venv\Scripts\python.exe scripts\uninstall_plugin.py --delphi-path '<selected-root>'` and `codex mcp remove delphi-compiler-mcp`. Files, reports, unrelated packages and IDE settings are retained. Previous registrations remain in the per-package backup JSON for deliberate restoration.

## Connect from any MCP client

This is a local Windows MCP server. A client can use it without a Codex-specific plugin: configure the server process, let the client's MCP implementation initialize the session, discover tools, then call them through that client.

1. Install for the user's selected Delphi root as described above. On an existing machine, read `%LOCALAPPDATA%\delphi-compiler-mcp\active-installation.json` first; reuse its `delphi_root`, `python_executable` and companion paths.
2. Import the `delphi-compiler-mcp` entry from the **generated** `%LOCALAPPDATA%\delphi-compiler-mcp\installations\<installation-id>\mcp_config.json` printed by the installer. An identical copy is installed at `%USERPROFILE%\.codex\skills\delphi-compiler-mcp\references\mcp_config.json`, even when Codex registration is skipped. Copy `command`, the complete `args` array and any `env` into your client's equivalent MCP configuration. The generated file uses `mcpServers`; clients with another configuration format need those same process fields in their own format. The repository-root `mcp_config.json` is a development example, not the selected machine's configuration.
3. Use **stdio**, the default transport. The client launches the configured Windows Python process; do not start a separate stdio server in a terminal and expect another client to attach to it. Keep module arguments and paths as separate array items. Preserve `--lookup-database`, `--bridge-dir` and other generated overrides when present. Set the client's tool deadline to at least **300 seconds** for the default hybrid recovery budget, and longer than `lsp_connect.request_timeout` for custom budgets.
4. Start a fresh MCP session after changing registration or installed paths. Through the client's MCP SDK/protocol, initialize the session and request `tools/list`; the currently validated version exposes **75 tools**. Use the returned schemas and the client's actual tool-name prefix. Call `toolchain_info` and verify the selected IDE/compilers before building. [INSTALL.md](docs/INSTALL.md#connect-a-third-party-agent) includes a standalone Python MCP SDK example.
5. Follow [AGENTS.md](AGENTS.md#connect-and-start-a-task) for the first calls and [AGENT_WORKFLOW.md](docs/AGENT_WORKFLOW.md) for a complete investigation. Compilation needs no running IDE. IDE debugging needs the selected IDE with its debugger package loaded; GUI control also needs the appropriate Autopilot bridge in the IDE/application.

Read the generated entry without guessing an installation ID:

```powershell
Get-Content "$env:USERPROFILE\.codex\skills\delphi-compiler-mcp\references\mcp_config.json" -Raw -Encoding UTF8
```

If tools are missing, inspect the client's server startup error, absolute interpreter path and installed package before retrying. If tools exist but no IDE is discovered, use `debug_discovery_info` and `debug_list_ides`; check package loading and the configured discovery directory. A functioning MCP connection does not by itself establish an IDE or application connection. Do not publish discovery-file tokens.

## Configurable discovery and external tools

```powershell
.\scripts\install.ps1 -DelphiPath '<selected-root>' -BridgeDirectory 'D:\MCP\Delphi\bridges'
```

The publisher's priority is `DELPHI_MCP_BRIDGE_DIR`, shared registry setting `HKCU\Software\DelphiCompilerMCP\23.0\BridgeDirectory`, default `%LOCALAPPDATA%\delphi-compiler-mcp\bridges`. Python additionally accepts `--bridge-dir` with highest priority. Use the same directory on both sides. `debug_discovery_info` inspects it; `debug_set_bridge_directory` changes this MCP instance's lookup without moving files. Per-PID files contain secrets and are excluded from publication.

Optional integrations use separate installations; saved component paths precede the legacy development-machine fallbacks below. Acquisition, build pins and licensing are documented in [the installation guide](docs/INSTALL.md).

| Integration | CLI option / environment | Default |
|---|---|---|
| Native Delphi LSP | `--lsp-exe` / `DELPHI_LSP_EXE` | selected Delphi `bin\DelphiLSP.exe` |
| Indexed LSP | `--lookup-home` / `DELPHI_LOOKUP_HOME` | selected Delphi `tools\delphi-lookup` |
| DPT | `--dpt-exe` / `DELPHI_DPT_EXE` | recorded private source-built distribution |
| RsmDesk CLI inspector | `--rsm-exe` / `DELPHI_RSM_INSPECTOR_EXE` | recorded distribution beside DPT/RsmDesk GUI |
| EurekaLog 7 | `--eurekalog-path` / `EUREKALOG_PATH` | `D:\tools\EurekaLog7` |
| Autopilot MCP executable | `--autopilot-exe` / `AUTOPILOT_MCP_EXE` | `D:\tools\delphi-autopilot\Source\McpServer\Win32_Release\Autopilot.Mcp.exe` |

Their source, binaries and licenses are **not bundled**. Autopilot adapter startup is lazy; ordinary compilation does not require a running GUI bridge. EurekaLog uses `Packages\Studio29` for BDS 23.0 and precompiled architecture-specific libraries. `WinSDK` DbgHelp candidates are inspected by actual PE architecture, not folder names. Read the installed vendors' licenses before redistributing dependencies.

## Tools

| Area | Main operations |
|---|---|
| Build | `toolchain_info`, `compile`, `build` |
| Session | `debug_list_ides`, `debug_connect`, `debug_prepare_project`, `debug_launch`, `debug_attach`, `debug_detach`, `debug_disconnect` |
| Execution | `debug_status`, `debug_continue`, `debug_pause`, `debug_stop`, `debug_step_into/over/out`, `debug_wait_for_stop` |
| Inspection | breakpoints with condition/pass count, threads, stack trace, Pascal evaluate/deferred result, buffered events |
| Memory/source | conditional memory-write breakpoints (Win32/Win64, including 64-bit addresses), owned-watch lifecycle, PID-specific `debug_open_unit` |
| DPT | project configurations/output/search paths, isolated vendor Lint, DCU analysis/diff/index queries, PE analysis, `dpt://`, one-command BuildAndRun and ExportBuildEnvironment |
| RsmDesk | paged RSM procedures/locals, types/members/properties, enums, imports, sources and exact global lookup with provenance limits |
| EurekaLog | info, prepare, postprocess, module info, report reader, threads snapshot, service status, DbgHelp validation |
| LSP | native/lookup/hybrid sessions, definition/declaration/type definition, hover/completion, document/workspace symbols, references with provenance, scoped identifier search, background index status/reindex, diagnostics |
| GUI | `gui_backend_info`, `gui_call`, `gui_run_scenario` with exact assertions and stop-on-error |

Use actual `tools/list` schemas for parameter details. Build methods return success, exit code, diagnostics and a full log. GUI scenarios preserve partial evidence and never automatically replay mutations. HTTP is optional, loopback-only Streamable HTTP; stdio is the default.

## Verify a fresh installed session

After installation, run:

```powershell
.\.venv\Scripts\python.exe scripts\test_installed_session.py
```

This opens two fresh stdio MCP sessions using the exact generated entry and the installed skill's copy, from a different working directory. It verifies 75 schemas and actual installed package paths, then exercises build/compile, matching RSM, source breakpoints, known global/local values, stepping and repeated pause/resume on Win32/Win64. Sleep loops, busy loops and blocked kernel waits run in disposable fixtures under an owned IDE profile. Win32 uses a verified Windows break-in rather than relying on the IDE's unstable native pause across backend switches. The report is `tests/artifacts/fresh-installed-session-results.json`; user projects and IDEs are left alone. Ordinary F9/Autopilot acceptance is available through `scripts/test_agent_f9.py`.

## Tests

Install test dependencies once:

```powershell
.\.venv\Scripts\python.exe -m pip install -e '.[dev]' coverage
.\.venv\Scripts\python.exe scripts\run_tests.py
```

This runs Python tests and compiles/runs native **DUnitX transport tests for Win32 and Win64**, checking discovered test counts and NUnit XML. It follows the supplied `D:\tools\delphi-targeted-tests` methodology. Artifacts stay in ignored `tests\artifacts` / `.mcp-build` directories.

Full integration tests require the installer-built adapted DPT/RsmDesk inspector and private Java/FitNesse setup described in [docs/DPT.md](docs/DPT.md). They compile actual Win32/Win64 fixtures for BuildAndRun and RSM analysis, exercise positive/negative Lint assertions, and test errors/timeouts separately. Live IDE runs also execute conditional memory-write breakpoints on both architectures.

Every run erases old coverage data and enforces **100% Python statement/branch coverage** across the complete server package. Controlled error/timeout tests complement real compiler and IDE scenarios; the percentage does not measure Pascal coverage. See [docs/TESTING.md](docs/TESTING.md) for failure contracts, test design and the regression caught by the clean run.

For full local acceptance with a disposable test-root IDE and real EurekaLog/Autopilot:

```powershell
.\.venv\Scripts\python.exe scripts\start_test_ide.py
# Use the PID and bridge_dir printed by that command:
.\.venv\Scripts\python.exe scripts\run_tests.py --ide-pid 12345 --bridge-dir 'D:\...\custom-discovery' --eurekalog
# Add --gui for a separate VCL pause/resume acceptance IDE.
# SCM: prepare, then run the manifest in an elevated terminal:
.\.venv\Scripts\python.exe scripts\test_scm.py --prepare
.\.venv\Scripts\python.exe scripts\test_scm.py --run '<printed-manifest.json>'
# Include the successful elevated report with --scm-results '<scm-results.json>'.
```

The launcher uses a unique IDE registry root and copies the test package before loading it; it does not install Autopilot into the normal IDE profile. Close that test IDE through Autopilot/File Exit after testing, choosing **No** only for the disposable fixture's save prompt. Evidence: Python JUnit XML, native NUnit XML, coverage JSON, live-debug JSON and EurekaLog scenario JSON. Raw reports contain machine information and must not be committed.

Real SCM acceptance covers temporary LocalService services in Session 0: normal start/stop and controlled failure/report for both architectures. Creating these services needs an elevated terminal/UAC. The worker validates and deletes only its owned fixtures. This is distinct from the faster console worker harness. See [AGENTS.md](AGENTS.md) for service context and cleanup rules.

For stock Delphi exceptions, leaks and memory corruption investigation without EurekaLog, use **[docs/DEBUG_WITHOUT_EUREKALOG.md](docs/DEBUG_WITHOUT_EUREKALOG.md)**. It includes agent inputs, GUI/console/DLL/service variants, native manager checks and optional FastMM tools.

## Background

[PR #2](https://github.com/unununununununun/delphi-compiler-mcp/pull/2) provided the initial debugger direction; its draft API/lifecycle defects were replaced with code validated against the installed ToolsAPI. Related projects and adopted design ideas are documented in [docs/RESEARCH.md](docs/RESEARCH.md).

MIT for this repository's original code; see [LICENSE](LICENSE). Delphi, EurekaLog and Autopilot remain separate dependencies under their own licenses.


For repeated source prompts, stale DCUs, incorrect values after attach or missing form classes, follow the verified [debugging troubleshooting guide](docs/DEBUG_TROUBLESHOOTING.md). Debug MSBuild builds produce RSM sidecars; `debug_prepare_project` returns the applied source directories and unresolved macros. Project feature switches can be passed through `compile`/`build` `msbuild_properties` without editing project files.

The object/source-path regression runs through fresh stdio MCP clients on both targets. Set `$ownedIdePid` and `$bridgeDirectory` from the launcher output:

```powershell
.\.venv\Scripts\python.exe scripts\test_source_paths.py --ide-pid $ownedIdePid --bridge-dir $bridgeDirectory
# Repeat in another fresh owned IDE for external-build/attach:
.\.venv\Scripts\python.exe scripts\test_source_paths.py --ide-pid $ownedIdePid --bridge-dir $bridgeDirectory --attach
```


After full installation, run the complete GUI and autonomous F9 checks sequentially with:

```powershell
.\.venv\Scripts\python.exe scripts\run_tests.py --gui --agent-f9
```

`--agent-f9` uses actual installed packages and generic generated fixtures, checks early-dialog automation and field/GUI values on both targets, and preserves unrelated IDEs. `tests/artifacts/agent-f9-results.json` records evidence.
