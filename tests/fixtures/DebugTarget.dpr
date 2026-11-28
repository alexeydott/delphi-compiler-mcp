program DebugTarget;
{$APPTYPE CONSOLE}
{$O-}
{$INLINE OFF}
uses System.SysUtils, Winapi.Windows;

function AddValues(A, B: Integer): Integer;
var LocalValue: Integer;
begin
  LocalValue := A + B;
  Result := LocalValue; // BREAK_INSIDE
end;

var Value, WaitStep: Integer; Deadline: UInt64; WaitEvent: THandle;
  WatchValue: LongWord; WatchPointer, WatchHeap: PLongWord; WatchWide: UInt64;
begin
  if ParamStr(1) = '--watch' then
  begin
    {$IFDEF WIN64}
    WatchHeap := VirtualAlloc(Pointer(NativeUInt($200000000)), 4096, MEM_COMMIT or MEM_RESERVE, PAGE_READWRITE);
    {$ELSE}
    WatchHeap := VirtualAlloc(nil, 4096, MEM_COMMIT or MEM_RESERVE, PAGE_READWRITE);
    {$ENDIF}
    if WatchHeap = nil then RaiseLastOSError;
    WatchHeap^ := 0;
    WatchPointer := @WatchValue;
    WatchValue := 10; // WATCH_INITIAL
    WatchValue := 11; // WATCH_WRITE
    WatchValue := 11; // WATCH_SAME
    WatchValue := 12; // WATCH_CONDITIONAL
    WatchPointer := nil; // WATCH_POINTER
    WatchWide := $1122334455667788; // WATCH_WIDE
    WatchHeap^ := 77; // WATCH_HEAP
    Writeln('Watch=', WatchValue); // WATCH_DONE
    VirtualFree(WatchHeap, 0, MEM_RELEASE);
    Exit;
  end;
  Value := 40;
  Value := AddValues(Value, 2); // BREAK_CALL
  Writeln('Value=', Value); // BREAK_AFTER
  if ParamStr(1) = '--exception' then
    raise Exception.Create('MCP debugger test exception');
  if ParamStr(1) = '--wait' then
    for WaitStep := 1 to 300 do
      Sleep(100);
  if ParamStr(1) = '--busy' then
  begin
    Deadline := GetTickCount64 + 30000;
    while GetTickCount64 < Deadline do Value := Value xor 1;
  end;
  if ParamStr(1) = '--hang' then
  begin
    WaitEvent := CreateEvent(nil, True, False, nil);
    if WaitEvent = 0 then RaiseLastOSError;
    try WaitForSingleObject(WaitEvent, 30000);
    finally CloseHandle(WaitEvent); end;
  end;
end.
