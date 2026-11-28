program ELConsole;
{$APPTYPE CONSOLE}
uses System.SysUtils, EBase;
procedure FailConsole;
begin
  raise Exception.Create('MCP EUREKA CONSOLE SENTINEL');
end;
begin
  try
    FailConsole;
  except
    EBase.HandleException;
    ExitCode := 23;
  end;
end.
