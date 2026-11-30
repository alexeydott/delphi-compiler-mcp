# Installation and selecting Delphi on another machine

For an agent's complete indexing, ordinary Debug/F9, autonomous GUI and diagnostic loop, follow [AGENT_WORKFLOW.md](AGENT_WORKFLOW.md). The installer records its guide and preparation helper in `agent_workflow`.

On first installation, ask: **Which Delphi version and IDE root should this project use? If several versions are installed, which one do you want?** Treat the answer as the user's selection. Do not copy the author's `D:\Embarcadero RAD Studio\23.0` or `D:\tools` locations as universal defaults. During ordinary work, reuse the recorded installation until the user selects another.

The installer reads the BDS version from `bin/rsvars.bat`, not the directory name. Delphi 12 can therefore reside in `C:\Dev\RAD Studio` without a `23.0` directory. To switch IDEs, rerun installation with the new path. It updates MCP commands and installed skill paths while preserving the user's PATH and other IDE registrations.

## One entry point for users and agents

Requirements: Windows, licensed Delphi with the required Win32/Win64 toolchains, Python 3.10+ and Git to acquire missing source. If Python/Git are absent, obtain them from [Python](https://www.python.org/downloads/windows/) and [Git for Windows](https://git-scm.com/download/win). Do not substitute the Windows Store `python` alias for a working interpreter.

```powershell
git clone https://github.com/alexeydott/delphi-compiler-mcp
Set-Location .\delphi-compiler-mcp
# Substitute the IDE selected by the user:
.\install_mcp_server.bat -DelphiPath 'C:\Dev\RAD Studio' -DelphiVersion '23.0'
```

Without `-DelphiPath`, the installer lists detected IDEs and asks for a path/number. An agent should obtain the user's choice in chat first and pass it explicitly. `-DelphiVersion` is optional but rejects a mismatched version/root pair.

Installation creates `.venv`, installs MCP, discovers dependencies and acquires/builds selected upstream revisions when needed. It builds the ToolsAPI package and **64-bit pause helper**, places them together in a directory identified by a content hash, and registers the package only for BDS 23.0. It installs the skill and registers MCP automatically when Codex CLI is available. Other clients receive a generated `mcp_config.json`.

**The IDE package is validated for BDS 23.0 / Win32 IDE.** Do not silently substitute 23.0 for another selected version. Use `-CompilerOnly` for compiler/LSP operation, or first port and validate the debugger package against that release's ABI. Compiler/platform availability and LSP capabilities are checked against the actual installation.

Useful options:

| Option | Purpose |
|---|---|
| `-IdePath` | Alias for `-DelphiPath`. |
| `-Offline` | Reuse existing installations/pinned checkouts without downloads. |
| `-SourcesRoot` | Parent directory containing companion `delphi-autopilot`, `DelphiRefactoringLight`, `EurekaLog7` checkouts/installations; defaults to the MCP checkout's parent. |
| `-LookupHome`, `-AutopilotExe`, `-EurekaLogPath`, `-RefactoringRoot` | Explicit existing companion paths. An invalid explicit lookup/Autopilot path does not silently select another installation. |
| `-BridgeDirectory` | Shared absolute IDE/MCP discovery directory. |
| `-NoRegisterCodex` | Install files/package and universal configuration without changing Codex registration. |
| `-UpdateLookup`, `-LookupLibraryDatabase` | Build/activate the pinned pair privately; optionally retain a separate shared database. |
| `-UpdateLibraryIndex`, `-LibrarySourcesConfig` | Explicit full shared-library refresh with a private source selection, copy migration, validation and backup. |
| `-IndexStdlib` | Build a missing full source index for the selected IDE; a separate long-running operation. Existing library databases are preserved. |
| `-CompilerOnly` | Skip IDE-package registration; use the selected release for compilation and LSP. |
| `-SkipIdeAutopilot` | Skip building/registering the Autopilot IDE bridge. This does not unregister an existing bridge; IDE GUI automation then needs a separately configured package. |

A full RTL index is not created by default. Project lookup/LSP works after `lsp_index_workspace`; for library CLI searches, run `library_index_command` from the installation report. A missing index does not imply a missing declaration. Indexing uses FTS5 without mandatory Ollama. Do not run concurrent indexers against one database.

## Dependency sources

| Component | Source and installation | Role |
|---|---|---|
| Delphi | The user's licensed Embarcadero installation; version/root explicitly selected. | DCC/MSBuild, RTL/VCL/FMX, ToolsAPI and native `bin/DelphiLSP.exe`. |
| delphi-lookup | Use [alexeydott/delphi-lookup](https://github.com/alexeydott/delphi-lookup); [JavierusTk](https://github.com/JavierusTk/delphi-lookup) is the original upstream. The installer checks `IDE/tools/delphi-lookup`, then sibling installations; otherwise it obtains a resolved fork revision with submodules and builds three projects privately. Requires `sqlite3.dll`, `vec0.dll`, and `LSP/*.py` for hybrid. | CLI, standalone indexed LSP and hybrid native DelphiLSP plus background project indexes and a read-only library database. |
| Autopilot | Obtain only from the [official repository](https://github.com/GabrielOnDelphi/Autopilot-for-Delphi) or [official releases](https://github.com/GabrielOnDelphi/Autopilot-for-Delphi/releases). The installer can build `Source/McpServer/Autopilot.Mcp.dproj`. | GUI scenarios, RTTI, dialogs and result assertions. The MCP backend and bridge linked into a test application are different components. |
| DelphiRefactoringLight | [alexeydott fork](https://github.com/alexeydott/DelphiRefactoringLight), [jaenicke upstream](https://github.com/jaenicke/DelphiRefactoringLight). Read the selected checkout's README; this fork has `install_D12.cmd` / `install.cmd 23.0` for D12. Do not invoke an argument-free installer that defaults to another IDE. | Optional IDE expert for semantic candidate checks. This native LSP bridge does not require it. MCP installation discovers/acquires its source as a reference without changing expert registration or shortcuts. |
| EurekaLog | [Official downloads](https://www.eurekalog.com/downloads_delphi); licensed versions through the owner's account. Select support for the intended Delphi. The installed BDS 23.0 integration is named `Packages/Studio29`. | Runtime/options/debug-data instrumentation, error reports and analysis utilities. Third-party licensed installers are not automatically executed. |
| EurekaLog Tools Pack | Separate free Tools Pack on the same official page; supply its actual root containing `Bin`/`Bin64`. | ModuleInformer, ThreadsSnapshot and other utilities without compiler integration. `tools_only` does not enable `eurekalog_prepare/postprocess`. |
| Optional FastMM | [FastMM5](https://github.com/pleriche/FastMM5), or [FastMM4](https://github.com/pleriche/FastMM4) for suitable older projects. It is an optional replacement manager, not MCP's stock mode. | Allocation/free stacks, guards and corruption checks. See [debugging without EurekaLog](DEBUG_WITHOUT_EUREKALOG.md). |

URLs and exact revisions are in `scripts/setup_dependencies.py`. The managed lookup build pins `5aeb6f3a018a908e950c00ca1f76ed9397f1f112` and verifies DelphiAST `b3147bafe6013f59832575d3049224507abe7371`. It records both revisions and payload hashes. Use `-UpdateLookup` for a private build/activation; `-LookupLibraryDatabase` keeps an existing shared DB separate from the executables. Existing unmanaged installations remain explicitly identified as reuse. See [LOOKUP_UPDATES.md](LOOKUP_UPDATES.md) for context indexing, source ranges, scope candidates and database migration.

Managed sources/builds live in `%LOCALAPPDATA%/delphi-compiler-mcp/dependencies` and are excluded from this repository. Managed lookup binary directories include source SHA and selected IDE, so updates do not overwrite an active old session's EXE. The lookup build creates only a necessary alias for a **generated** `.res`, preserving Pascal source. Each upstream license still applies; obtain Autopilot from its author instead of redistributing its binaries/source with MCP.

For an existing lookup update, follow the selected fork revision's README: `git clone --recurse-submodules https://github.com/alexeydott/delphi-lookup.git`, then `Tools/build-local.ps1 -DelphiRoot '<selected-IDE>' -InstallDir '<lookup-home>' -Install`. Do not use author-machine default paths elsewhere. The vendor script backs up binaries and preserves the symbol database. Bootstrap reports `hybrid_available` only when the Python files accompany the EXE. Hybrid requires Python 3.11+; the bridge supplies an absolute `DELPHI_LOOKUP_PYTHON` instead of choosing another Python from PATH.

## Installed agent configuration

For BDS 23.0, normal installation builds the official `Source/IdeBridge/Autopilot.IdeBridge.dproj` using the selected Win32 IDE toolchain, deploys a hash-specific package and records `components.ide_autopilot`. Restart that IDE and verify its actual PID through Autopilot. The application independently requires Debug-only defines/search paths and a guarded startup/shutdown lifetime. The project helper previews/applies those persistent settings for F9; it does not edit the DPR. See the complete workflow before claiming autonomous startup. Compiler-only mode skips IDE packages; if Autopilot source is unavailable, full installation reports the reason rather than silently claiming IDE automation.

Installation prints concrete paths. They are also recorded in:

- `%LOCALAPPDATA%/delphi-compiler-mcp/active-installation.json`: active IDE/component selection;
- `%LOCALAPPDATA%/delphi-compiler-mcp/installations/<hash>/dependencies.json` and `mcp_config.json`: profile for one IDE root;
- `%USERPROFILE%/.codex/skills/delphi-compiler-mcp/references/INSTALLATION.json`: the same configuration beside the skill.

Installed instructions receive this machine's actual paths. Git templates and the example `mcp_config.json` are not rewritten per user. IDE selection precedence is explicit argument, `DELPHI_PATH`, saved installation, then the legacy compatibility default. Agents must not depend on that last fallback on a new machine.

The skill deployment stage is `scripts/install_skill.py`, called by the PowerShell installer. It validates the complete generated references before writing, includes LICENSE for README's local link, then retires the six former generated guides named with `_RU`. Source `*.ru.md` originals are not installed; unrelated existing files are preserved. Relative file links and Markdown heading anchors are checked inside the installed package. An invalid new reference fails the installation instead of leaving a stale alias to hide the error.

To verify the installed skill without rebuilding or changing files:

```powershell
.\.venv\Scripts\python.exe scripts\install_skill.py --verify-only
```

To refresh only agent instructions using the existing selected installation and generated client configuration:

```powershell
.\.venv\Scripts\python.exe scripts\install_skill.py `
  --profile "$env:LOCALAPPDATA\delphi-compiler-mcp\active-installation.json" `
  --client-config "$env:USERPROFILE\.codex\skills\delphi-compiler-mcp\references\mcp_config.json"
```

`--destination <absolute-skill-directory>` selects another skill location for either operation. These commands do not rebuild IDE packages, modify compiler registration or refresh symbol databases.

### Dedicated Delphi lookup skill

The installer also deploys `delphi-lookup` to
`%USERPROFILE%/.agents/skills/delphi-lookup`, the documented user skill location.
It is available for local Codex/ChatGPT Desktop workflows on that Windows host.
The existing build/debug skill stays under `CODEX_HOME/skills` (default
`%USERPROFILE%/.codex/skills`). Do not install duplicate copies with the same name
into both roots. Local discovery does not install a skill in a separate hosted
ChatGPT web account or grant cloud access to local Delphi files.

To refresh the lookup skill and optionally update only the global Delphi-search
instructions (other global rules are preserved and a backup is retained):

```powershell
.\.venv\Scripts\python.exe scripts\install_skill.py --skill delphi-lookup `
  --profile '<absolute-existing-installation-profile.json>' `
  --client-config '<absolute-generated-mcp_config.json>' `
  --update-global-agents '<absolute-Codex-home>\AGENTS.md'
.\.venv\Scripts\python.exe scripts\install_skill.py --skill delphi-lookup --verify-only
```

Omit `--update-global-agents` to preserve global instructions; ordinary full
installation never edits them. Run the installed lookup skill's
`scripts/lookup_paths.py` for a read-only check of its adjacent profile. It uses
recorded absolute paths and does not consult the shell's redirected
`LOCALAPPDATA`. See [LOOKUP_SEARCH.md](LOOKUP_SEARCH.md) for lookup/MCP/CLI
workflows and missing DB recovery.

New skills are discovered automatically; if absent, refresh/restart the client.
Select `$delphi-lookup` in Codex or `@delphi-lookup` in ChatGPT Desktop where
available. See [OpenAI's skill guide](https://learn.chatgpt.com/docs/build-skills)
for product discovery locations. Hosted ChatGPT has a separate skill upload
surface and requires an authorized local tool connection for Windows source
access; see [Skills in ChatGPT](https://help.openai.com/en/articles/20001066-skills-in-chatgpt).

1. Read `INSTALLATION.json`, `AGENTS.md` and `tools/list` schemas.
2. Check `toolchain_info`: root, `ide_version`, compilers and validated-package availability.
3. Restart only the selected IDE to load the package. Start a fresh MCP client session if necessary.
4. Inspect `debug_discovery_info`, then `debug_connect(ide_pid=...)` when multiple IDEs exist. Never read/publish discovery tokens.
5. Before Pascal edits, use lookup, inspect current source and compile the project. If the library database is absent, build it using the recorded command.

## Connect a third-party agent

An MCP-capable agent/client needs the generated server entry, not a Codex plugin. Import `mcpServers["delphi-compiler-mcp"]` from the `mcp_config.json` printed by installation, or its identical copy at `%USERPROFILE%/.codex/skills/delphi-compiler-mcp/references/mcp_config.json`. Preserve `command`, every `args` item and any `env`; adapt only the outer configuration format required by that client. Use the recorded Windows Python, not another workstation's interpreter or a WSL Python. The client starts the stdio process and performs MCP initialization, then discovers `tools/list`.

The generated entry includes the selected Delphi, managed lookup, separate shared database and optional bridge/RSM overrides. Reconstructing it from only `--delphi-path` loses those selections. The repository-root example is not a substitute for the generated installation file. Use a fresh client session after changes. Allow at least 300 seconds for default hybrid requests, or a deadline longer than the returned `request_timeout` when using a larger recovery budget.

For an agent that uses the Python MCP SDK directly, save this example locally as `connect_mcp.py`. The installed MCP environment already includes that SDK:

```python
import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def connect(config_file):
    config = json.loads(Path(config_file).read_text(encoding="utf-8-sig"))
    entry = config["mcpServers"]["delphi-compiler-mcp"]
    parameters = StdioServerParameters(
        command=entry["command"], args=entry["args"], env=entry.get("env")
    )
    async with stdio_client(parameters) as (read, write):
        async with ClientSession(read, write) as client:
            await client.initialize()
            tools = (await client.list_tools()).tools
            print("Available tools:", ", ".join(tool.name for tool in tools))
            result = await client.call_tool("toolchain_info", {})
            if result.isError:
                raise RuntimeError(str(result.content))
            print(result.model_dump_json(exclude_none=True))


asyncio.run(connect(sys.argv[1]))
```

```powershell
$profile = Get-Content "$env:LOCALAPPDATA\delphi-compiler-mcp\active-installation.json" -Raw -Encoding UTF8 | ConvertFrom-Json
$config = "$env:USERPROFILE\.codex\skills\delphi-compiler-mcp\references\mcp_config.json"
& $profile.python_executable .\connect_mcp.py $config
```

The currently validated server lists 74 tools. Use their actual schemas and read results before dependent actions. Tool names may have a client-specific prefix; no shell `mcp call` command is supplied. This example opens no project and starts no IDE/application. For the first navigation/build/debug/GUI calls, follow [AGENTS.md](../AGENTS.md#connect-and-start-a-task). An IDE connection additionally requires its loaded debugger package and PID-specific discovery; Autopilot requires the appropriate IDE/application bridge. EurekaLog is optional.

## Workflow routes

[DPT.md](DPT.md) covers DPT, OpenUnit, Lint and URL routing. Additional installation options are `-DptExe`, `-JavaHome`, `-FitNesseHome` and `-NoRegisterDptProtocol`. Normal installation builds adapted DPT with separate SlimForDelphi/Java 21/FitNesse, registers only per-user `dpt://`, and backs up the old handler. CLI `RECENT/LATEST` is not used to select another Delphi; project/lint requests validate the selected root. The profile records actual paths and the linter SHA-256. DPT uses a binary-hash directory to avoid overwriting loaded tools. Global Java/PATH and other IDE registrations are preserved.

Updated EXE smoke tests and the exported-context/scope/migration integration checks are described in [TESTING.md](TESTING.md). Offline updates require the pinned sources/submodules already acquired. Ordinary reinstalls prefer the active managed distribution and preserve the shared DB; no user checkout is reset. This adapter does not require a separate lookup MCP registration.

Codex registration sets `tool_timeout_sec=300` for `delphi-compiler-mcp`, preserving a larger existing value. `scripts/configure_codex.py` edits TOML with a comment-preserving parser and atomic replacement. It locates configuration through `CODEX_HOME` or `%USERPROFILE%/.codex`; other MCP entries are preserved. Other clients need a deadline longer than hybrid connect's returned `request_timeout`. Recovery and `bin64/DelphiLSP.exe` for large models are documented in [AGENTS.md](../AGENTS.md#hybrid-recovery-and-client-deadline) and [FAQ.md](FAQ.md).

| Task | Sequence |
|---|---|
| Compilation | `toolchain_info` → `compile(project, platform, config)` → check `success`, diagnostics and full log. |
| Breakpoint/locals | Debug build → `debug_prepare_project` → source breakpoint → `debug_launch` → `debug_wait_for_stop` → stack/evaluate → continue/step. |
| Ordinary IDE F9 | Open the selected Debug project, rebuild if settings changed, set a source breakpoint, press F9 and verify automatic source/value resolution. See [troubleshooting](DEBUG_TROUBLESHOOTING.md). |
| Win64 pause | `debug_pause` → observed `stopped`. The helper is beside the BPL; missing files produce an explicit error. A system break-in may have no Pascal line; inspect the intended thread's stack/known expressions. |
| Navigation | Selected IDE's `.delphilsp.json` → native `lsp_connect` → definition/hover/implementation/completion; zero-based UTF-16 positions. |
| Symbol/reference candidates | `lsp_index_workspace` → lookup backend → workspace symbols/references. Verify candidates in current source/native definition; no mechanical text-match rename. |
| GUI | Link `Autopilot.Bridge.Vcl` or `.Fmx`, add `Source/Bridge` search path and `AUTOPILOT`; call `StartBridge`, then `StopBridge` on shutdown. `gui_backend_info` → attach → explicit PID → inspect/click/read/assert. The IDE needs its separate Autopilot IDE bridge. |
| Failure outside IDE | EurekaLog prepare/build/postprocess/module-info → reproduce → fresh report with matching build/symbol IDs. |
| No EurekaLog | Native breakpoints/stack/evaluator and memory workflows in [the dedicated guide](DEBUG_WITHOUT_EUREKALOG.md). |

## Services and elevation

Run SCM acceptance separately: `python scripts/test_scm.py --prepare` prints a manifest, then run `python scripts/test_scm.py --run <manifest>` in an elevated process. Preparation needs no administrator rights; service creation requires Windows UAC. The elevated worker enables `SeDebugPrivilege` only in its own token to inspect its test service, without global policy changes.

The test creates only `DelphiMcpTest_<run-id>_*` services under `LocalService`, grants access only to its fixture/report directories, checks Session 0/PID/account, normal shutdown and failure code/report, then deletes the services. On a hang it retains a snapshot and terminates only the verified fixture PID. `--cleanup <manifest>` applies only to that run's remaining services.

A raw `StartServiceCtrlDispatcher` callback is a Windows-created thread, not `TThread`. The verified EurekaLog scenario sets `System.IsMultiThread := True` before dispatch and explicitly enables EurekaLog **inside the service worker**, restoring its previous state afterward. Do not enable handlers in unrelated system threads. Without thread activation, the test found fallback RTL handling → `TThread.Synchronize` → hang while the main thread remained in the SCM dispatcher. `SvcMgr` requires its own Service profile and lifecycle scenario.

`dpt_build_and_run` performs one selected build/run; `dpt_export_build_environment` exports a private environment/manifest. `rsm_backend_info` and `rsm_analyze` read procedures, locals, types, imports and source metadata with explicit static-address limits. The installer builds DPT, RsmDesk and the inspector; `-RsmExe`, `--rsm-exe` or `DELPHI_RSM_INSPECTOR_EXE` selects another inspector. Details, exit codes, export licensing and provenance: [DPT.md](DPT.md).

Restart the intended IDE after updating its package. For RSM, source paths, design packages and CPU view, follow [DEBUG_TROUBLESHOOTING.md](DEBUG_TROUBLESHOOTING.md). `scripts/start_test_ide.py --with-user-packages` supports real projects in an isolated copied profile; the default launcher targets minimal fixtures.
