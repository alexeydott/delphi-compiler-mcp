program DllHost;
{$APPTYPE CONSOLE}
uses System.SysUtils, Winapi.Windows;
type TProbeFailure = function: Integer; stdcall;
var Module: HMODULE; Probe: TProbeFailure;
begin
  ExitCode := 2;
  Module := LoadLibrary(PChar(ParamStr(1)));
  if Module = 0 then RaiseLastOSError;
  try
    @Probe := GetProcAddress(Module, 'ProbeFailure');
    if not Assigned(Probe) then RaiseLastOSError;
    if Probe() = -7 then ExitCode := 0;
  finally FreeLibrary(Module); end;
end.
