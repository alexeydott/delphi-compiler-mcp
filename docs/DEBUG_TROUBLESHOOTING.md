# Debug launches and source/symbol troubleshooting

These workflows are verified with BDS 23.0 for Win32 and Win64. On another machine, use the installation profile and ask the user if no IDE has been selected. `scripts/install.ps1 -DelphiPath <selected-IDE>` updates the installed skill and copies this guide with AGENTS.md.

## Ordinary F9 in a fresh IDE

To make this route autonomous rather than dependent on manual startup steps, prepare both IDE and application bridges using [AGENT_WORKFLOW.md](AGENT_WORKFLOW.md). Its project helper persists the required Debug settings; guarded bridge startup must run before the dialogs the agent needs to operate.

1. Restart the selected IDE with its matching debugger package and required design packages. Open the intended `.dproj` through the IDE, select the required Debug configuration/platform, and set a breakpoint on an executable Pascal line.
2. After changes to defines, compiler version or DCU paths, build the project in that IDE. A native IDE build supplies the compiler's in-memory debug tables. An external build/attach workflow additionally needs matching RSM, as described below; a source-path change does not replace symbol tables.
3. Press F9 from the editor and wait for compilation and actual process creation. For Autopilot IDE automation, discover the editor form and send `F9` there; sending a shortcut to a different form does not prove the Run action executed. A long synchronous GUI request may return `started=true` while compilation continues. Inspect the IDE/process before another action.
4. Complete ordinary application startup. A normal Debug configuration may omit Autopilot; if no application bridge is compiled, an agent cannot drive that application's forms through it. Use the user's manual reproduction, or an explicitly selected instrumented test configuration. A bridge initialized after login is unavailable before login. Do not silently change the DPR to turn an ordinary-F9 test into an instrumented launch.
5. At the breakpoint, inspect the actual editor, source line, stack and independently known values. For automatic-source acceptance, do not call `debug_open_unit` to repair the view first. No source-file prompt and a correct source editor, rather than CPU view, must be observed. The ordinary F9 route was checked separately from MCP prepare/launch and external attach.
6. Check a step or a known write, remove only your test breakpoints and continue. A hardware write stop may show the writing instruction or the following source line. A system break-in without a Pascal frame is a different case from a source breakpoint.

## MCP build, launch or attach

1. Identify the project, target architecture/configuration, exact EXE/host, working directory and arguments. Verify the selected IDE with `toolchain_info`. Preserve existing project state; use an owned IDE PID/registry root for disposable tests.
2. Call `compile(project=<absolute.dproj>, platform="Win32"|"Win64", config="Debug", rebuild=true, map_file=true)`. Rebuild after define, DCU-path or platform changes. Check `success`, the full log and actual EXE. For Debug MSBuild projects, MCP enables debug information, local symbols, stack frames and debug DCUs, disables optimization and creates RSM (`DCC_RemoteDebug=true`).
3. Verify a fresh adjacent `.rsm` from that exact EXE. Do not substitute another build's RSM/MAP/DCUs. If post-build processing changes the EXE, recheck symbol compatibility. Disable instrumentation only through the project's intended diagnostic profile/switch.
4. Use `debug_connect` for the intended IDE PID. Call `debug_prepare_project` with the same platform/config **before** adding breakpoints. Check `target` and `debug_source_paths`: required directories must be present and `unresolved` macros addressed. Changes are in memory; project files are not automatically saved.
5. Set your own breakpoint using an absolute file and executable line. `debug_launch` uses the IDE Run command and may compile with IDE settings. Custom external MSBuild properties are not automatically transferred into the IDE. If settings differ, choose a consistent IDE profile or run the already verified EXE and `debug_attach` to its exact PID after preparing the matching project.
6. Attach may initially stop in a system thread without a Pascal frame. Continue to your source breakpoint. `accepted` confirms a request, not a successful launch/attach. Await `debug_wait_for_stop`; verify PID, EXE, `state="stopped"`, file, line and stack.
7. If CPU view remains selected after a system attach stop, `debug_open_unit(file=<stopped-file>, line=<line>)` opens source in the connected IDE and returns its actual position. Check a known field/local against independent expected values before trusting addresses for data watches. Confirm a value transition on the next statement/write, then resume the normal Autopilot scenario.
8. Remove your own breakpoints. `debug_detach` preserves the process; `debug_stop` terminates an IDE-launched debuggee. Never terminate by executable name or replay a mutation with an unknown outcome after timeout.

## FAQ

**Repeated Source File Not Found prompts.** Compiler search paths and debugger source paths serve different purposes. On prepare/launch/attach, the bridge merges existing `Debugger_DebugSourcePath`, the project root, project-module directories, active `DCC_UnitSearchPath` and selected RTL/VCL/FMX sources. Relative paths resolve from the `.dproj`; macros use the selected platform/config. Inspect the prepare result. After replacing a BPL, restart the owned IDE and prepare again: a running IDE retains its loaded package. Missing library source must come from **the matching build**, not an arbitrary file with the same name.

**CPU view, `----` code bytes, incorrect Self/fields or C++-style Pascal method names after attach.** Verify exact process and EXE/RSM/source consistency first. On BDS 23.0, a control fixture built externally without RSM stopped at a source line but returned an incorrect field; fresh RSM fixed both targets. Source paths alone did not fix this. Rebuild Debug with RSM and start a new debug session. RSM holds symbol tables; MAP provides an address map. CPU view at an initial system stop, assembly or code without debug information can be normal. Assess symbol health at a known Pascal line.

**DCU/source mismatch.** Compare compiler version, platform/config, defines and unit-path order in the full build log. Use separate DCU output directories per platform/config and rebuild. Do not blindly delete shared vendor DCUs. `dpt_analyze_dcu` identifies compiler/platform/dependencies; `dpt_project_info` reports selected paths. Finding a DCU in a directory does not establish which file the linker used. `.delphilsp.json` configures LSP; the debugger separately uses its own symbols and source paths.

**Class TPaintBox or a third-party class is missing when opening DFM.** Check loaded design packages in the selected IDE. This is designer registration, rather than DCU search. The isolated launcher preserves standard packages registered with absolute paths inside the selected IDE as well as `$(BDS)` paths. `scripts/start_test_ide.py --with-user-packages` retains user design packages from a copied profile, excludes old MCP/Autopilot bridges and adds the current ones. It preserves the normal profile and other IDE versions. Never accept component deletion or save a damaged DFM.

**Attach is accepted but no debug process appears.** Prepare a matching project first. An empty BDS 23.0 IDE could silently ignore AttachProcess; the bridge now refuses before calling it. Await the outcome while `starting`. `attach_failed` means no debug process appeared within the wait interval. Inspect actual PID/state before deciding the next action.

**Project switches without losing paths.** `compile`/`build` accept `msbuild_properties={"WithFeature":"true"}` for `.dproj/.groupproj`. Values are separate argv entries with MSBuild `%` and `;` escaping. BDS/DCC/MSBuild/platform/config properties are reserved; paths/defines have separate parameters. Those explicit overrides replace project values, so prefer a project feature switch. Do not import another project's defines for one option.

**GUI calls fail while stopped.** Continue the debuggee. On a main-thread timeout, inspect modal dialogs and `started`; never resend an already queued command. Use `click(mode="message")` for modal opening and `set_checked` plus state checks for radio buttons/checkboxes.

**IDE main thread busy after an external build.** Inspect forms and modal text through Autopilot. The IDE may be waiting to reload a project/source changed on disk. Check contents and unsaved edits before responding, then prepare again and inspect state. An unnamed VCL MessageDlg can expose discovered paths such as `.Message`/`.Yes`, while its synthetic form identifier is not its Name. Such a timeout alone does not prove debugger transport is hung.

## Regression checks

Run `scripts/test_source_paths.py --ide-pid <PID> --bridge-dir <directory>` in a fresh owned IDE; repeat with `--attach` in another fresh IDE. The script performs an external compile, resolves a separate object unit, reads field/local values `41` and checks output `83` on Win32/Win64. The fixture deliberately disables project RemoteDebug to verify MCP's Debug override and fresh RSM. Logs/JSON remain in ignored `tests/artifacts`.

References: [RSM Debug File](https://docwiki.embarcadero.com/RADStudio/Alexandria/en/RSM_Debug_File), [Preparing Files for Remote Debugging](https://docwiki.embarcadero.com/RADStudio/Alexandria/en/Preparing_Files_for_Remote_Debugging). Their symbol-table descriptions are supplemented by execution checks on the selected installation; other releases are not certified here.
