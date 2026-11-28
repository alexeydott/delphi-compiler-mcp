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
| [delphi-lookup](https://github.com/JavierusTk/delphi-lookup), local `D:\tools\delphi-lookup` | Reviewed LSP handlers/protocol and CLI. Use its existing server and a unique external project database. The common RTL/library database remains read-only. Disk/index backend does not accept unsaved buffers. |
| [DelphiRefactoringLight](https://github.com/alexeydott/DelphiRefactoringLight), local `D:\tools\DelphiRefactoringLight` | Reviewed `Source/Lsp.Client.pas` and `Lsp.Protocol.pas`: `serverType=agent`, direct settings payload, document versions, progress and the need for accurate project paths/defines. No source was copied. |
| [Official DelphiLSP editor integration documentation](https://docwiki.embarcadero.com/RADStudio/Florence/en/Using_DelphiLSP_Code_Insight_with_Other_Editors) | IDE-generated `.delphilsp.json` as the configuration source. Runtime capabilities and tests determine what the installed release actually supports. |

The new bridge uses standard UTF-8 Content-Length framing, concurrent request IDs, server configuration callbacks, bounded diagnostics/progress, EOF/timeout recovery and owned-process shutdown. Native BDS 23.0 advertises definition, declaration, implementation, hover, completion, signature help and document symbols. It does **not** advertise references/workspace symbols; these operations explicitly report unsupported. The alternative lookup session supplies indexed symbols/reference candidates, with a visible backend label and separate database.

## EurekaLog methods and SDK

Primary local references: `D:\tools\EurekaLog7\Help\EurekaLog.pdf`, `Reference.pdf`, installed utility help and precompiled `Lib/<platform>/Release/Studio29`. The compiler/profile chapters and diagnostics/tool chapters were inspected together with actual utility output. Check the installed help for the installed EurekaLog release.

Use vendor `ecc32` preparation and explicit module postprocessing, detailed MAPs, matching code/data Compile IDs and ModuleInformer. Its nonzero exit codes encode useful results and must not be treated as ordinary process failure. Reports are verified for a known exception marker plus source location. DLL tests use an explicit same-architecture host; service worker tests are distinguished from SCM execution; GUI failures are triggered after returning from the Autopilot call.

ThreadsSnapshot supplies thread stacks and wait chains for hangs. ModuleInformer, AddressLookup, Viewer, InstallationDiagnostic, SettingsEditor/ManageProfiles, Cacher and SetDebugSymbolsPath have different roles, documented in [AGENTS.md](../AGENTS.md). No invented command-line APIs are assigned to GUI-only utilities. SDK DbgHelp is selected by PE architecture: the supplied WinSDK directories contain x86 candidates, while vendor Bin/Bin64 provide architecture-matched alternatives. No system DLL replacement, global postmortem registration or bulk symbol download occurs.

## Limits discovered through execution

`IOTADebuggerServices.CreateProcess` was unsuitable for reliable project launch here; the validated path is `IOTAEditActions.RunProgram` with a prepared project and existing target. Process lifecycle callbacks must not query not-yet-valid/destroyed process IDs. Source position queries are restricted to stopped threads. Attached reset must call Detach explicitly to preserve the attached process.

BDS 23.0 Win64 asynchronous pause repeatedly failed to stop the target, both with and without deferred function evaluation, and alternative IDE/Windows break requests did not provide a reliable result. The shipped tool explicitly rejects this capability for Win64; source breakpoints, all three steps, evaluator/deferred results, launch, attach, stop and detach were validated on both architectures. This limitation is also in the tool response and agent instructions.
