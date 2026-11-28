# Workstation validation

Validated on 2026-11-28 with the licensed Delphi installation at `D:\Embarcadero RAD Studio\23.0`, Python 3.12.10 in this checkout's `.venv`, MCP SDK 1.30.0, installed EurekaLog 7 and the separate local Autopilot executable. This is evidence for this installation, not certification of other RAD releases.

| Area | Executed checks |
|---|---|
| Python/MCP | 77 pytest cases: public schemas and invalid requests, actual bare source/package, matching project and group-project builds, public build timeout, environment isolation, transport failure/recovery, GUI assertions, EurekaLog reports/SDK, native and indexed LSP. JUnit: `tests/artifacts/pytest.xml`. |
| Native IDE transport | DUnitX: **10/10 Win32 and 10/10 Win64**, zero failures/errors/ignored cases. Authentication, Unicode/JSON errors, per-connection state, queue timeout cancellation, independent ports and repeated start/stop. NUnit XML: `tests/artifacts/native-Win32.xml`, `native-Win64.xml`. |
| Real debugger | Full stdio MCP + BDS 23.0 package loaded in a disposable registry root. Win32/Win64 launch, source/conditional breakpoint CRUD, values 40→42, stack/threads, all three steps, invalid expression, genuinely deferred function call yielding 30, running wait timeout, reset, attach, default detach-on-reset and explicit detach. Attached processes survived both detach paths. Evidence: `tests/artifacts/live-debug.json`. |
| Pause | Win32 pause observed stopped state. Win64 asynchronous pause repeatedly failed; the shipped API explicitly returns unsupported without issuing that unreliable command. No false success is reported. |
| EurekaLog runtime | **8/8** combinations: console, DLL with same-architecture host, service worker console harness and VCL GUI, each Win32/Win64. Vendor prepare → real compile with detailed MAP → explicit postprocess → ModuleInformer code-and-data check → known exception report with source location. GUI assertions/clicks ran through the Autopilot MCP adapter. Evidence: `tests/artifacts/eurekalog-results.json`. |
| EurekaLog utilities | Actual ModuleInformer nonstandard exit status decoded, real owned-process ThreadsSnapshot read, UTF-8/UTF-16 reports, packed-report refusal and PE-based WinSDK/Bin/Bin64 bitness checks. SCM configuration/status queried read-only. |
| LSP | Native `DelphiLSP.exe` cross-unit definition, hover, declaration/implementation/completion/signature-help/document-symbol requests, versioned unsaved text without disk writes; actual capability gating. Existing `delphi-lsp-server.exe` with a newly indexed external project DB: definitions, workspace/document symbols and indexed reference candidates. Protocol tests cover parallel Unicode messages, server requests, notifications, EOF, oversized frames and timeout recovery. Shared DB writes and foreign-version file-URI settings are rejected. |
| Installation | Python package installed editable; wheel build succeeded. Codex stdio registration uses the absolute `.venv` interpreter and explicit 23.0 root. Initialize reports application version **2.0.0**, tools/list exposes **53 tools**, selected compiler/discovery settings and authenticated isolated IDE connectivity were verified. Skill validation succeeded. |
| Other IDE versions | Before/after SHA-256 snapshots of Known Packages, Known IDE Packages, Experts and Environment Variables for **19.0, 21.0, 22.0, 37.0** matched. `scripts/verify_isolation.py` reproduces the check. Foreign-version child environment contamination was separately tested. |

The normal BDS 23.0 profile has the new package registration and a hash-specific installed BPL. Package loading/runtime acceptance was performed in an isolated test profile; the normal working IDE profile was not reopened. Start/restart RAD Studio 23.0 to load the installed package. The Codex skill is installed under `%USERPROFILE%\.codex\skills\delphi-compiler-mcp`; a fresh client session may be needed to discover the registered tools.

## Coverage and limits

The combined runner measured **84% Python statement/branch coverage** (rounded by coverage.py), recorded in `tests/artifacts/coverage.json`; it is **not 100% coverage**. Native functional tests and live acceptance complement that measurement; Pascal line/branch coverage was not measured. Error branches tied to unavailable OS/vendor states are not all executed. Passing fixture scenarios does not establish correctness for every Delphi application.

Real SCM installation/start under a service account was **not executed** with this non-elevated token. The service fixture exercised the same worker and report path with `--console-test`. Its SCM/account/session-0 behavior requires a separate elevated disposable environment. `AGENTS.md` describes that procedure and the account/output/security context an agent must inspect.

Native DelphiLSP 23.0 does not advertise references or workspace symbols. The bridge explicitly distinguishes unsupported native operations from indexed lookup candidates. The lookup index can become stale and is not a semantic rename engine. Native configuration must come from the selected IDE/project; production projects with third-party paths/defines need their own configuration and acceptance tests.

Automatic locals enumeration, arbitrary evaluator frame selection, memory/register editing, exception-filter editing, packed EurekaLog decoding and a standalone DAP engine are not implemented. Agents use known expressions, matching vendor report exports and the real IDE debugger as documented.

## Reproduce

See [README.md](../README.md) for the combined runner. Tests follow `D:\tools\delphi-targeted-tests`: explicit fixture methods, actual compilation, process exit status **and** discovered XML test counts, retained full logs, no successful verdict based on exit code alone. `scripts/start_test_ide.py` starts only a disposable IDE registry root and copies both test packages to unlocked output paths. Close only that owned IDE after testing.

Raw artifacts, discovery tokens, generated DCUs/BPLs/EXEs, vendor sources/binaries, symbol databases and machine-specific reports are excluded from Git. Generated build/egg-info/pycache entries previously tracked by the upstream repository were untracked while preserving local files.
