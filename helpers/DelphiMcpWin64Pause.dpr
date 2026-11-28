program DelphiMcpWin64Pause;
{$APPTYPE CONSOLE}
{$IFNDEF WIN64}
  {$MESSAGE FATAL 'The break-in helper must be built for Win64'}
{$ENDIF}

uses Winapi.Windows, Winapi.TlHelp32, System.SysUtils, System.JSON, System.IOUtils;

function CreationKey(H: THandle): string;
var Created, Exited, Kernel, User: TFileTime;
begin
  if not GetProcessTimes(H, Created, Exited, Kernel, User) then RaiseLastOSError;
  Result := IntToHex((UInt64(Created.dwHighDateTime) shl 32) or Created.dwLowDateTime, 16);
end;

function OpenDebuggee(Pid: DWORD; ForBreak: Boolean): THandle;
var Access, Code: DWORD; Debugged, Wow64: BOOL;
begin
  Access := PROCESS_QUERY_INFORMATION or PROCESS_VM_READ;
  if ForBreak then Access := Access or PROCESS_CREATE_THREAD or PROCESS_VM_OPERATION or PROCESS_VM_WRITE;
  Result := OpenProcess(Access, False, Pid);
  if Result = 0 then RaiseLastOSError;
  try
    if not GetExitCodeProcess(Result, Code) then RaiseLastOSError;
    if Code <> STILL_ACTIVE then raise Exception.Create('Debuggee already exited');
    if not IsWow64Process(Result, Wow64) then RaiseLastOSError;
    if Wow64 then raise Exception.Create('Win64 helper requires a native Win64 target');
    if not CheckRemoteDebuggerPresent(Result, Debugged) then RaiseLastOSError;
    if not Debugged then raise Exception.Create('Refusing break-in: process is not debugged');
  except
    CloseHandle(Result);
    raise;
  end;
end;

function Inspect(Pid: DWORD): TJSONObject;
var H, Snapshot: THandle; Entry: TModuleEntry32; Local: HMODULE;
  LocalPath: array[0..32767] of Char; RVA, Base: NativeUInt; Found: Boolean;
begin
  H := OpenDebuggee(Pid, False);
  try
    Local := GetModuleHandle('ntdll.dll');
    RVA := NativeUInt(GetProcAddress(Local, 'DbgUiRemoteBreakin'));
    if (Local = 0) or (RVA = 0) then raise Exception.Create('Windows break-in export unavailable');
    RVA := RVA - NativeUInt(Local);
    if GetModuleFileName(Local, LocalPath, Length(LocalPath)) = 0 then RaiseLastOSError;
    Snapshot := CreateToolhelp32Snapshot(TH32CS_SNAPMODULE, Pid);
    if Snapshot = INVALID_HANDLE_VALUE then RaiseLastOSError;
    try
      FillChar(Entry, SizeOf(Entry), 0);
      Entry.dwSize := SizeOf(Entry);
      Found := Module32First(Snapshot, Entry);
      Base := 0;
      while Found do
      begin
        if SameText(Entry.szModule, 'ntdll.dll') then
        begin
          if not SameFileName(Entry.szExePath, LocalPath) then
            raise Exception.Create('Target Windows module does not match the helper');
          if RVA >= Entry.modBaseSize then raise Exception.Create('Break-in RVA outside module');
          Base := NativeUInt(Entry.modBaseAddr);
          Break;
        end;
        Found := Module32Next(Snapshot, Entry);
      end;
      if Base = 0 then raise Exception.Create('Target native Windows module not found');
      Result := TJSONObject.Create.AddPair('pid', TJSONNumber.Create(Pid))
        .AddPair('creation_key', CreationKey(H))
        .AddPair('module_base', IntToHex(Base, 16))
        .AddPair('break_address', IntToHex(Base + RVA, 16));
    finally
      CloseHandle(Snapshot);
    end;
  finally
    CloseHandle(H);
  end;
end;

function RequestBreak(Pid: DWORD; const ExpectedCreation: string): TJSONObject;
var H: THandle;
begin
  H := OpenDebuggee(Pid, True);
  try
    if (ExpectedCreation = '') or not SameText(CreationKey(H), ExpectedCreation) then
      raise Exception.Create('Debuggee identity changed; refusing break-in');
    if not DebugBreakProcess(H) then RaiseLastOSError;
    Result := TJSONObject.Create.AddPair('requested', TJSONBool.Create(True));
  finally
    CloseHandle(H);
  end;
end;

var Reply: TJSONObject; Pid: Integer; OutputFile: string;
begin
  Reply := nil;
  OutputFile := '';
  try
    try
      if (ParamCount = 3) and (ParamStr(1) = 'inspect') then OutputFile := ParamStr(3)
      else if (ParamCount = 4) and (ParamStr(1) = 'break') then OutputFile := ParamStr(4)
      else raise Exception.Create('Usage: inspect PID output.json | break PID creation_key output.json');
      if not TryStrToInt(ParamStr(2), Pid) or (Pid <= 0) then raise Exception.Create('PID must be positive');
      if ParamStr(1) = 'inspect' then Reply := Inspect(Pid)
      else Reply := RequestBreak(Pid, ParamStr(3));
      Reply.AddPair('success', TJSONBool.Create(True));
    except
      on E: Exception do
      begin
        Reply := TJSONObject.Create.AddPair('success', TJSONBool.Create(False)).AddPair('error', E.Message);
        ExitCode := 1;
      end;
    end;
    if OutputFile <> '' then TFile.WriteAllText(OutputFile, Reply.ToJSON, TEncoding.UTF8)
    else Writeln(Reply.ToJSON);
  finally
    Reply.Free;
  end;
end.
