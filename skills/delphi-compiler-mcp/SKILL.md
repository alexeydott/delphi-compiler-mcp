---
name: delphi-compiler-mcp
description: Build and debug Delphi projects with RAD Studio ToolsAPI, navigate and search Pascal code through native DelphiLSP or delphi-lookup LSP, run verified Autopilot GUI scenarios, and investigate GUI, DLL, console and service crashes or hangs with EurekaLog tools.
---

# Delphi compiler and diagnostics

Read [references/AGENTS.md](references/AGENTS.md), the client-independent workflow copied by the installer. When using the source checkout before installation, read its root [AGENTS.md](../../AGENTS.md) instead. It contains the build/debug loop, configurable bridge discovery, Autopilot scenario rules, EurekaLog/WinSDK diagnostic selection, four application scenarios and test requirements.

Local checkout: `D:\tools\delphi-compiler-mcp`. Default Delphi: `D:\Embarcadero RAD Studio\23.0`. MCP registration: `delphi-compiler-mcp`, using the checkout's isolated `.venv\Scripts\python.exe -m delphi_mcp_server.main`. Discover the installed tools and schemas; do not assume another client's tool namespace.

Use delphi-lookup before Pascal changes, confirm current signatures in source, and validate with real builds. Use Autopilot for Delphi GUI interactions; resume a target stopped at a debugger breakpoint first. Preserve unrelated IDE state/processes. State the actual tests and evidence; an MCP handshake is not a GUI/debugger acceptance test.
