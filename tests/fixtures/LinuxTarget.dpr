program LinuxTarget;

{$APPTYPE CONSOLE}
{$O-}
{$INLINE OFF}

uses System.SysUtils, System.Classes;

function AddValues(A, B: Integer): Integer;
var LocalValue: Integer;
begin
  LocalValue := A + B;
  Result := LocalValue; // LINUX_INSIDE
end;

var Value, FirstLength, SecondLength: Integer; FirstArg, SecondArg: string;
begin
  FirstArg := ParamStr(1);
  SecondArg := ParamStr(2);
  FirstLength := Length(FirstArg);
  SecondLength := Length(SecondArg);
  Value := 40;
  Value := AddValues(Value, 2); // LINUX_CALL
  Writeln('Value=', Value); // LINUX_AFTER
  if FirstArg = '--wait' then TThread.Sleep(30000);
  if FirstArg = '--exception' then raise Exception.Create('Linux MCP fixture exception');
end.
