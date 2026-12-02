# Coverage and failure contracts

Linux64: `tests/test_linux_debug.py` covers explicit platform inventory, IDE
selection, remote-option refusals, argument serialization, SDK-bound MSBuild,
bare-source refusal, remote/local PID separation and private test-profile file
copies. `scripts/test_linux_debug.py` exercises the actual installed bridge and
PAServer: prepare/build/deploy, source positions/values, conditional breakpoint,
steps, remote pause/stop, invalid ELF/profile/SDK/configuration and attach refusal.
See [LINUX_DEBUG.md](LINUX_DEBUG.md). Windows native/GUI/F9 suites remain separate
regressions; Linux execution does not establish support for every distribution.

`tests/test_lookup_skill.py` checks the dedicated lookup skill and read-only path
helper with redirected `LOCALAPPDATA`, a separate library DB, a missing project
DB, missing executables/profile and relative-path refusal. Deployment checks
validate adjacent profile use, all links, no shipped bytecode, scoped global
AGENTS replacement, backup/idempotence and ambiguous-section refusal. Together
with the existing installer regressions, 17 focused cases pass. A fresh actual
stdio session additionally verified all 74 tools and the recovery sequence:
missing project DB, explicit isolated indexing, indexed symbol search, then
project/library CLI searches under a redirected shell environment. Local report:
`tests/artifacts/lookup-recovery-results.json`. No shared index refresh or user
project changes are needed for this check.

The installed skill is also checked through the host's `skills/list` request:
one enabled `delphi-lookup` entry in user scope, no load errors. Private evidence:
`tests/artifacts/lookup-skill-discovery.json`.

`scripts/test_installed_session.py` is the fresh-client acceptance route. It reads both generated/installed-skill configurations without reconstructing or overriding process arguments, verifies 75 schemas and actual loaded package paths in an owned IDE, then checks Win32/Win64 builds, RSM, Pascal stop positions, global 40 -> 42 and local 42, all step modes, runtime output and 24 pause/resume cycles across sleep/busy/kernel waits. The architecture order repeats across a second MCP process so Win32-after-Win64 regressions are observable. It caught a native Win32 `IOTAProcess.Pause` request that was accepted but never stopped a running process; the bridge now uses a verified x86 Windows break-in and removes its temporary address breakpoint back to the baseline count. Fixtures/reports remain ignored.

`tests/test_skill_installation.py` deploys the actual skill into a fresh directory and simulates an upgrade with all six retired `_RU` guides. It checks cleanup/idempotence, retained local originals and custom notes, the installed LICENSE/profile/client configuration, explicit path adaptation and local links/anchors. Missing files, stale names, invalid anchors and links outside the package must fail before existing instructions are changed. An actual junction tests refusal to write/delete outside the selected skill directory. The CLI's install and read-only verification modes are exercised separately; no IDE build is required for this test.

`tests/test_lookup_refresh.py` checks the installed pinned payload hashes, real context export/mixed Pascal indexing/stale includes, scope metadata and configuration invalidation through MCP. `tests/test_lookup_library_update.py` migrates a synthetic format-13 DB on a working copy, verifies current format/FTS and the retained original snapshot, and proves a failed index does not replace the live DB. Updated vendor EXEs also run `Tests/test-tools-smoke.py --bin-dir <managed-home>` before activation. Actual shared-library maintenance reports remain private.

`tests/test_agent_preparation.py` compiles the prepared project without external feature switches on Win32/Win64, checks Debug versus Release runtime output, inherited defines, UTF-8 BOM, exact backups/idempotence and configuration refusals. `tests/test_agent_indexing.py` builds and refreshes an isolated CLI database, searches an actual declaration and checks SQLite integrity without embedding services.

`scripts/test_agent_f9.py` loads the actual installed debugger and Autopilot BPLs in an owned copied IDE profile and checks their loaded paths. Ordinary F9 alone builds/launches a generic prepared application on Win32/Win64. The agent dismisses a startup dialog before main-form creation, clicks a button, reads field 41, steps to 42, resumes, verifies GUI 42 and closes the application. No manual startup, external compile or debug_launch is used. Evidence is `tests/artifacts/agent-f9-results.json`; generated project data stays ignored. Run it after installation, separately from scripts that rebuild shared helper outputs.

The default runner starts with `coverage erase`, runs pytest under branch coverage, builds/runs the native Win32/Win64 suite, combines subprocess coverage and enforces `coverage report --fail-under=100`. Old coverage data cannot turn a partial run into a pass. No production module is omitted and no uncovered branch is marked `no cover` to satisfy the gate.

The percentage measures **Python statements and branches in every module under `src/delphi_mcp_server`**. It does not measure Pascal line coverage or certify all external Windows/Delphi/vendor implementations. Native plugin behavior is checked separately against compiled binaries and the live selected IDE. Do not describe the Python percentage as 100% Pascal coverage.

## Test design

| Boundary / prepared state | Action | Independent expected result / postconditions |
|---|---|---|
| Selected real compiler; bare source, project, package and group project | Compile/build with explicit configuration, search paths, define and detailed MAP | Matching output/module, known runtime value, compiler diagnostics and full log; no fallback to a neighbouring source/toolchain. |
| Invalid project/configuration, rsvars failure or foreign BDS result | Submit build | Refusal/error before running another installation. Child environment isolation, parent environment unchanged. |
| Owned running compiler/child, cancelled wait or expired deadline | Cancel/timeout | Owned process tree reaped; failure/timeout log retained; no replay. Already exited child is not killed again. |
| Authenticated loopback peer; malformed or out-of-sequence response | One RPC mutation | Connection invalidated and one send only; explicit unknown outcome. Reconnect is a caller decision. |
| Corrupt/stale discovery, wrong installation or wrong reported PID | Connect | No selected session; tokens omitted from public discovery output. |
| Native bridge request queued while main thread is not pumped | Deadline expires | `-32002`, cancelled before execution, handler count stays zero even after pumping. |
| Native handler starts and takes longer than request deadline | Read response, then submit a normal request | `-32001`, outcome unknown, no replay; handler executes once and connection recovers. |
| New connection, wrong token or rejected re-authentication | Request mutation | `401`, no handler call; successful authentication on another connection does not carry over. |
| Native malformed envelope, JSON, absent params and empty input | Send valid request afterwards | Defined refusal/default-object/ignore behavior, correct ID/Unicode and exact handler count. |
| No IDE debuggee, or a stopped target with invalid operation/thread/frame count/evaluation ID | Invoke native RPC guard | Explicit error, process state and existing breakpoints preserved, next valid stack/evaluation works. |
| Windows API fails after partial handle acquisition | Query service/process evidence | Original Windows error; close exactly the acquired handles in reverse order. No SCM changes. |
| Vendor preparation/postprocess fails | Prepare project / alter copied module | Exact backup retained; unchanged source/binary and nonzero failure status reported. |
| Invalid/packed/oversized reports and incompatible PE/DbgHelp | Read/select/analyze | Refusal; existing artifacts preserved and no system DLL/PATH changes. |
| Autopilot initialization/request/shutdown fails, or a queued result is cancelled | Run worker/scenario | Pending actions receive errors without replay; completed/cancelled futures are not overwritten. Stop dependent GUI steps and retain partial assertions/evidence. |
| Framed LSP peer sends late/cancelled responses, errors, server requests, notifications, EOF or oversized frame | Concurrent requests / close | Correct UTF-8 byte framing, pending requests completed or failed, next request recovers where permitted, stubborn owned process reaped. A valid applyEdit is rejected without disk writes. |
| Updated lookup peer advertises text synchronization | Open unsaved source | Synchronize a versioned buffer without disk writes; persisted index declarations remain approximate. Legacy no-sync peers refuse unsaved buffers. |
| Hybrid native model available/unavailable | Search, navigate, inspect status and force reindex | Preserve the original use-site/UTF-16 position, native/index provenance and approximation; show unavailable-native reason; refresh only external project indexes, preserving the shared DB. |

The tests inject failures only at dependency boundaries (WinAPI, process launch, MCP client or transport peer). They do not replace the compiler dispatch/serialization/cleanup algorithms being tested. Existing real compiler, native LSP/lookup and Autopilot integrations complement these controlled failures. Test output and discovered XML counts are checked, not just runner exit status.

The full default suite is validated on the selected licensed Windows Delphi installation with the installed lookup, Autopilot and EurekaLog utilities. Missing companion integrations are not silently skipped to obtain 100%; install the documented prerequisites or report a limited run explicitly.

## Changes exercised by the clean run

The updated lookup fork now advertises and implements `textDocumentSync`, so the old unconditional no-unsaved-buffer test failed. After inspecting the current local README and source, the tests/docs were updated to the new contract rather than suppressing that capability. Both versioned standalone synchronization and real hybrid native navigation of an unsaved declaration are checked; source files and the shared DB remain unchanged. Fakes speak the current `delphi/navigation` provenance protocol. Legacy no-sync rejection is covered separately.

The first native timeout-after-start test submitted its recovery request while the previous timed-out handler was still running. Its second request correctly timed out before dispatch too. The test now checks the unknown-outcome response and exact one handler call, waits for the completed dispatch, then checks a new authenticated connection. This changes the test preparation, not the transport's timeout contract.

The first-connection 10053 was traced to an earlier `EIdException: Invalid codepage (65001)` while the installed Indy lazily created its UTF-8 codec. Client cleanup could obscure the primary exception with a socket abort. Baseline instrumentation reproduced 3/300 Win32 and 4/300 Win64 failures. A separate concurrent `GetCPInfoEx(65001)` probe also observed a false return with last-error zero; this does not establish a Windows or antivirus root cause. The bridge now prepares one RTL-backed immutable Indy adapter before listening, avoiding that lazy codec factory in accepting threads; the native client uses the same supported adapter and preserves primary failures during cleanup. No vendor source, socket timeout or automatic retry was changed. The identical instrumented cold-start experiment then passed 300/300 per architecture. See [NATIVE_TRANSPORT.md](NATIVE_TRANSPORT.md) for the source path and reproducible committed runner.

The CLI also had an unreachable third transport path after argparse had restricted the input to exactly `stdio` or `http`. Replacing the redundant `elif` with `else` preserves both valid behaviors; tests check each transport and startup exit status. No test invents an invalid argparse result solely to visit that dead path.

## Running

```powershell
.\.venv\Scripts\python.exe scripts\run_tests.py
# Fresh-process stability, no in-place retry (a failure stays a failure):
.\.venv\Scripts\python.exe scripts\test_native_stability.py --runs 100 --cold-start
.\.venv\Scripts\python.exe scripts\test_native_stability.py --runs 20 --rebuild-each
# For actual IDE and vendor GUI acceptance, first launch the disposable IDE:
.\.venv\Scripts\python.exe scripts\start_test_ide.py
# Use its actual PID/discovery path:
.\.venv\Scripts\python.exe scripts\run_tests.py --ide-pid <PID> --bridge-dir '<path>' --eurekalog --gui
```

SCM acceptance is separate and elevated: prepare/run `scripts/test_scm.py` as described in [INSTALL.md](INSTALL.md). `--scm-results <file>` validates a previously completed report; it does **not** rerun SCM or claim fresh elevation. Keep its provenance/date distinct from the current Python/native/IDE run.

Reports are in ignored `tests/artifacts`: `pytest.xml`, `native-Win32.xml`, `native-Win64.xml`, `coverage.json`, `live-debug.json`, `gui-debug-results.json`, `eurekalog-results.json`, `test-run.json`, and full logs. See [VALIDATION.md](VALIDATION.md) for the measured acceptance result and remaining external/platform limits.

Workspace-symbol responses must carry provider/candidate provenance even when hybrid native navigation is available. The regression reproduced missing `provenance` for all three backend labels before the fix; tests independently check result truncation and `approximate`, including an advertised native workspace-symbol provider. Fresh stdio clients and the installed MCP registration are checked separately from in-process unit calls. Private application configurations, names and acceptance reports remain outside tracked files.


## DPT, RsmDesk and data-breakpoint acceptance

`test_dpt.py` compiles actual DCUs/PE fixtures, runs vendor queries and positive/negative Lint assertions, checks empty/error results and verifies source preservation. `test_dpt_ci.py` builds/runs Win32/Win64 targets with independently checked Windows argv, working directory and exit code 7; detached PID identity and cooperative shutdown are verified. A compiler error must not launch a stale EXE. Controlled registry/export failures retain incomplete payloads and reject missing artifacts; the separate real export report records the source installation and required files, without importing it.

`test_rsm.py` compiles Win32/Win64 fixtures, reads their real sidecars through RsmDesk's reader, checks known local/member names, all public collections and nested paging. Boundary cases cover missing/malformed symbols, backend failure, invalid/unexpected JSON, timeout and mid-read module changes. This is native inspector functional acceptance, not vendor GUI acceptance or Pascal line coverage.

`test_protocol.py` exercises URL escaping, file/member ambiguity, profile selection, startup discovery, authentication failures and timeouts. Actual Windows shell activation was separately checked against the owned IDE. `test_codex_config.py` verifies atomic TOML changes and preservation of unrelated entries/comments/larger timeouts.

`scripts/test_data_breakpoints.py` uses the actual IDE in both target architectures: conditions, repeated-value writes, pointer slots, four hardware slots, disabled/pass-count configuration, native guards, UInt64 addresses above 4 GiB and cleanup on stop/natural exit. `debug_open_unit` verifies the actual editor file/line. The combined IDE runner executes this script after live_debug; a handshake alone cannot satisfy it.

`scripts/test_source_paths.py` uses fresh stdio MCP sessions for both Win32/Win64, verifies the prepared source directories and real object-field/local values, and checks output 83. Run launch and `--attach` modes in separate owned IDEs. The fixture disables project RemoteDebug so an external Debug rebuild must supply a fresh RSM. `test_project_properties.py` compiles project switches with literal semicolons/percent signs, verifies runtime output and RSM sidecars, and rejects reserved properties without editing the project. Build scripts sharing output directories must run sequentially.

`test_installer.py` invokes the real PowerShell entry point with a missing lookup directory containing spaces. It requires the explicit dependency-validation error, rather than argparse rejecting a concatenated option/path; failure happens before package/profile installation. A full offline installer run with the selected installed companions separately verifies successful argument forwarding and deployment.
