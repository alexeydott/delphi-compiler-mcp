# Installation, LSP and testing FAQ

**Can an agent prepare Linux debugging and discover build platforms?** Use
`list_build_platforms`, then confirm the desired target with the user unless it
was already specified. `debug_prepare_project(platform="Linux64")` reports the
project's supported/enabled target, existing profiles/SDKs, expanded local SDK
cache and optional PAServer connection check. Explicit `remote_profile`,
`sdk_name` and `add_platform` configure the project in memory. Build with the
returned `linux.msbuild_properties`; `debug_launch` uses IDE F9 deployment.
Linux attach and this bridge's data breakpoints remain unsupported. Read
[LINUX_DEBUG.md](LINUX_DEBUG.md); Windows process/GUI/RSM assumptions do not apply.

**Why does lookup report a missing DB under a Windows sandbox path?** The shell
and MCP host can have different `LOCALAPPDATA` values. Do not reconstruct a
previous MCP database path from shell environment variables or copy its hash.
Read the installed profile or use the owning MCP's exact returned path. Hybrid
creates its own isolated project indexes; a standalone project index must be
initialized explicitly before CLI search. Diagnose the path/readiness failure
and retry lookup. Follow [LOOKUP_SEARCH.md](LOOKUP_SEARCH.md) for both MCP
interfaces, CLI/library/project examples and appropriate use of `rg`.

**How can an agent index code and control an ordinary Debug/F9 application by itself?** Follow [AGENT_WORKFLOW.md](AGENT_WORKFLOW.md). Installation now includes the selected IDE's Autopilot package. Use the recorded helper to persist Debug-only defines/search paths, then review guarded early bridge startup in the application's DPR. A server EXE, an IDE bridge and an application bridge are three different requirements. External MSBuild switches do not configure later F9 runs. The guide covers isolated CLI/hybrid indexes, startup dialogs, exact PID control and alternating GUI actions with stopped-frame inspection.

**How do I launch debugging and resolve CPU view or source/DCU mismatches?** Follow [DEBUG_TROUBLESHOOTING.md](DEBUG_TROUBLESHOOTING.md). It covers ordinary F9 launches, RSM after external builds, source paths, design packages, attach and independent value checks.

**Can the debugger stop when memory changes?** `debug_set_data_breakpoint` creates a hardware write watch with an optional Pascal condition. Manage its ID through `debug_list_data_breakpoints` and `debug_remove_data_breakpoint`. A write of the previous value also stops; use a condition to compare against a baseline. Pointer distinctions, address lifetimes, sizes and actual Win32/Win64 checks are documented in [DATA_BREAKPOINTS.md](DATA_BREAKPOINTS.md).

**Which DPT features are integrated?** Actual `DProjPrintConfigs` and related project queries, `Lint`, DCU/PE analysis and binary-index queries. OpenUnit opens a source file/line through the existing authenticated ToolsAPI bridge with an explicit IDE PID. The installer also registers `dpt://` in HKCU; `dpt_make_url` escapes the link. Setup, dependency sources, Java/FitNesse and comparison with upstream are in [DPT.md](DPT.md).

**What does the updated lookup add?** The pinned lookup/DelphiAST pair adds selected-compiler context indexing, scope-aware approximate candidates, physical UTF-16 ranges/include ownership, mixed Pascal CLI inputs and parser/index performance repairs. See [LOOKUP_UPDATES.md](LOOKUP_UPDATES.md) for exact revisions, activation and safe library migration. Before cross-unit navigation, the fork waits for the native compiler model to process current open buffers. Preparation is shared between requests, bounded by `native_timeout` and charged to the same recovery budget. Clients do not need additional declaration-module requests. Hybrid restores its owned DelphiLSP after a crash, EOF or timeout, replaying configuration and unsaved buffers. `lsp_connect` accepts `native_restart_attempts=3`, `native_timeout=20` and `native_health_interval=30`; inspect `lsp_index_status.status.native.restart` for state and budget. Successful requests do not replenish the session budget. Zero attempts disables recovery; a zero health interval disables only idle checks. After exhaustion, indexed search remains available with `approximate=true`; explicitly reconnect for a new native session. Capabilities discovered after late recovery also require reconnecting.

**Why can an LSP request take longer than 20 seconds?** The frontend accounts for recovery and returns `request_timeout` from `lsp_connect` (195 seconds by default). The installer sets only this Codex entry's `tool_timeout_sec` to at least 300, preserving a larger user value, comments and other servers. Other clients need a deadline longer than `request_timeout`; increase it for a larger recovery budget. This applies to LSP reads, not replay of debugger/GUI commands.

**Which Delphi should be used on another machine?** On first installation, ask the user for the version and IDE root. The installer validates version metadata, records absolute paths and generates client configuration. Do not treat `D:\Embarcadero RAD Studio\23.0` as a universal location. Reuse an existing explicit selection without asking again. See [INSTALL.md](INSTALL.md).

**Where does lookup come from?** Use [alexeydott/delphi-lookup](https://github.com/alexeydott/delphi-lookup). Source builds require submodules. Hybrid needs the EXE, SQLite DLLs and adjacent `LSP` Python directory. Installing only an old `delphi-lsp-server.exe` does not provide hybrid support. Bootstrap records the actual revision and `hybrid_available` status.

**Is a separate lookup MCP registration required?** This adapter launches the same LSP fork directly, so it is optional. A separate vendor MCP can serve other clients, but duplicate simultaneous sessions may load two native compiler models. Choose one primary route.

**How do the three backends differ?** `delphi` directly uses the selected IDE's DelphiLSP and actual capabilities. `lookup` is the standalone indexed-candidate server. `hybrid` combines native DelphiLSP, background project/worktree indexes and a shared read-only library database. Hybrid requires the updated fork, Python 3.11+ and `.delphilsp.json` for the correct project configuration.

**How do I use hybrid?** Call `lsp_connect(workspace=..., backend="hybrid", settings_file=...)`, then `lsp_index_status`. Wait for the project index and use `lsp_search_identifiers(scope="project"|"index"|"all")`. Select candidates, then request definition/hover at the **original use site**. `lsp_type_definition` and other native operations depend on advertised capabilities. All LSP positions are zero-based UTF-16 offsets.

**Why might a returned overload be wrong?** An indexed name match does not establish binding. Navigation exposes `provenance` (`native`/`index`) and `approximate`; indexed fallback remains approximate in hybrid sessions. Verify current source, compiler settings and native definitions. Indexed references are lexical candidates, not complete semantic analysis. On DelphiLSP 23.0, `declaration` can toggle the enclosing routine's declaration; use definition, hover and signature help at the call site to resolve the callee.

**Are unsaved changes supported?** Updated standalone lookup and hybrid accept buffers through `lsp_open_document` when synchronization is advertised. They do not overwrite source files. The native model sees the buffer; a new unsaved symbol is not thereby persisted into the index. Older servers without synchronization explicitly refuse unsaved text.

**When should I reindex?** Use `lsp_reindex` after saved source/include edits; force a full reparse when parser changes require it. After project/compiler/define changes, regenerate IDE settings and reconnect. A branch switch that changes configuration also requires reconnecting. Inspect publication status through `lsp_index_status`. Hybrid publishes an isolated project snapshot outside Git and keeps the shared library database read-only. Standalone also supports `lsp_index_workspace` with a separate project database. Do not run concurrent manual writers against one database.

**Why is native unavailable while the index works?** Inspect `status.native.reason`, executable, Delphi root and capabilities. Common causes include missing/ambiguous `.delphilsp.json`, the wrong compiler DLL, foreign IDE paths or incomplete installation. Indexed fallback does not verify native model health. Preserve the reason and do not treat empty results as proof a symbol does not exist.

**What does 100% coverage mean?** A clean run executed every measured Python statement and branch in the MCP package. It is not 100% Pascal coverage, proof of defect-free behavior or certification of other IDE releases. Native DUnitX and live IDE/GUI scenarios provide separate evidence. See [TESTING.md](TESTING.md) and [VALIDATION.md](VALIDATION.md).

**Can I repeat a timed-out command?** Inspect state before repeating a mutation. Native `-32002` means cancellation before execution; `-32001` means execution started and its outcome is unknown. There is no automatic replay. Dependent GUI steps stop after errors/timeouts; first inspect modal dialogs and process state.

**What build management and static-symbol tools are available?** `dpt_build_and_run` performs one selected build/run; `dpt_export_build_environment` exports a private environment with a manifest. `rsm_backend_info` and `rsm_analyze` read procedures, locals, types, imports and sources from RSM, with explicit static-address limitations. The installer builds DPT, RsmDesk and the inspector. Select another inspector with `-RsmExe`, `--rsm-exe` or `DELPHI_RSM_INSPECTOR_EXE`. Arguments, exit codes, export licensing and provenance are covered in [DPT.md](DPT.md).
