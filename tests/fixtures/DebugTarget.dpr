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

var Value, WaitStep: Integer;
begin
  Value := 40;
  Value := AddValues(Value, 2); // BREAK_CALL
  Writeln('Value=', Value); // BREAK_AFTER
  if ParamStr(1) = '--exception' then
    raise Exception.Create('MCP debugger test exception');
  if ParamStr(1) = '--wait' then
    for WaitStep := 1 to 300 do
      Sleep(100);
end.
