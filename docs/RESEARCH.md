# Implementation research

Reviewed against the installed BDS 23.0 sources and real processes on 2026-11-28. Ideas below informed original adapter code; third-party implementations and licensed binaries are not bundled.

| Source | What was adopted or verified |
|---|---|
| [Original PR #2](https://github.com/unununununununun/delphi-compiler-mcp/pull/2) | IDE ToolsAPI bridge direction. Its draft was not merged wholesale: API signatures, authentication state, notifier ownership, queue teardown and event delivery needed replacement and execution tests. |
| [Embarcadero OTAPI-Docs](https://github.com/Embarcadero/OTAPI-Docs), [wiki](https://github.com/Embarcadero/OTAPI-Docs/wiki) | Breakpoints, design package registration, notifier lifetime and main-thread IDE access. Final declarations were checked in the local `source/ToolsAPI/ToolsAPI.pas`, rather than inferred from newer releases. |
| [MCP2Delphi](https://github.com/ThomasBornhaupt/MCP2Delphi) | Use supported IDE commands, explicit readiness and capability reporting. This implementation validates RunProgram, source breakpoints, step modes and evaluator callbacks on BDS 23.0. |
| [Delphi VS Code debugger](https://github.com/csm101/delphi-visual-studio-code-debugger) | Source-symbol requirements, Win32/Win64 distinctions and structured debugger state. A separate standalone debug engine was not embedded. |
| [Microsoft DebugMCP](https://github.com/microsoft/DebugMCP) | State-aware tools, bounded asynchronous waits and targeted inspection instead of dumping everything. |
| [Autopilot for Delphi](https://github.com/GabrielOnDelphi/Autopilot-for-Delphi) | Separate existing MCP backend, native schema discovery, explicit PID, published-property/UI verification. Local checkout reviewed at `9b126dfddfb8d3edfeab7770855fb3aa57da4d79`; current local license prohibits redistribution, so the adapter communicates with the installed executable and does not vendor its source. |

## LSP bridge

| Source | Resulting design |
|---|---|
| [Delphi-LSP-MCP-Server](https://github.com/SkybuckFlying/Delphi-LSP-MCP-Server) | Confirmed an agent-to-native-DelphiLSP route already exists; evaluated its claimed navigation operations against the actual local initialize response. |
| [delphi-ide-remote-mcp LSP notes](https://github.com/soporte-defontsoft/delphi-ide-remote-mcp/blob/main/docs/DELPHILSP-NOTES.md) | Project configuration, native agent initialization and version-dependent behavior; findings for another RAD release were not treated as BDS 23.0 guarantees. |
| [delphi-lsp-mcp-service](https://github.com/civilian7/delphi-lsp-mcp-service) | Complement compiler navigation with explicitly identified indexed search; never represent indexed candidates as compiler-authoritative references. |
| [delphi-lookup fork](https://github.com/alexeydott/delphi-lookup), local `D:\tools\delphi-lookup` | Current fork README, standalone synchronization and Python hybrid protocol inspected. Use native/index provenance, background project publication/status, scoped identifier search and force refresh. Shared library DB remains read-only; unsaved buffers are synchronized where advertised, without index persistence of unsaved declarations. Original upstream: JavierusTk. |
| [DelphiRefactoringLight](https://github.com/alexeydott/DelphiRefactoringLight), local `D:\tools\DelphiRefactoringLight` | Reviewed `Source/Lsp.Client.pas` and `Lsp.Protocol.pas`: `serverType=agent`, direct settings payload, document versions, progress and the need for accurate project paths/defines. No source was copied. |
| [Official DelphiLSP editor integration documentation](https://docwiki.embarcadero.com/RADStudio/Florence/en/Using_DelphiLSP_Code_Insight_with_Other_Editors) | IDE-generated `.delphilsp.json` as the configuration source. Runtime capabilities and tests determine what the installed release actually supports. |

The new bridge uses standard UTF-8 Content-Length framing, concurrent request IDs, server configuration callbacks, bounded diagnostics/progress, EOF/timeout recovery and owned-process shutdown. Native BDS 23.0 advertises definition, declaration, implementation, hover, completion, signature help and document symbols. It does **not** advertise references/workspace symbols; these operations explicitly report unsupported. The alternative lookup session supplies indexed symbols/reference candidates, with a visible backend label and separate database.

## EurekaLog methods and SDK

Primary local references: `D:\tools\EurekaLog7\Help\EurekaLog.pdf`, `Reference.pdf`, installed utility help and precompiled `Lib/<platform>/Release/Studio29`. The compiler/profile chapters and diagnostics/tool chapters were inspected together with actual utility output. Check the installed help for the installed EurekaLog release.

Use vendor `ecc32` preparation and explicit module postprocessing, detailed MAPs, matching code/data Compile IDs and ModuleInformer. Its nonzero exit codes encode useful results and must not be treated as ordinary process failure. Reports are verified for a known exception marker plus source location. DLL tests use an explicit same-architecture host; service worker tests are distinguished from SCM execution; GUI failures are triggered after returning from the Autopilot call.

ThreadsSnapshot supplies thread stacks and wait chains for hangs. ModuleInformer, AddressLookup, Viewer, InstallationDiagnostic, SettingsEditor/ManageProfiles, Cacher and SetDebugSymbolsPath have different roles, documented in [AGENTS.md](../AGENTS.md). No invented command-line APIs are assigned to GUI-only utilities. SDK DbgHelp is selected by PE architecture: the supplied WinSDK directories contain x86 candidates, while vendor Bin/Bin64 provide architecture-matched alternatives. No system DLL replacement, global postmortem registration or bulk symbol download occurs.

## Limits discovered through execution

`IOTADebuggerServices.CreateProcess` was unsuitable for reliable project launch here; the validated path is `IOTAEditActions.RunProgram` with a prepared project and existing target. Process lifecycle callbacks must not query not-yet-valid/destroyed process IDs. Source position queries are restricted to stopped threads. Attached reset must call Detach explicitly to preserve the attached process.

BDS 23.0's ordinary Win64 pause did not stop the target reliably. The implemented route uses an original native Win64 helper and [DebugBreakProcess](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-debugbreakprocess), with an IDE address breakpoint at the dynamically verified target `ntdll!DbgUiRemoteBreakin`. The helper checks architecture, debugger presence and process creation identity; the plugin verifies the module base and preserves existing breakpoints. The internal export is resolved dynamically, never hardcoded; absence/mismatch is an explicit failure. Repeated sleep, busy-loop, wait and VCL pause/resume scenarios verify actual stopped state and temporary-breakpoint cleanup.

Real LocalService SCM execution exposed a separate issue absent in the console harness: the OS-created service callback thread had no active EurekaLog state. A captured stack showed fallback RTL handling blocked in `TThread.Synchronize`. Explicit thread activation and `System.IsMultiThread` fixed it; both architectures then passed normal stop and controlled failure/report in Session 0. These tests require elevation and leave no temporary services.

Dependency acquisition uses pinned public sources; see [INSTALL.md](INSTALL.md). Stock Delphi memory diagnostics and the optional upstream [FastMM4](https://github.com/pleriche/FastMM4)/[FastMM5](https://github.com/pleriche/FastMM5) routes are documented in [DEBUG_WITHOUT_EUREKALOG.md](DEBUG_WITHOUT_EUREKALOG.md). FastMM was researched, not installed or certified in this acceptance run.


## WDDelphiTools DPT and RsmDesk

Reviewed and built [WDDelphiTools](https://github.com/WladiD/WDDelphiTools) at `77031d711447d9c3da7d3e8552763fa851a3448d`: DPT 1.7 project/config queries, FitNesse Lint, DCU/PE dependency tools, BuildAndRun, ExportBuildEnvironment, OpenUnit/URL and [RsmDesk](https://github.com/WladiD/WDDelphiTools/tree/master/Projects/RsmDesk). SlimForDelphi is pinned separately. Existing native compiler diagnostics, debugger, LSP and authenticated PID-specific OpenUnit remain the corresponding channels; an additional unauthenticated Slim IDE expert is unnecessary.

Original reproducible adaptations restrict Lint to loopback, preserve argument boundaries/working directory/exit/PID, detach child output handles, and export the selected numeric BDS version with the correct registry view. Their source is `scripts/setup_dependencies.py`; vendor source/binaries remain external. The installer builds RsmDesk plus an original CLI using its same `DPT.Rsm.Reader`/model, rather than implementing another RSM parser. Paging, provenance and unresolved-address limits are documented in [DPT.md](DPT.md). Static reader results complement actual debugger observations; they cannot certify sidecar/build identity or produce live local values.

The Win32 pause regression uses [DebugBreakProcess](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-debugbreakprocess) only for the current verified debuggee, with [CheckRemoteDebuggerPresent](https://learn.microsoft.com/en-us/windows/win32/api/debugapi/nf-debugapi-checkremotedebuggerpresent), matching-bitness Windows module identity and an open handle retained through break-in. The bridge-owned execute breakpoint at the inspected `ntdll!DbgUiRemoteBreakin` follows the existing Win64 strategy; it preserves unrelated breakpoints and is removed on the observed stop. This replaces reliance on a native `IOTAProcess.Pause` request that did not always produce a stop after switching debugger backends. Local ToolsAPI declarations and the fresh-client live regression validate the actual selected release.
