program SourcePathTarget;
{$APPTYPE CONSOLE}
uses Winapi.Windows, ObjectProbe in 'objects\ObjectProbe.pas';
var Probe: TProbe;
begin
  if ParamStr(1) = '--wait' then Sleep(5000);
  Probe := TProbe.Create;
  try Writeln(Probe.Run);
  finally Probe.Free; end;
end.
