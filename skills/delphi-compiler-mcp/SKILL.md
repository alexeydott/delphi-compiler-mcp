---
name: delphi-compiler-mcp
description: Build and debug Delphi projects with RAD Studio ToolsAPI, navigate and search Pascal code through native DelphiLSP or delphi-lookup LSP, run verified Autopilot GUI scenarios, and investigate GUI, DLL, console and service crashes or hangs with EurekaLog tools, DPT build management and RsmDesk static symbol analysis.
---

# Delphi compiler and diagnostics

Call `list_build_platforms` to inspect actual Win32/Win64/Linux64 compiler/RTL
availability. Ask the user to select the target unless the current task already
selects it. For Linux64, follow [references/docs/LINUX_DEBUG.md](references/docs/LINUX_DEBUG.md):
matching PAServer, imported SDK, explicit profile/SDK selection, in-memory
preparation, MSBuild properties, IDE F9 deployment, remote PID scope and verified
source stops. Linux Attach to Process and the bridge's data breakpoints are not
supported. Windows GUI, RSM, SCM and pause-helper assumptions do not apply.

For Delphi code search, use the dedicated `delphi-lookup` skill or read
[references/docs/LOOKUP_SEARCH.md](references/docs/LOOKUP_SEARCH.md). It explains
MCP versus CLI search, project/library scopes and missing-DB recovery. A Windows
sandbox shell can have a different `LOCALAPPDATA` from the MCP host: use literal
paths from status/results or the adjacent installation profile, never a copied
`mcp-<hash>` under a reconstructed environment path. Initialize a missing
standalone project DB and retry lookup; hybrid owns its own index creation.

For a complete research/debug task, read [references/docs/AGENT_WORKFLOW.md](references/docs/AGENT_WORKFLOW.md). It connects isolated lookup indexing to native navigation, prepares persistent Debug/F9 instrumentation, starts the application bridge before startup dialogs when needed, and alternates verified GUI actions with breakpoint inspection. Read `agent_workflow` and `components.ide_autopilot` in the installation profile for actual helper/package paths. Preview/apply project settings through the recorded helper; inspect DPR startup separately. External MSBuild switches alone do not enable automation for a later ordinary F9.

For source-file prompts, CPU view, incorrect fields after attach or missing designer classes, read [references/docs/DEBUG_TROUBLESHOOTING.md](references/docs/DEBUG_TROUBLESHOOTING.md). Use a fresh Debug rebuild with matching RSM, prepare the selected project/PID, inspect returned source paths and verify known values before trusting memory addresses.

Read [references/AGENTS.md](references/AGENTS.md), the client-independent workflow copied by the installer. When using an uninstalled source checkout, read `AGENTS.md` at that repository's root instead. It contains the build/debug loop, configurable bridge discovery, Autopilot scenario rules, EurekaLog/WinSDK diagnostic selection, four application scenarios and test requirements.

On a new machine, ask the user which Delphi version and IDE root to use before installation. Do not copy a path from another workstation or silently choose the newest IDE. Reuse an explicit choice already made in this conversation. Run `scripts/install.ps1 -DelphiPath <chosen-root> -DelphiVersion <BDS-version>` from the checkout; read [references/docs/INSTALL.md](references/docs/INSTALL.md) for dependency sources and setup options.

After installation, read [references/INSTALLATION.json](references/INSTALLATION.json) for the actual IDE, checkout, interpreter and companion paths. The active machine profile is `%LOCALAPPDATA%\delphi-compiler-mcp\active-installation.json`; generated `mcp_config.json` belongs to that profile. Configure scripts and MCP arguments from these values. Discover the installed tools and schemas; do not assume another client's tool namespace. The native debugger package is validated for BDS 23.0 only; another selected version needs its own package validation or the explicit compiler-only installation.

EurekaLog is optional. For native Delphi exceptions, leak checkpoints, shutdown leak reports, corruption investigations and optional FastMM diagnostics, read [references/docs/DEBUG_WITHOUT_EUREKALOG.md](references/docs/DEBUG_WITHOUT_EUREKALOG.md). It lists the inputs an agent needs, the GUI/console/DLL/service variants and the limits of stock memory diagnostics.

Use delphi-lookup before Pascal changes, confirm current signatures in source, and validate with real builds. Use Autopilot for Delphi GUI interactions; resume a target stopped at a debugger breakpoint first. Preserve unrelated IDE state/processes. State the actual tests and evidence; an MCP handshake is not a GUI/debugger acceptance test.

Use the current `alexeydott/delphi-lookup` fork. Prefer its hybrid route via `lsp_connect(backend="hybrid")` for native navigation plus background project/shared-index search; inspect `lsp_index_status`, `provenance` and `approximate`. Updated lookup supports unsaved synchronization; persisted index candidates remain approximate. See [references/docs/FAQ.md](references/docs/FAQ.md) for backend choice, refresh and installation questions.

For a native LSP crash/hang, inspect `status.native.restart` before reconnecting: the published fork restores project settings and unsaved buffers within a total session budget. Tune `native_restart_attempts`, `native_timeout` and `native_health_interval` through `lsp_connect`; ensure the client's deadline exceeds the returned `request_timeout`. See the recovery section in the referenced AGENTS instructions. Do not apply LSP recovery rules to debugger or GUI mutations.

For memory corruption/value changes, use the real IDE's memory-write breakpoints, including conditions and pointer-slot/pointee distinctions: [references/docs/DATA_BREAKPOINTS.md](references/docs/DATA_BREAKPOINTS.md). A write of the same value also stops; resolve each address again after process/allocation changes.

For DPT `Lint`, `DProjPrintConfigs`, compiled DCU/PE dependency analysis, OpenUnit navigation and `dpt://` links, read [references/docs/DPT.md](references/docs/DPT.md). Use the recorded private Java/FitNesse paths and chosen project style; require fresh nonzero XML assertion counts. OpenUnit/URL opening goes through this authenticated PID-specific ToolsAPI bridge. URL handling does not grant permission to build/run arbitrary commands or replace another active project.

The same guide covers `dpt_build_and_run` (one explicit build/run, arguments, working directory, exit code or detached PID), `dpt_export_build_environment` (private licensed compiler/registry export, destination validation still required), and RsmDesk `rsm_analyze` (paged static procedures/locals/types/imports/source metadata). Verify module/sidecar provenance; unresolved offsets and legacy global metadata are not runtime addresses. Prefer existing compiler/LSP/debugger operations for the tasks they already handle.

Read [references/docs/LOOKUP_UPDATES.md](references/docs/LOOKUP_UPDATES.md) for the pinned parser/index pair, scope-aware approximate candidates and physical ranges, selected-compiler context export, mixed-source CLI indexing and shared-library copy migration. Use `-UpdateLookup` for managed activation; refresh a shared DB only when requested, through the recorded private source selection and backup workflow.
