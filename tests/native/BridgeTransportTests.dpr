program BridgeTransportTests;
{$APPTYPE CONSOLE}
{$STRONGLINKTYPES ON}
uses
  System.SysUtils, Vcl.Forms,
  DUnitX.TestFramework, DUnitX.Loggers.Console, DUnitX.Loggers.XML.NUnit,
  Mcp.JsonRpc in '..\..\rad_plugin\Mcp.JsonRpc.pas',
  Tests.BridgeTransport in 'Tests.BridgeTransport.pas';
var Runner: ITestRunner; Results: IRunResults;
begin
  ExitCode := 2;
  try
    Application.Initialize;
    Runner := TDUnitX.CreateRunner;
    Runner.UseRTTI := True;
    Runner.FailsOnNoAsserts := True;
    Runner.AddLogger(TDUnitXConsoleLogger.Create);
    Runner.AddLogger(TDUnitXXMLNUnitFileLogger.Create(ExtractFilePath(ParamStr(0)) + 'native-results.xml'));
    Results := Runner.Execute;
    if Results.AllPassed and (Results.PassCount = 17) and (Results.TestCount = 17) then ExitCode := 0
    else ExitCode := 1;
  except
    on E: Exception do Writeln(E.ClassName, ': ', E.Message);
  end;
end.
