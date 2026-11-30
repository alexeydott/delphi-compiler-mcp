# Break on writes to memory

Support is verified in BDS 23.0 for Win32 and Win64 through `IOTADebuggerServices.NewAddressBreakpoint(TOTAAddress, Length, atWrite, Process)` and `IOTABreakpoint.Expression`. The bridge uses the 64-bit ToolsAPI overload; the live Win64 test watches address **`0x0000000200000000`**. Signatures were checked against the selected installation's `source/ToolsAPI/ToolsAPI.pas`, and behavior against the running IDE.

1. Build Debug, prepare the project, set a source breakpoint before the relevant write and launch. Wait for an observed `stopped` state.
2. Call `debug_evaluate(expression="Count")`. Check `success`, take `address` and prefix it with `0x`. Use the returned `size` only for a suitable fixed-size type.
3. Call `debug_set_data_breakpoint(address="0x...", size=4, condition="Count=42")`. Check `valid`, `enabled` and `process_id`; retain the returned `id`.
4. Call `debug_continue`, then `debug_wait_for_stop`, and inspect the stack/value. The write has already occurred; the source position may identify the next instruction or line.
5. Remove your watch with `debug_remove_data_breakpoint(id)`. Resolve the address again after a new process or object relocation.

An empty condition traps **writes**, including writes of the previous value. To detect a change from 123, use `Count <> 123`; after stopping, replace the watch with an updated baseline if needed. For a raw buffer, compare known typed contents, for example `PCardinal($... )^ <> 123`. Use expressions without side effects and names available at the write site.

Distinguish a pointer variable from its pointee: `evaluate("Ptr").address` is the pointer slot; its evaluated value is the object/buffer address. The first watch detects pointer replacement, the second writes into the object. The result address of `@Ptr` may refer to temporary expression storage: verify the numeric value and the expression's meaning. Watching a UnicodeString variable usually observes reference replacement, rather than every text mutation. A stack variable or freed object no longer gives its old address the same meaning.

Supported lengths are 1/2/4 bytes on Win32 and 1/2/4/8 on Win64. Natural alignment is required; ranges are not rounded. Four hardware slots are shared with IDE/user watches. The MCP list contains only bridge-owned watches; other watches are not removed by index or address. A disabled watch may have `valid=false`, which does not confirm active monitoring. Read-only watchpoints and programmatic register/memory modification are not implemented.

`scripts/test_data_breakpoints.py --ide-pid <owned-PID> --bridge-dir <absolute-dir>` checks both architectures: ordinary/conditional writes, repeated-value writes, pointer slots, an 8-byte value, an address above 4 GiB, slot limits, alignment/range/access/state/ID refusals, and cleanup after reset and natural exit. It uses only its own fixture and writes `tests/artifacts/data-breakpoints.json`.

References: [Add Address/Data Breakpoint](https://docwiki.embarcadero.com/RADStudio/Sydney/en/Add_Address_Breakpoint_or_Add_Data_Breakpoint), [alignment](https://docwiki.embarcadero.com/RADStudio/Athens/en/Misaligned_Data_Breakpoint), [ToolsAPI](https://github.com/Embarcadero/OTAPI-Docs). Other Delphi releases require separate validation.
