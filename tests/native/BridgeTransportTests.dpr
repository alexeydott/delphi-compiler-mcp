program BridgeTransportTests;
{$APPTYPE CONSOLE}
{$STRONGLINKTYPES ON}
uses
  System.SysUtils, Vcl.Forms,
  DUnitX.TestFramework, DUnitX.Loggers.Console, DUnitX.Loggers.XML.NUnit,
  DUnitX.Filters, DUnitX.Extensibility,
  Mcp.JsonRpc in '..\..\rad_plugin\Mcp.JsonRpc.pas',
  Tests.BridgeTransport in 'Tests.BridgeTransport.pas';
type
  TColdStartFilter = class(TTestFilter)
  protected
    function Match(const Test: ITest): Boolean; override;
  end;

function TColdStartFilter.Match(const Test: ITest): Boolean;
begin
  Result := Test.MethodName = 'Authentication_RequiredBeforeAnyHandler';
end;

var Runner: ITestRunner; Results: IRunResults; Expected: Integer;
begin
  ExitCode := 2;
  try
    Application.Initialize;
    Expected := 17;
    if ParamStr(1) = '--cold-start' then
    begin
      Expected := 1;
      TDUnitX.Filter := TColdStartFilter.Create;
    end
    else if ParamCount <> 0 then
      raise EArgumentException.Create('Only --cold-start is supported');
    Runner := TDUnitX.CreateRunner;
    Runner.UseRTTI := True;
    Runner.FailsOnNoAsserts := True;
    Runner.AddLogger(TDUnitXConsoleLogger.Create);
    Runner.AddLogger(TDUnitXXMLNUnitFileLogger.Create(ExtractFilePath(ParamStr(0)) + 'native-results.xml'));
    Results := Runner.Execute;
    if Results.AllPassed and (Results.PassCount = Expected) and (Results.TestCount = Expected) then ExitCode := 0
    else ExitCode := 1;
  except
    on E: Exception do Writeln(E.ClassName, ': ', E.Message);
  end;
end.
