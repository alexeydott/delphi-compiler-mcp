# First-connection UTF-8 failure

On the selected BDS 23.0 installation, fresh native test processes intermittently reported socket error 10053. Logging `TIdTCPServer.OnException` in a diagnostic copy identified an earlier `EIdException: Invalid codepage (65001)`; in other runs the client raised the encoding error. The client cleanup could replace it with a disconnect error. Authentication and the request handler had not executed.

The installed `source/Indy10/System/IdGlobal.pas` calls `TIdUTF8Encoding.Create` from lazy `IndyTextEncoding_UTF8`; `TIdMBCSEncoding.Create` calls `GetCPInfoEx(CP_UTF8)` and raises on a false result. An independent concurrent API probe observed that false return once, with last-error zero. The evidence locates the failing path; it does not establish why Windows returned false, a general Indy singleton race, or firewall/antivirus involvement.

`TJsonRpcServer` now constructs `IndyTextEncoding(TEncoding.UTF8)` before activating the listener and retains the interface until after its socket threads have stopped. This is Indy's supported RTL adapter (`TIdVCLEncoding`, non-owning for the RTL standard encoding). On this RTL, `TEncoding.UTF8` uses `GetCPInfo`, avoiding the observed `GetCPInfoEx` factory. All connections share immutable encoding configuration. The test client also uses the adapter, and its cleanup preserves the original phase/class/message instead of hiding it. Socket deadlines, authentication and mutation replay behavior remain unchanged.

Instrumented baseline: 3 failures in 300 Win32 cold processes and 4 in 300 Win64. Identical post-fix experiment: zero failures in 300 per architecture (`tests/artifacts/10053-probe.txt`, `10053-probe-green.txt`). These are local diagnostic artifacts, not a statistical guarantee against every network error.

The committed reproduction path runs actual production transport and the DUnitX fixture, without copied/patched source:

```powershell
.\.venv\Scripts\python.exe scripts\test_native_stability.py --runs 100 --cold-start
.\.venv\Scripts\python.exe scripts\test_native_stability.py --runs 20 --rebuild-each
```

Cold mode selects only `Authentication_RequiredBeforeAnyHandler` in each fresh EXE, checks exactly one discovered/passed test and no ignored/skipped failures. Full mode requires all 17. Every result/log/XML remains under a unique ignored `tests/artifacts/native-stability/<run>/`; any failing process makes the matrix fail, even if later processes pass. The default runner still requires all 17 tests per architecture; an empty filtered run cannot pass.
