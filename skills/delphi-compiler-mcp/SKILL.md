---
name: delphi-compiler-mcp
description: Build and debug Delphi projects with RAD Studio ToolsAPI, navigate and search Pascal code through native DelphiLSP or delphi-lookup LSP, run verified Autopilot GUI scenarios, and investigate GUI, DLL, console and service crashes or hangs with EurekaLog tools.
---

# Delphi compiler and diagnostics

Read [references/AGENTS.md](references/AGENTS.md), the client-independent workflow copied by the installer. When using the source checkout before installation, read its root [AGENTS.md](../../AGENTS.md) instead. It contains the build/debug loop, configurable bridge discovery, Autopilot scenario rules, EurekaLog/WinSDK diagnostic selection, four application scenarios and test requirements.

On a new machine, ask the user which Delphi version and IDE root to use before installation. Do not copy a path from another workstation or silently choose the newest IDE. Reuse an explicit choice already made in this conversation. Run `scripts/install.ps1 -DelphiPath <chosen-root> -DelphiVersion <BDS-version>` from the checkout; read [references/docs/INSTALL_RU.md](references/docs/INSTALL_RU.md) for dependency sources and setup options.

After installation, read [references/INSTALLATION.json](references/INSTALLATION.json) for the actual IDE, checkout, interpreter and companion paths. The active machine profile is `%LOCALAPPDATA%\delphi-compiler-mcp\active-installation.json`; generated `mcp_config.json` belongs to that profile. Configure scripts and MCP arguments from these values. Discover the installed tools and schemas; do not assume another client's tool namespace. The native debugger package is validated for BDS 23.0 only; another selected version needs its own package validation or the explicit compiler-only installation.

EurekaLog is optional. For native Delphi exceptions, leak checkpoints, shutdown leak reports, corruption investigations and optional FastMM diagnostics, read [references/docs/DEBUG_WITHOUT_EUREKALOG_RU.md](references/docs/DEBUG_WITHOUT_EUREKALOG_RU.md). It lists the inputs an agent needs, the GUI/console/DLL/service variants and the limits of stock memory diagnostics.

Use delphi-lookup before Pascal changes, confirm current signatures in source, and validate with real builds. Use Autopilot for Delphi GUI interactions; resume a target stopped at a debugger breakpoint first. Preserve unrelated IDE state/processes. State the actual tests and evidence; an MCP handshake is not a GUI/debugger acceptance test.

Use the current `alexeydott/delphi-lookup` fork. Prefer its hybrid route via `lsp_connect(backend="hybrid")` for native navigation plus background project/shared-index search; inspect `lsp_index_status`, `provenance` and `approximate`. Updated lookup supports unsaved synchronization; persisted index candidates remain approximate. See [references/docs/FAQ_RU.md](references/docs/FAQ_RU.md) for backend choice, refresh and installation questions.
