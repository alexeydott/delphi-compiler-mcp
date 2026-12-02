# Prepare and debug Linux64 targets

The MCP runs on Windows with the selected Delphi IDE. Linux64 is an x86-64
remote target: the IDE uses PAServer for deployment and its Linux debugger for
execution, source breakpoints, stepping and evaluation. The Windows ToolsAPI
package remains a Win32 IDE package. This does not install Delphi or the MCP
server on Linux.

## Select the platform deliberately

Call `list_build_platforms` before choosing a new target. It reports the three
targets implemented by this adapter (`Win32`, `Win64`, `Linux64`) and actual
compiler/RTL presence under the selected IDE. It neither selects the newest IDE
nor proves a license, project compatibility, imported SDK or live PAServer.
Ask the user which available platform/configuration to use unless the task or
conversation already selects it. Do not silently switch a Windows project to
Linux because a compiler exists.

The exact Linux platform name is `Linux64`. `Linux`, Win64 and Linux64 are not
interchangeable. `dcclinux64.exe`, RTL/DCUs, SDK configuration and PAServer must
belong to the selected Delphi toolchain. The package ABI is still validated for
BDS 23.0; a newer DocWiki page does not authorize mixing another release's files.

## Establish the remote environment

Record the selected Delphi root/release, Linux distribution/version, `uname -m`,
PAServer version, profile/SDK names, application versus library host, arguments,
working directory and required deployed libraries/data. For WSL, identify the
actual distro and confirm the host/port from the selected profile; neither the
default distro nor port 64211 is universal. A Linux PID belongs to that remote
system and must never be used with Windows OpenProcess/taskkill or local GUI
attachment.

Use the PAServer archive from `<selected-IDE>/PAServer`, for example
`LinuxPAServer23.0.tar.gz` for BDS 23.0. Inspect/extract it to a private Linux
directory, keep its shipped debugger/libraries together, and read its actual
`paserver -help`. Different versions need separate directories and ports. For an
authorized setup, run the selected PAServer under the intended unprivileged user
with a private writable scratch directory. Prefer a passfile for credentials;
never print/store passwords in MCP calls, public logs or Git. Keep access scoped
to the required development host. Do not use unrestricted file access or run as
root as a generic troubleshooting step.

The Linux system needs the development/runtime libraries for the actual target
and imported SDK. Check its distribution's package names before installing;
refresh the SDK cache after relevant library/header changes. Avoid copying a
Windows DLL or another distribution's libc into the target. For FMX, the selected
toolchain needs the separately supported FMXLinux setup; VCL is Windows-only.
The Windows Autopilot/SCM/EurekaLog/RsmDesk workflows do not become Linux tools by
changing `platform`. Linux GUI control needs a separately validated bridge.

In the selected IDE's Connection Profile Manager, create/test a **Linux64**
profile with the actual host/port and credentials. Import the matching Linux SDK
through SDK Manager. Credentials stay in that IDE profile. Importing a profile
alone does not import an SDK, and importing an SDK does not keep PAServer running.
An unsupported/newer Linux distribution needs execution evidence; availability
in SDK Manager is not a vendor compatibility guarantee.

## Prepare, build and launch through MCP

1. Connect to the explicitly chosen IDE PID. Use an existing compatible project
   or a dedicated IDE; preparation refuses to replace another active project.
   The running package must advertise `Linux64` in `debug_status.debug_platforms`.
   An older loaded package is refused before Linux preparation or launch; install
   the update and restart that IDE. Restart the MCP connection to load new tools.
2. Call `debug_prepare_project(project=<absolute-dproj>, platform="Linux64")`.
   Inspect `linux.available_profiles`, `available_sdks`, `issues` and `ready`.
   This discovery does not probe the network by default or open a wizard.
3. Select existing entries explicitly with `remote_profile` and `sdk_name`.
   `add_platform=true` adds/enables Linux64 only if that IDE and project support
   it. `test_connection=true` performs a PAServer check using the IDE's stored
   credentials, with no retry dialog and a bounded abort callback. Preparation
   and selections are in memory; no project or global default is saved.
4. Inspect `platform`, `config`, `target`, local `debug_source_paths` and
   `linux`. SDK root macros are expanded by the actual IDE. Missing compiler
   support, target enablement, profile, SDK or local cache are distinct issues.
   A failed connection never means the target was launched. `ready=true` is
   preflight readiness, not a successful build/deployment/debug session.
5. `build(project=..., platform="Linux64", config="Debug",
   msbuild_properties=<linux.msbuild_properties>)` rebuilds through the selected
   MSBuild/SDK. Keep the returned Profile/PlatformSDK pair so a command-line build
   cannot choose another default. An explicit `.dproj`/`.groupproj` is required;
   a bare DPR/DPK with no adjacent project cannot supply SDK/linker settings.
6. Set an absolute **local Windows source** breakpoint with a one-based line.
   `debug_launch(project=..., platform="Linux64", config="Debug", args=[...])`
   uses IDE Run/F9, which can compile changes, deploy and launch remotely. It
   validates prerequisites/connection and an x86-64 ELF application first.
   A DLL/shared object needs its executable host, not direct execution. Linux
   arguments go through the IDE's Run Parameters tokenizer on Windows before
   being sent to the Linux debugger. Pass an array; do not add shell quoting or
   assume `$HOME`/shell expansion. Windows argument behavior is preserved.
7. Await `debug_wait_for_stop`, then inspect `debug_status`, source/line,
   `debug_stack_trace` and known `debug_evaluate` expressions. Verify a known
   value and initialized local before trusting further evaluations. Poll a
   pending evaluation by its returned ID. Resume before interacting with a target.
8. Exercise step into/over/out, continue and observed exit. `debug_pause` delegates
   to the Linux backend; await an actual stop. It never invokes the Windows pause
   helper or a Windows process API on the Linux PID. Stop terminates the launched
   target through the IDE. Disconnect leaves it alone.

Linux preparation uses an existing Debug/test configuration, debug information,
local symbols, embedded debug info, stack frames and disabled optimization. It
does not change inherited search paths/defines. Persist corresponding settings
in the project's Linux Debug configuration when ordinary F9 must retain them
across IDE restarts. Inspect the project diff and deployment configuration.
Linux symbols belong to the matching ELF build; Windows PE/RSM checks are not
Linux symbol validation. Do not strip/replace the target after building. Source
paths refer to the matching local checkout, including the selected POSIX RTL.

## Limits and failure recovery

Linux build/debug support does not establish Linux semantic LSP support in a
particular lookup/DelphiLSP version. Use target-correct IDE settings when that
backend supports them; inspect capabilities/provenance. Do not present a Win64
compiler model/DCUs as Linux binding. Indexed search remains available for
candidate discovery with its documented approximation limits.

- Linux64 **Attach to Process is unsupported by the Delphi debugger**. The bridge
  rejects `debug_attach` while the Linux project is selected. Launch via PAServer.
  The bridge's hardware data-breakpoint implementation remains Windows-only;
  status omits attach/data-breakpoint capabilities for Linux. Inspect backend
  expression/step behavior instead of assuming parity for every Pascal feature.
- `accepted=true` only acknowledges a requested IDE action. A remote deployment
  may take longer than a local launch. If no debug process appears, status can
  report `launch_pending`; inspect the IDE's compilation/deployment messages and
  PAServer privately. Never repeat launch solely because a wait timed out.
- A successful TCP connection is not authenticated PAServer/version validation.
  A valid SDK cache is not a running PAServer. Confirm both and inspect loader
  errors/deployed libraries if the executable cannot start.
- For source prompts, stale values or CPU view, rebuild the exact Linux target,
  inspect source revision and deployment output, stop at a known Pascal line and
  compare values. Adding unrelated Windows DCU paths does not repair Linux symbols.
- Linux LLDB may report `tsNone` for a thread at a source breakpoint and label a
  process `[vdso]`. Status retains the backend's label/state, adds the local
  project target, and reads source position only while the Linux process is
  observed stopped. Verify the actual source line and values; do not interpret
  the `[vdso]` label as a Windows executable or as the target's build identity.
- An isolated `-r<test-root>` IDE also needs private copies of the selected
  `.profile`, `.sdk` and `EnvOptions.proj` under its own AppData root. A registry
  clone alone lets Test Connection succeed while F9 deployment fails with
  "Specified profile not found". `scripts/start_test_ide.py` copies these private
  definitions without copying the SDK cache or changing the normal profile.
- Keep services/daemons/library hosts separate from a console launch. Specify an
  appropriate harness and lifecycle; do not change a system service or attach
  arbitrary existing Linux processes to bypass the vendor limitation.

## Repeatable acceptance

Start an owned disposable IDE with `scripts/start_test_ide.py`, then pass its
recorded PID/discovery directory to `scripts/test_linux_debug.py`:

```powershell
.\.venv\Scripts\python.exe scripts\test_linux_debug.py `
  --ide-pid <owned-test-IDE-PID> --bridge-dir '<recorded-directory>' `
  --remote-profile '<existing-Linux64-profile>' --sdk-name '<existing-Linux64-sdk>'
```

The script copies a generic console fixture into ignored artifacts, validates
75 MCP schemas, builds through the returned SDK/profile pair and checks actual
source stops, values 40 -> 42/local 42, argument values/lengths, stack/threads,
step into/over/out, conditional source breakpoints, exit and repeated pause.
Negative checks cover invalid profile/SDK/configuration, wrong ELF targets and
unsupported Linux attach. It removes only its own points and resets only its
exact disposable target on cleanup. It does not start/reconfigure PAServer or
operate user projects. Private evidence stays in `tests/artifacts/linux-live-results.json`.

## Primary references

- [Debugging multi-device applications (Florence)](https://docwiki.embarcadero.com/RADStudio/Florence/en/Debugging_Multi-Device_Applications): Linux setup, IDE Run deployment and attach limitations.
- [Linux application development (Athens)](https://docwiki.embarcadero.com/RADStudio/Athens/en/Linux_Application_Development): BDS 23.0 environment, SDK and application types.
- [Installing PAServer on Linux (Athens)](https://docwiki.embarcadero.com/RADStudio/Athens/en/Installing_the_Platform_Assistant_on_Linux): matching archives and coexistence.
- [PAServer command-line help (Athens)](https://docwiki.embarcadero.com/RADStudio/Athens/en/PAServer,_the_Platform_Assistant_Server_Application): scratch directory, passfile, port and connection checks.
- [Preparing a project for debugging](https://docwiki.embarcadero.com/RADStudio/Athens/en/Preparing_a_Project_for_Debugging) and the selected IDE's `ToolsAPI.pas`, `PlatformAPI.pas`, `DCCStrs.pas`, `CodeGear.Profiles.Targets` and compiler help are the local API/build contract.
