# Debugging without EurekaLog

EurekaLog is optional for compilation, the native IDE debugger and LSP. Do not add it merely because an agent prefers its reports. Start with the native method appropriate to the observed issue. The advanced FastMM workflows below are a separate, optional choice.

## Information to give the agent

On a new machine, first select the **Delphi version and IDE root**, then use the installation profile. For a particular investigation, provide:

```text
IDE / version / root:
.dproj or .groupproj, branch/commit:
Target: Win32 / Win64; configuration and relevant defines:
Application: GUI / console / DLL + exact host / service + service name:
Arguments, working directory, data and exact reproduction steps:
Expected result and observed behavior:
Memory symptom: heap / private bytes / handles / GDI growth; AV / invalid free / corruption:
Memory manager: stock / replacement / unknown; EXE/DLL/BPL and shared-heap ownership:
Allowed actions: test-copy launch / attach / graceful stop or test-service restart:
Log/artifact directory; whether the application can shut down gracefully:
```

Obtain unknown details from project files, the installation profile and read-only diagnostics first. Ask only for missing choices or reproduction details, rather than paths already recorded by the installer. Obtain the actual PID after launch/SCM discovery; do not carry PIDs or memory addresses across sessions.

## Native debugger preparation

1. Check `toolchain_info`, IDE version, EXE/DLL architecture and target-platform availability. Find APIs with lookup and verify their actual declarations.
2. Build Debug with line/local information, stack frames, optimization disabled in suspect modules and suitable Debug DCUs. Preserve matching EXE/DLL and MAP/RSM for later address correlation. A custom configuration named Debug does not necessarily define `DEBUG`; inspect its defines.
3. Use `debug_prepare_project`, source breakpoint, launch/attach, `debug_wait_for_stop`, then stack/evaluate. Launch a DLL's actual host. For services, `eurekalog_service_status` discovers PID/account/arguments; this read-only SCM tool does not require EurekaLog.
4. Win64 pause uses the separate 64-bit helper beside the BPL. It creates a Windows break-in thread and a temporary IDE breakpoint, removed after stopping. The current thread may be a system thread: enumerate threads and request the relevant stack. No Pascal line in the break-in thread does not imply missing application symbols.
5. Check `EAccessViolation`/`EInvalidPointer` handling in the selected IDE's Language Exceptions settings. MCP does not expose exception-filter editing. Use the Autopilot IDE bridge in an authorized test IDE or an agreed manual step; preserve other people's filters and breakpoints.

## Leaks at graceful shutdown

For the stock Windows memory manager, enable this in the test EXE before reproduction:

```pascal
{$IFDEF DEBUG}
System.ReportMemoryLeaksOnShutdown := True;
{$ENDIF}
```

Shut down normally: close forms, stop and join worker threads, and release resource owners. `TerminateProcess`, debugger reset and crashes do not test correct finalization. The stock report is a dialog, not an automatic log with allocation stacks. Account for this in unattended runs; do not use it in Session 0. See [ReportMemoryLeaksOnShutdown](https://docwiki.embarcadero.com/Libraries/Florence/en/System.ReportMemoryLeaksOnShutdown) and [memory manager configuration](https://docwiki.embarcadero.com/RADStudio/Athens/en/Configuring_the_Memory_Manager).

Map reported types/sizes to owners: who creates/destroys objects, closes datasets/connections, clears collections or unsubscribes handlers? Check exception paths, early `Exit`, interface cycles and `FreeOnTerminate`. LSP/lookup find candidates; current source and reproduction establish the actual path.

Use `RegisterExpectedMemoryLeak`/`UnregisterExpectedMemoryLeak` only for a justified expected lifetime, checking the result. Do not hide unknown leaks. When another EXE/DLL/BPL owns the memory manager, setting this flag in the current module does not make it the shared-heap owner. Check runtime packages and shared-manager configuration.

## Runtime growth, long-lived processes and services

Use `System.GetMemoryManagerState(var State: TMemoryManagerState)` at equivalent checkpoints with the stock Windows MM. The tested 23.0 provides small-block counters and medium/large-block totals; verify types in the selected `System.pas`. Avoid old `AllocMemCount/AllocMemSize` and deprecated `GetHeapStatus` as the basis of a new test.

1. Warm up the scenario, finish asynchronous work and capture a baseline.
2. Perform N identical operations, then release their result/context normally. Capture a second snapshot in the same way. Log inputs, N, elapsed time and counters in the project's test-build logging.
3. Verify release of a known large block as a negative control and intentional retention as a positive control. Repeat the cycle. One RSS/private-bytes increase does not prove a leak; stable RSS does not exclude one.
4. Narrow retention by phase and object lifetime. Do not mask it by trimming the working set, restarting the application or marking all blocks expected.

`tests/native/MemoryProbe.dpr` is a pure RTL fixture without EurekaLog or a replacement MM:

| Mode | Actual check |
|---|---|
| `balanced` | A large allocation of at least 4 MiB is visible in counters and returns to baseline after `FreeMem`; exit 0. |
| `retained` | The same block remains allocated at the checkpoint; positive control, exit 23. Shutdown dialogs are disabled. |
| `double-free` | This installation's stock MM raises `EInvalidPointer` for the specific repeated free; controlled marker and exit 23. |
| `shutdown-report` | Interactive demonstration of the stock dialog; excluded from unattended acceptance and never run as an SCM service. |

`tests/test_native_memory.py` executes the first three modes on Win32/Win64. These checks do not establish detection of every leak/corruption. With a replacement MM, first identify its capabilities and use its statistics/diagnostics. Measure GDI/USER/handle leaks with appropriate Windows counters; these resources are not all represented in the Delphi heap.

## Corruption, invalid free and access violation

**Detection often happens after the erroneous write.** Preserve the first reproducible stack, exception type/address, thread, module and original build. Do not keep using a corrupted heap to obtain another successful request; reproduce in a fresh test copy.

- Temporarily enable range/overflow checks and assertions in suspect Debug modules. They help checked Delphi arrays/arithmetic but do not protect arbitrary `PByte`, `Move`, incorrect native API calls or DLL writes. Account for intentional modular arithmetic.
- Verify buffer sizes, byte counts versus character counts, `SizeOf`, alignment, Win32/Win64 pointer truncation, calling conventions, packed records and external DLL contracts. Never free an allocation through an incompatible MM.
- Check single ownership, callback/async-request lifetime, concurrent access, interface cycles and use after `Free`. `FreeAndNil` on one variable does not clear other references.
- Initialize RTL/multithreading correctly for raw Windows threads/callbacks. An SCM callback is not automatically a Delphi `TThread`.

### Catch the write with an IDE hardware watch

Stop **after allocation and before corruption**. Resolve the current field/guard address and size. In the selected IDE, choose **Run → Add Breakpoint → Data Breakpoint**, supply current Address/Length and optional thread/condition, then continue to the write and save the writer's stack. Distinguish pointer-slot storage from the pointee address. Resolve it again after restart/reallocation. Verify alignment/length for the target architecture; never apply an old report address to a new process. See [native breakpoint setup](https://docwiki.embarcadero.com/RADStudio/Athens/en/Setting_and_Modifying_Breakpoints) and [alignment](https://docwiki.embarcadero.com/RADStudio/Athens/en/Misaligned_Data_Breakpoint).

MCP exposes `debug_set_data_breakpoint(address, size, condition?)` and management of its owned watches. Supply an address from the stopped debuggee; ordinary `debug_set_breakpoint` still takes file/line. Hardware slots are limited, repeated-value writes also stop, and addresses expire with the process/allocation. Details and Win32/Win64 checks: [DATA_BREAKPOINTS_RU.md](DATA_BREAKPOINTS_RU.md).

The stock MM detects some invalid/double frees, but is not a universal guard allocator with a complete allocation/free history. If rare use-after-free/overrun remains unresolved, consider the following option.

## Optional advanced diagnostics: FastMM

Obtain [FastMM5](https://github.com/pleriche/FastMM5) or a project-appropriate [FastMM4](https://github.com/pleriche/FastMM4) from its official upstream. Check the selected Delphi/architecture and license. Record the existing MM and preserve a baseline first. Install one agreed manager in the correct `uses` order according to that **specific revision's** instructions. Do not globally replace `borlndmm.dll` or accidentally mix replacement managers.

In a test copy, enable documented debug mode and file reporting. Deploy a matching-bitness debug-support DLL if required. Verify a known retained allocation and guard corruption as positive controls. Preserve allocation/free/write stacks and the matching build. FastMM4 settings do not automatically apply to FastMM5; follow the upstream README/debug-mode example. Such runs are slower and are not the stock RTL mode. FastMM5 was not separately installed or its advanced diagnostics certified in this validation.

## Application-specific inputs

| Application | Additional inputs/checks |
|---|---|
| GUI | Autopilot actions and repetition count; capture counters after async/UI work completes. Resume a breakpoint-stopped target before GUI requests. |
| Console | Exact args/cwd, stdin/data, stdout/stderr and exit status; use counters/logging instead of shutdown dialogs for automation. |
| DLL | Exact host/PID, loaded DLL path, both architectures, loader lifetime, allocation/free ownership and MM owner. |
| Service | SCM name/account/PID/Session 0, writable log directory and permitted attach/stop actions. Log worker checkpoints without shutdown dialogs. Access to another service identity may require an elevated IDE/diagnostic process. |

Report the exact build/inputs, expected and observed values, the first localized bad write or specific retained lifetime, artifact links and a repeat run after fixing the issue. Identify untested paths separately. No report, or one successful shutdown, does not establish absence of memory defects.
