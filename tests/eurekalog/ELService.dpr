program ELService;
{$APPTYPE CONSOLE}
uses System.SysUtils, Winapi.Windows, Winapi.WinSvc, EBase;
var ServiceStatus: TServiceStatus; StatusHandle: SERVICE_STATUS_HANDLE;
procedure FailWorker;
begin
  raise Exception.Create('MCP EUREKA SERVICE SENTINEL');
end;
procedure RunWorker;
begin
  try FailWorker;
  except EBase.HandleException; end;
end;
procedure Control(Code: DWORD); stdcall;
begin
  if Code = SERVICE_CONTROL_STOP then
  begin
    ServiceStatus.dwCurrentState := SERVICE_STOPPED;
    SetServiceStatus(StatusHandle, ServiceStatus);
  end;
end;
procedure ServiceMain(Count: DWORD; Args: PPChar); stdcall;
begin
  StatusHandle := RegisterServiceCtrlHandler('DelphiMcpEurekaTest', @Control);
  if StatusHandle = 0 then Exit;
  FillChar(ServiceStatus, SizeOf(ServiceStatus), 0);
  ServiceStatus.dwServiceType := SERVICE_WIN32_OWN_PROCESS;
  ServiceStatus.dwCurrentState := SERVICE_RUNNING;
  ServiceStatus.dwControlsAccepted := SERVICE_ACCEPT_STOP;
  SetServiceStatus(StatusHandle, ServiceStatus);
  RunWorker;
  ServiceStatus.dwCurrentState := SERVICE_STOPPED;
  ServiceStatus.dwWin32ExitCode := ERROR_SERVICE_SPECIFIC_ERROR;
  ServiceStatus.dwServiceSpecificExitCode := 23;
  SetServiceStatus(StatusHandle, ServiceStatus);
end;
var Table: array[0..1] of TServiceTableEntry;
begin
  if ParamStr(1) = '--console-test' then
  begin
    RunWorker;
    ExitCode := 23;
  end
  else
  begin
    FillChar(Table, SizeOf(Table), 0);
    Table[0].lpServiceName := 'DelphiMcpEurekaTest';
    Table[0].lpServiceProc := @ServiceMain;
    if not StartServiceCtrlDispatcher(Table[0]) then ExitCode := GetLastError;
  end;
end.
