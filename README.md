# Delphi Compiler MCP

Local MCP server for **Delphi builds, real IDE debugging, EurekaLog diagnostics, LSP navigation and Autopilot GUI scenarios**. Default toolchain: `D:\Embarcadero RAD Studio\23.0` (Delphi 12). Both Win32 and Win64 targets are supported (Win64 asynchronous pause is explicitly unavailable; source breakpoints and steps work); the ToolsAPI package runs in the 32-bit BDS 23.0 IDE.

Start with **[AGENTS.md](AGENTS.md)** for client-independent workflows and the GUI, DLL, console and service scenarios. **[docs/VALIDATION.md](docs/VALIDATION.md)** records what was actually tested and the remaining limits.

## Install on this Windows workstation

Python 3.10+ and a licensed Delphi installation are required. From this checkout:

```powershell
.\scripts\install.ps1 -RegisterCodex -DelphiPath 'D:\Embarcadero RAD Studio\23.0'
```

This creates an isolated `.venv`, installs the Python package, builds the IDE package, copies it to a hash-specific directory under `%LOCALAPPDATA%\delphi-compiler-mcp\23.0\Win32`, registers **only** `HKCU\Software\Embarcadero\BDS\23.0\Known Packages`, installs the Codex skill and registers the MCP command. Start/restart that IDE to load the package. An existing IDE keeps its loaded package until restart. Another Codex chat/app reload may be needed to discover newly registered tools.

No global Python/PATH/compiler changes are made. Other IDE versions are not registered. `toolchain_info` verifies the selected absolute compiler paths and child-only `rsvars.bat` environment; an invalid selected installation fails instead of using PATH.

For another MCP client use the example in [mcp_config.json](mcp_config.json), adjusting absolute paths. To uninstall registrations, close relevant IDEs, run `.venv\Scripts\python.exe scripts\uninstall_plugin.py` and `codex mcp remove delphi-compiler-mcp`. Files, reports, unrelated packages and IDE settings are retained.

## Configurable discovery and external tools

```powershell
.\scripts\install.ps1 -BridgeDirectory 'D:\MCP\Delphi\bridges' -RegisterCodex
```

The publisher's priority is `DELPHI_MCP_BRIDGE_DIR`, shared registry setting `HKCU\Software\DelphiCompilerMCP\23.0\BridgeDirectory`, default `%LOCALAPPDATA%\delphi-compiler-mcp\bridges`. Python additionally accepts `--bridge-dir` with highest priority. Use the same directory on both sides. `debug_discovery_info` inspects it; `debug_set_bridge_directory` changes this MCP instance's lookup without moving files. Per-PID files contain secrets and are excluded from publication.

Optional integrations use separate existing installations:

| Integration | CLI option / environment | Default |
|---|---|---|
| Native Delphi LSP | `--lsp-exe` / `DELPHI_LSP_EXE` | selected Delphi `bin\DelphiLSP.exe` |
| Indexed LSP | `--lookup-home` / `DELPHI_LOOKUP_HOME` | selected Delphi `tools\delphi-lookup` |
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
| EurekaLog | info, prepare, postprocess, module info, report reader, threads snapshot, service status, DbgHelp validation |
| LSP | connect/index, definition/declaration, hover/completion, document/workspace symbols, indexed references, diagnostics |
| GUI | `gui_backend_info`, `gui_call`, `gui_run_scenario` with exact assertions and stop-on-error |

Use actual `tools/list` schemas for parameter details. Build methods return success, exit code, diagnostics and a full log. GUI scenarios preserve partial evidence and never automatically replay mutations. HTTP is optional, loopback-only Streamable HTTP; stdio is the default.

## Tests

Install test dependencies once:

```powershell
.\.venv\Scripts\python.exe -m pip install -e '.[dev]' coverage
.\.venv\Scripts\python.exe scripts\run_tests.py
```

This runs Python tests and compiles/runs native **DUnitX transport tests for Win32 and Win64**, checking discovered test counts and NUnit XML. It follows the supplied `D:\tools\delphi-targeted-tests` methodology. Artifacts stay in ignored `tests\artifacts` / `.mcp-build` directories.

For full local acceptance with a disposable test-root IDE and real EurekaLog/Autopilot:

```powershell
.\.venv\Scripts\python.exe scripts\start_test_ide.py
# Use the PID and bridge_dir printed by that command:
.\.venv\Scripts\python.exe scripts\run_tests.py --ide-pid 12345 --bridge-dir 'D:\...\custom-discovery' --eurekalog
```

The launcher uses a unique IDE registry root and copies the test package before loading it; it does not install Autopilot into the normal IDE profile. Close that test IDE through Autopilot/File Exit after testing, choosing **No** only for the disposable fixture's save prompt. Evidence: Python JUnit XML, native NUnit XML, coverage JSON, live-debug JSON and EurekaLog scenario JSON. Raw reports contain machine information and must not be committed.

Service-worker/report behavior is tested in a console harness. Real SCM installation/start under a service account needs an elevated disposable environment and remains explicitly distinguished from that harness. See [AGENTS.md](AGENTS.md) for the complete service procedure and other limitations.

## Background

[PR #2](https://github.com/unununununununun/delphi-compiler-mcp/pull/2) provided the initial debugger direction; its draft API/lifecycle defects were replaced with code validated against the installed ToolsAPI. Related projects and adopted design ideas are documented in [docs/RESEARCH.md](docs/RESEARCH.md).

MIT for this repository's original code; see [LICENSE](LICENSE). Delphi, EurekaLog and Autopilot remain separate dependencies under their own licenses.
