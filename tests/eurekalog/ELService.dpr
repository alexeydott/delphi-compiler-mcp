program ELService;
{$APPTYPE CONSOLE}
uses System.SysUtils, System.IOUtils, System.JSON, Winapi.Windows, Winapi.WinSvc, EBase;
var ServiceStatus: TServiceStatus; StatusHandle: SERVICE_STATUS_HANDLE;
  StopEvent: THandle; ServiceName, Mode: string;

function Option(const Name, Default: string): string;
var I: Integer;
begin
  Result := Default;
  for I := 1 to ParamCount - 1 do
    if ParamStr(I) = Name then Exit(ParamStr(I + 1));
end;

procedure Evidence(const Phase: string);
var SessionId, Size: DWORD; User: array[0..255] of Char; J: TJSONObject;
begin
  if not ProcessIdToSessionId(GetCurrentProcessId, SessionId) then RaiseLastOSError;
  Size := Length(User);
  if not GetUserName(User, Size) then RaiseLastOSError;
  J := TJSONObject.Create.AddPair('pid', TJSONNumber.Create(GetCurrentProcessId))
    .AddPair('session_id', TJSONNumber.Create(SessionId)).AddPair('user', string(User))
    .AddPair('mode', Mode).AddPair('phase', Phase).AddPair('service_name', ServiceName)
    .AddPair('eurekalog_thread_active', TJSONBool.Create(EBase.IsEurekaLogActiveInThread));
  try
    TFile.WriteAllText(Option('--evidence', TPath.Combine(ExtractFilePath(ParamStr(0)), 'runtime.json')), J.ToJSON, TEncoding.UTF8);
  finally J.Free; end;
end;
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
    SetEvent(StopEvent);
end;
procedure ServiceMain(Count: DWORD; Args: PPChar); stdcall;
var WasActive: Boolean;
begin
  StatusHandle := RegisterServiceCtrlHandler(PChar(ServiceName), @Control);
  if StatusHandle = 0 then Exit;
  FillChar(ServiceStatus, SizeOf(ServiceStatus), 0);
  ServiceStatus.dwServiceType := SERVICE_WIN32_OWN_PROCESS;
  ServiceStatus.dwCurrentState := SERVICE_START_PENDING;
  ServiceStatus.dwWaitHint := 5000;
  ServiceStatus.dwCheckPoint := 1;
  if not SetServiceStatus(StatusHandle, ServiceStatus) then Exit;
  StopEvent := CreateEvent(nil, True, False, nil);
  if StopEvent = 0 then Exit;
  WasActive := EBase.IsEurekaLogActiveInThread;
  EBase.SetEurekaLogStateInThread(0, True);
  try
  EBase.NameThread('SCM worker');
  ServiceStatus.dwCurrentState := SERVICE_RUNNING;
  ServiceStatus.dwWaitHint := 0;
  ServiceStatus.dwCheckPoint := 0;
  ServiceStatus.dwControlsAccepted := SERVICE_ACCEPT_STOP;
  if not SetServiceStatus(StatusHandle, ServiceStatus) then Exit;
  Evidence('running');
  if Mode = 'fault' then
  begin
    RunWorker;
    Evidence('fault_reported');
    ServiceStatus.dwWin32ExitCode := ERROR_SERVICE_SPECIFIC_ERROR;
    ServiceStatus.dwServiceSpecificExitCode := 23;
  end
  else
  begin
    if WaitForSingleObject(StopEvent, 90000) <> WAIT_OBJECT_0 then
    begin
      ServiceStatus.dwWin32ExitCode := ERROR_SERVICE_SPECIFIC_ERROR;
      ServiceStatus.dwServiceSpecificExitCode := 24;
    end;
    Evidence('stopped');
  end;
  ServiceStatus.dwCurrentState := SERVICE_STOPPED;
  ServiceStatus.dwControlsAccepted := 0;
  SetServiceStatus(StatusHandle, ServiceStatus);
  finally
    EBase.SetEurekaLogStateInThread(0, WasActive);
    CloseHandle(StopEvent); StopEvent := 0;
  end;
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
    // SCM creates this callback thread outside the Delphi RTL.
    IsMultiThread := True;
    ServiceName := Option('--service-name', 'DelphiMcpEurekaTest');
    Mode := Option('--mode', 'fault');
    FillChar(Table, SizeOf(Table), 0);
    Table[0].lpServiceName := PChar(ServiceName);
    Table[0].lpServiceProc := @ServiceMain;
    if not StartServiceCtrlDispatcher(Table[0]) then ExitCode := GetLastError;
  end;
end.
