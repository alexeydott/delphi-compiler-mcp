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
begin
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
