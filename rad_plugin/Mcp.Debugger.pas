unit Mcp.Debugger;

interface

procedure Register;

implementation

uses
  Winapi.Windows, Winapi.TlHelp32, System.SysUtils, System.Classes, System.IOUtils,
  System.Win.Registry,
  System.JSON, System.TypInfo, System.Variants, System.Generics.Collections,
    ToolsAPI, CommonOptionStrs, DCCStrs, Mcp.JsonRpc, Mcp.LinuxDebug;

type
  TDebuggerBridge = class;

  TDataBreakpoint = record
    Breakpoint: IOTABreakpoint;
    Address: TOTAAddress;
    Size: Integer;
    ProcessId: LongWord;
  end;

  TDebugNotifier = class(TNotifierObject, IOTADebuggerNotifier, IOTADebuggerNotifier90)
  public
    Owner: TDebuggerBridge;
    procedure ProcessCreated(const Process: IOTAProcess);
    procedure ProcessDestroyed(const Process: IOTAProcess);
    procedure BreakpointAdded(const Breakpoint: IOTABreakpoint);
    procedure BreakpointDeleted(const Breakpoint: IOTABreakpoint);
    procedure BreakpointChanged(const Breakpoint: IOTABreakpoint);
    procedure CurrentProcessChanged(const Process: IOTAProcess);
    procedure ProcessStateChanged(const Process: IOTAProcess);
    function BeforeProgramLaunch(const Project: IOTAProject): Boolean;
    procedure ProcessMemoryChanged;
  end;

  TEvalNotifier = class(TNotifierObject, IOTAThreadNotifier, IOTAThreadNotifier160)
  public
    Owner: TDebuggerBridge;
    procedure ThreadNotify(Reason: TOTANotifyReason);
    procedure EvaluateComplete(const ExprStr, ResultStr: string; CanModify: Boolean;
      ResultAddress, ResultSize: LongWord; ReturnCode: Integer); overload;
    procedure EvaluateComplete(const ExprStr, ResultStr: string; CanModify: Boolean;
      ResultAddress: TOTAAddress; ResultSize: LongWord; ReturnCode: Integer); overload;
    procedure ModifyComplete(const ExprStr, ResultStr: string; ReturnCode: Integer);
  end;

  TDebuggerBridge = class
  private
    FRpc: TJsonRpcServer;
    FServices: IOTADebuggerServices;
    FNotifier: IOTADebuggerNotifier;
    FNotifierObject: TDebugNotifier;
    FNotifierIndex: Integer;
    FRoot, FDiscovery: string;
    FEvents: TObjectList<TJSONObject>;
    FEventId: Int64;
    FEvalThread: IOTAThread;
    FEvalNotifier: IOTAThreadNotifier;
    FEvalNotifierObject: TEvalNotifier;
    FEvalNotifierIndex, FEvalId: Integer;
    FEvaluation: TJSONObject;
    FPending: Boolean;
    FLaunchRequested: Boolean;
    FRemoteLaunch: Boolean;
    FLaunchTick: UInt64;
    FAttached, FDetachOnReset: Boolean;
    FPauseBreakpoint: IOTABreakpoint;
    FDataBreakpoints: TDictionary<string, TDataBreakpoint>;
    function JsonDataBreakpoint(const Id: string; const Item: TDataBreakpoint): TJSONObject;
    procedure ForgetDataBreakpoint(const BP: IOTABreakpoint);
    procedure ClearDataBreakpoints;
    function Handle(const Method: string; P: TJSONObject): TJSONValue;
    function Status: TJSONObject;
    function ProcessRequired(Stopped: Boolean): IOTAProcess;
    function ConfigureSourcePaths(const Project: IOTAProject): TJSONObject;
    function ThreadRequired(Id: LongWord): IOTAThread;
    function JsonThread(const Thread: IOTAThread): TJSONObject;
    function JsonBreakpoint(const BP: IOTABreakpoint): TJSONObject;
    function FindBreakpoint(const FileName: string; Line: Integer): IOTABreakpoint;
    procedure ClearEvalThread;
    procedure ClearPauseBreakpoint;
    function PauseHelperPath: string;
    function RunPauseHelper(const Arguments: string): TJSONObject;
    function PauseWin64(const Proc: IOTAProcess): TJSONObject;
    function PauseWin32(const Proc: IOTAProcess): TJSONObject;
  public
    constructor Create;
    destructor Destroy; override;
    procedure Event(const Kind: string; Data: TJSONObject);
    procedure EvaluationComplete(const Value: string; Address: TOTAAddress;
      Size: LongWord; CanModify: Boolean; ReturnCode: Integer);
  end;

var Bridge: TDebuggerBridge;

function ProcessState(const P: IOTAProcess): string;
const Names: array[TOTAProcessState] of string = ('nothing', 'running', 'stopping',
  'stopped', 'fault', 'resuming_fault', 'terminated', 'exception', 'no_process');
begin
  if P = nil then Exit('no_process');
  Result := Names[P.ProcessState];
end;

constructor TDebuggerBridge.Create;
var G: TGUID; Token, Directory: string; Info: TJSONObject; Registry: TRegistry;
  Expanded: array[0..32767] of Char;
begin
  inherited;
  FNotifierIndex := -1;
  FEvalNotifierIndex := -1;
  FEvents := TObjectList<TJSONObject>.Create(True);
  FDataBreakpoints := TDictionary<string, TDataBreakpoint>.Create;
  if not Supports(BorlandIDEServices, IOTADebuggerServices, FServices) then
    raise Exception.Create('IOTADebuggerServices unavailable');
  FRoot := ExcludeTrailingPathDelimiter(ExpandFileName(ExtractFilePath(ParamStr(0)) + '..'));
  Directory := GetEnvironmentVariable('DELPHI_MCP_BRIDGE_DIR');
  if Directory = '' then
  begin
    Registry := TRegistry.Create(KEY_READ);
    try
      Registry.RootKey := HKEY_CURRENT_USER;
      if Registry.OpenKeyReadOnly('Software\DelphiCompilerMCP\23.0') and
        Registry.ValueExists('BridgeDirectory') then Directory := Registry.ReadString('BridgeDirectory');
    finally
      Registry.Free;
    end;
  end;
  if Directory = '' then
    Directory := TPath.Combine(GetEnvironmentVariable('LOCALAPPDATA'), 'delphi-compiler-mcp\bridges');
  if ExpandEnvironmentStrings(PChar(Directory), @Expanded[0], Length(Expanded)) > Cardinal(Length(Expanded)) then
    raise Exception.Create('Bridge directory expansion is too long');
  Directory := PChar(@Expanded[0]);
  if TPath.IsRelativePath(Directory) then raise Exception.Create('Bridge directory must be absolute');
  FDiscovery := ExpandFileName(Directory);
  ForceDirectories(FDiscovery);
  FDiscovery := TPath.Combine(FDiscovery, IntToStr(GetCurrentProcessId) + '.json');
  CreateGUID(G);
  Token := GUIDToString(G);
  CreateGUID(G);
  Token := Token + GUIDToString(G);
  FRpc := TJsonRpcServer.Create(Token,
    function(const Method: string; Params: TJSONObject): TJSONValue
    begin
      Result := Handle(Method, Params);
    end);
  FRpc.Start;
  FNotifierObject := TDebugNotifier.Create;
  FNotifierObject.Owner := Self;
  FNotifier := FNotifierObject;
  FNotifierIndex := FServices.AddNotifier(FNotifier);
  Info := TJSONObject.Create;
  try
    Info.AddPair('protocol', TJSONNumber.Create(1));
    Info.AddPair('pid', TJSONNumber.Create(GetCurrentProcessId));
    Info.AddPair('delphi_root', FRoot);
    Info.AddPair('ide_path', ParamStr(0));
    Info.AddPair('host', '127.0.0.1');
    Info.AddPair('port', TJSONNumber.Create(FRpc.Port));
    Info.AddPair('token', Token);
    TFile.WriteAllText(FDiscovery + '.tmp', Info.ToJSON, TEncoding.UTF8);
    if TFile.Exists(FDiscovery) then TFile.Delete(FDiscovery);
    TFile.Move(FDiscovery + '.tmp', FDiscovery);
  finally
    Info.Free;
  end;
end;

destructor TDebuggerBridge.Destroy;
begin
  if Assigned(FNotifierObject) then FNotifierObject.Owner := nil;
  if (FServices <> nil) and (FNotifierIndex >= 0) then
    FServices.RemoveNotifier(FNotifierIndex);
  FNotifier := nil;
  ClearEvalThread;
  ClearPauseBreakpoint;
  ClearDataBreakpoints;
  FDataBreakpoints.Free;
  FRpc.Free;
  if (FDiscovery <> '') and TFile.Exists(FDiscovery) then TFile.Delete(FDiscovery);
  FEvaluation.Free;
  FEvents.Free;
  FServices := nil;
  inherited;
end;

procedure TDebuggerBridge.ClearEvalThread;
begin
  if Assigned(FEvalNotifierObject) then FEvalNotifierObject.Owner := nil;
  if (FEvalThread <> nil) and (FEvalNotifierIndex >= 0) then
    try
      FEvalThread.RemoveNotifier(FEvalNotifierIndex);
    except
      // The IDE may already have destroyed the thread at process teardown.
    end;
  FEvalNotifierObject := nil;
  FEvalNotifierIndex := -1;
  FEvalNotifier := nil;
  FEvalThread := nil;
  if FPending then
  begin
    FPending := False;
    FreeAndNil(FEvaluation);
    FEvaluation := TJSONObject.Create.AddPair('status', 'cancelled')
      .AddPair('evaluation_id', TJSONNumber.Create(FEvalId));
  end;
end;

procedure TDebuggerBridge.ClearPauseBreakpoint;
begin
  if FPauseBreakpoint = nil then Exit;
  FServices.RemoveBreakpoint(FPauseBreakpoint);
  FPauseBreakpoint := nil;
end;

procedure TDebuggerBridge.ForgetDataBreakpoint(const BP: IOTABreakpoint);
var Item: TPair<string, TDataBreakpoint>;
  Left, Right: IUnknown;
begin
  Supports(BP, IUnknown, Left);
  for Item in FDataBreakpoints do
  begin
    Supports(Item.Value.Breakpoint, IUnknown, Right);
    if Left = Right then
    begin
      FDataBreakpoints.Remove(Item.Key);
      Exit;
    end;
  end;
end;

procedure TDebuggerBridge.ClearDataBreakpoints;
var Item: TPair<string, TDataBreakpoint>;
begin
  if (FDataBreakpoints = nil) or (FServices = nil) then Exit;
  for Item in FDataBreakpoints.ToArray do
    FServices.RemoveBreakpoint(Item.Value.Breakpoint);
  FDataBreakpoints.Clear;
end;

function TDebuggerBridge.JsonDataBreakpoint(const Id: string; const Item: TDataBreakpoint): TJSONObject;
begin
  Result := JsonBreakpoint(Item.Breakpoint);
  Result.AddPair('id', Id).AddPair('address', '0x' + IntToHex(Item.Address, 16))
    .AddPair('size', TJSONNumber.Create(Item.Size))
    .AddPair('process_id', TJSONNumber.Create(Item.ProcessId))
    .AddPair('access', 'write');
end;

function TDebuggerBridge.RunPauseHelper(const Arguments: string): TJSONObject;
var Helper, OutputFile, Command: string; Startup: TStartupInfo;
  Child: TProcessInformation; Code: DWORD; Value: TJSONValue;
begin
  Helper := PauseHelperPath;
  if not TFile.Exists(Helper) then
    raise Exception.Create('Win64 pause helper is missing; reinstall the IDE package: ' + Helper);
  OutputFile := TPath.GetTempFileName;
  try
    Command := '"' + Helper + '" ' + Arguments + ' "' + OutputFile + '"';
    UniqueString(Command);
    FillChar(Startup, SizeOf(Startup), 0);
    Startup.cb := SizeOf(Startup);
    Startup.dwFlags := STARTF_USESHOWWINDOW;
    Startup.wShowWindow := SW_HIDE;
    FillChar(Child, SizeOf(Child), 0);
    if not CreateProcess(PChar(Helper), PChar(Command), nil, nil, False,
      CREATE_NO_WINDOW, nil, nil, Startup, Child) then RaiseLastOSError;
    try
      if WaitForSingleObject(Child.hProcess, 5000) <> WAIT_OBJECT_0 then
      begin
        TerminateProcess(Child.hProcess, 124);
        WaitForSingleObject(Child.hProcess, 1000);
        raise Exception.Create('Win64 pause helper timed out; outcome unknown, inspect debugger state before retrying');
      end;
      if not GetExitCodeProcess(Child.hProcess, Code) then RaiseLastOSError;
    finally
      CloseHandle(Child.hThread);
      CloseHandle(Child.hProcess);
    end;
    Value := TJSONObject.ParseJSONValue(TFile.ReadAllText(OutputFile, TEncoding.UTF8));
    if not (Value is TJSONObject) then
    begin
      Value.Free;
      raise Exception.Create('Invalid Win64 pause helper response');
    end;
    Result := TJSONObject(Value);
    if (Code <> 0) or not Result.GetValue<Boolean>('success', False) then
    begin
      Command := Result.GetValue<string>('error', 'Win64 pause helper failed');
      Result.Free;
      raise Exception.Create(Command);
    end;
  finally
    TFile.Delete(OutputFile);
  end;
end;

function TDebuggerBridge.PauseHelperPath: string;
begin
  Result := TPath.Combine(ExtractFileDir(GetModuleName(FindHInstance(@Register))), 'DelphiMcpWin64Pause.exe');
end;

function TDebuggerBridge.PauseWin32(const Proc: IOTAProcess): TJSONObject;
var H, Snapshot: THandle; Pid, Code: DWORD; Debugged, TargetWow64, IdeWow64: BOOL;
  Local: HMODULE; LocalPath: array[0..32767] of Char;
  RVA: NativeUInt; Addr, Base: TOTAAddress; Entry: TModuleEntry32;
  Found: Boolean; I: Integer;
begin
  if FPauseBreakpoint <> nil then raise Exception.Create('A pause is already pending; await its stop');
  Pid := Proc.OSProcessId;
  if (Pid = 0) or (Pid = GetCurrentProcessId) then raise Exception.Create('Invalid Win32 debuggee identity');
  // Keep the process handle open through inspection and break-in. Do not reopen
  // by PID after inspection: a restarted/exited process must never be targeted.
  H := OpenProcess(PROCESS_QUERY_INFORMATION or PROCESS_VM_READ or PROCESS_CREATE_THREAD or
    PROCESS_VM_OPERATION or PROCESS_VM_WRITE, False, Pid);
  if H = 0 then RaiseLastOSError;
  try
    if not IsWow64Process(H, TargetWow64) or not IsWow64Process(GetCurrentProcess, IdeWow64) then RaiseLastOSError;
    if TargetWow64 <> IdeWow64 then raise Exception.Create('Win32 pause requires the IDE and target to have matching bitness');
    if not CheckRemoteDebuggerPresent(H, Debugged) then RaiseLastOSError;
    if not Debugged then raise Exception.Create('Refusing break-in: process is not debugged');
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
          if not SameFileName(Entry.szExePath, LocalPath) or (RVA >= Entry.modBaseSize) then
            raise Exception.Create('Target Windows module does not match the Win32 IDE');
          Base := NativeUInt(Entry.modBaseAddr);
          Break;
        end;
        Found := Module32Next(Snapshot, Entry);
      end;
    finally
      CloseHandle(Snapshot);
    end;
    if Base = 0 then raise Exception.Create('Target Windows module not found');
    // Resolve the x86 image from the OS snapshot of this held process handle's
    // PID. The Win32 IDE module catalogue need not expose system DLL bases.
    Addr := Base + RVA;
    for I := 0 to FServices.AddressBkptCount - 1 do
      if FServices.AddressBkpts[I].Address = Addr then
        raise Exception.Create('An existing breakpoint occupies the Windows break-in entry; preserving it');
    if not GetExitCodeProcess(H, Code) then RaiseLastOSError;
    if (Code <> STILL_ACTIVE) or (FServices.CurrentProcess = nil) or
      (FServices.CurrentProcess.OSProcessId <> Pid) or (Proc.ProcessState <> psRunning) then
      raise Exception.Create('Debuggee state changed before pause');
    if not CheckRemoteDebuggerPresent(H, Debugged) then RaiseLastOSError;
    if not Debugged then raise Exception.Create('Debugger detached before pause');
    FPauseBreakpoint := FServices.NewAddressBreakpoint(Addr, 1, atExecute, Proc);
    if FPauseBreakpoint = nil then raise Exception.Create('IDE refused the temporary pause breakpoint');
    try
      // IOTAProcess.Pause can be ignored after switching debugger backends.
      // The owned entry breakpoint also handles IDE non-user-break filtering.
      if not DebugBreakProcess(H) then RaiseLastOSError;
    except
      ClearPauseBreakpoint;
      raise;
    end;
    Event('debug/pauseRequested', TJSONObject.Create.AddPair('process_id', TJSONNumber.Create(Pid)));
    Result := TJSONObject.Create.AddPair('accepted', TJSONBool.Create(True)).AddPair('method', 'win32_break_in');
  finally
    CloseHandle(H);
  end;
end;

function TDebuggerBridge.PauseWin64(const Proc: IOTAProcess): TJSONObject;
var Info, Reply: TJSONObject; Addr, Base: TOTAAddress; I: Integer;
  Found: Boolean; Pid: DWORD; PM: IOTAProcessModule;
begin
  if FPauseBreakpoint <> nil then raise Exception.Create('A Win64 pause is already pending; await its stop');
  Pid := Proc.OSProcessId;
  Info := RunPauseHelper('inspect ' + UIntToStr(Pid));
  try
    Addr := StrToUInt64('$' + Info.GetValue<string>('break_address'));
    Base := StrToUInt64('$' + Info.GetValue<string>('module_base'));
    Found := False;
    for I := 0 to Proc.ProcessModuleCount - 1 do
    begin
      PM := Proc.ProcessModules[I];
      if SameText(ExtractFileName(PM.GetModuleFileName), 'ntdll.dll') and (PM.GetBaseAddress = Base) then Found := True;
    end;
    if not Found or (Info.GetValue<DWORD>('pid') <> Pid) then
      raise Exception.Create('Windows module/debuggee identity mismatch');
    for I := 0 to FServices.AddressBkptCount - 1 do
      if FServices.AddressBkpts[I].Address = Addr then
        raise Exception.Create('An existing breakpoint occupies the Windows break-in entry; preserving it');
    if (FServices.CurrentProcess = nil) or (FServices.CurrentProcess.OSProcessId <> Pid) or
      (Proc.ProcessState <> psRunning) then raise Exception.Create('Debuggee state changed before pause');
    FPauseBreakpoint := FServices.NewAddressBreakpoint(Addr, 1, atExecute, Proc);
    if FPauseBreakpoint = nil then raise Exception.Create('IDE refused the temporary pause breakpoint');
    try
      Reply := RunPauseHelper('break ' + UIntToStr(Pid) + ' ' + Info.GetValue<string>('creation_key'));
      Reply.Free;
    except
      ClearPauseBreakpoint;
      raise;
    end;
    Event('debug/pauseRequested', TJSONObject.Create.AddPair('process_id', TJSONNumber.Create(Pid)));
    Result := TJSONObject.Create.AddPair('accepted', TJSONBool.Create(True)).AddPair('method', 'win64_break_in');
  finally
    Info.Free;
  end;
end;

procedure TDebuggerBridge.Event(const Kind: string; Data: TJSONObject);
begin
  Inc(FEventId);
  FEvents.Add(TJSONObject.Create.AddPair('sequence', TJSONNumber.Create(FEventId))
    .AddPair('method', Kind).AddPair('params', Data));
  while FEvents.Count > 1000 do FEvents.Delete(0);
end;

function TDebuggerBridge.ConfigureSourcePaths(const Project: IOTAProject): TJSONObject;
var Paths, Parts, Unresolved: TStringList; Base, Item: string;
  I: Integer; WasModified: Boolean; Directories, Unknown: TJSONArray;
  function ExpandMacros(const Text: string): string;
  var Start, Finish, Attempt, Replacements: Integer; Key, Value, Previous: string;
  begin
    Result := Text;
    for Attempt := 1 to 8 do
    begin
      Previous := Result;
      Start := Pos('$(', Result);
      Replacements := 0;
      while Start > 0 do
      begin
        Inc(Replacements);
        if Replacements > 64 then Break;
        Finish := Start + 2;
        while (Finish <= Length(Result)) and (Result[Finish] <> ')') do Inc(Finish);
        if Finish > Length(Result) then Break;
        Key := Copy(Result, Start + 2, Finish - Start - 2);
        if SameText(Key, 'BDS') then Value := FRoot
        else if SameText(Key, 'BDSBIN') then Value := TPath.Combine(FRoot, 'bin')
        else if SameText(Key, 'BDSLIB') then Value := TPath.Combine(FRoot, 'lib')
        else if SameText(Key, 'Platform') then Value := Project.CurrentPlatform
        else if SameText(Key, 'Config') or SameText(Key, 'Configuration') then Value := Project.CurrentConfiguration
        else if SameText(Key, 'PROJECTDIR') or SameText(Key, 'MSBuildProjectDirectory') then Value := Base
        else if SameText(Key, 'MSBuildThisFileDirectory') then Value := IncludeTrailingPathDelimiter(Base)
        else
        begin
          Value := GetEnvironmentVariable(Key);
          if Value = '' then
            try Value := VarToStr(Project.ProjectOptions.Values[Key]); except Value := ''; end;
        end;
        if Value = '' then Break;
        Delete(Result, Start, Finish - Start + 1);
        Insert(Value, Result, Start);
        Start := Pos('$(', Result);
      end;
      if Result = Previous then Break;
    end;
  end;
  procedure AddPath(const Value: string);
  var Directory: string;
  begin
    Directory := Trim(ExpandMacros(Value));
    if Directory = '' then Exit;
    if Pos('$(', Directory) > 0 then
    begin
      if Unresolved.IndexOf(Directory) < 0 then Unresolved.Add(Directory);
      Exit;
    end;
    if not TPath.IsPathRooted(Directory) then Directory := TPath.Combine(Base, Directory);
    Directory := ExcludeTrailingPathDelimiter(ExpandFileName(Directory));
    if TDirectory.Exists(Directory) and (Paths.IndexOf(Directory) < 0) then Paths.Add(Directory);
  end;
  procedure AddList(const Value: string);
  var Part: string;
  begin
    Parts.DelimitedText := ExpandMacros(Value);
    for Part in Parts do AddPath(Part);
  end;
begin
  Base := ExtractFileDir(Project.FileName);
  Paths := TStringList.Create; Parts := TStringList.Create; Unresolved := TStringList.Create;
  try
    Paths.CaseSensitive := False; Paths.Delimiter := ';'; Paths.StrictDelimiter := True;
    Parts.Delimiter := ';'; Parts.StrictDelimiter := True;
    AddList(VarToStr(Project.ProjectOptions.Values[sDebugger_DebugSourcePath]));
    AddPath(Base);
    for I := 0 to Project.GetModuleCount - 1 do
      AddPath(ExtractFileDir(Project.GetModule(I).FileName));
    AddList(VarToStr(Project.ProjectOptions.Values[sUnitSearchPath]));
    for Item in TArray<string>.Create('source\rtl\sys', 'source\rtl\common',
      'source\rtl\win', 'source\vcl', 'source\fmx', 'source\ToolsAPI') do
      AddPath(TPath.Combine(FRoot, Item));
    if Project.CurrentPlatform = 'Linux64' then
    begin
      AddPath(TPath.Combine(FRoot, 'source\rtl\posix'));
      AddPath(TPath.Combine(FRoot, 'source\rtl\linux'));
    end;
    WasModified := Project.ProjectOptions.ModifiedState;
    try
      Project.ProjectOptions.Values[sDebugger_DebugSourcePath] := Paths.DelimitedText;
    finally
      Project.ProjectOptions.ModifiedState := WasModified;
    end;
    Directories := TJSONArray.Create; Unknown := TJSONArray.Create;
    Result := TJSONObject.Create.AddPair('directories', Directories).AddPair('unresolved', Unknown);
    for Item in Paths do Directories.Add(Item);
    for Item in Unresolved do Unknown.Add(Item);
  finally
    Unresolved.Free; Parts.Free; Paths.Free;
  end;
end;

function TDebuggerBridge.JsonThread(const Thread: IOTAThread): TJSONObject;
var P: IOTAProcess; SourceReadable: Boolean;
begin
  Result := TJSONObject.Create;
  if Thread = nil then Exit;
  Result.AddPair('thread_id', TJSONNumber.Create(Thread.OSThreadID));
  Result.AddPair('name', Thread.ThreadName);
  Result.AddPair('state', GetEnumName(TypeInfo(TOTAThreadState), Ord(Thread.State)));
  P := FServices.CurrentProcess;
  // The Linux LLDB backend can report tsNone at a real source breakpoint.
  // Only for that backend use its observed stopped process state; never query
  // source positions on a running Windows or Linux thread.
  SourceReadable := Thread.State = tsStopped;
  if (P <> nil) and (P.GetProcessType = optLinux64) then
    SourceReadable := P.ProcessState in [psStopped, psException, psFault];
  if SourceReadable then
  begin
    Result.AddPair('file', Thread.CurrentFile);
    Result.AddPair('line', TJSONNumber.Create(Thread.CurrentLine));
  end
  else
  begin
    Result.AddPair('file', '');
    Result.AddPair('line', TJSONNumber.Create(0));
  end;
end;

function TDebuggerBridge.Status: TJSONObject;
var P: IOTAProcess; Caps: TJSONArray; IsLinux: Boolean;
begin
  P := FServices.CurrentProcess;
  if (P = nil) or (P.ProcessState in [psStopped, psException, psFault, psNoProcess, psTerminated]) then
    ClearPauseBreakpoint;
  Result := TJSONObject.Create;
  Result.AddPair('pid', TJSONNumber.Create(GetCurrentProcessId));
  Result.AddPair('delphi_root', FRoot);
  Result.AddPair('ide_path', ParamStr(0));
  Result.AddPair('protocol', TJSONNumber.Create(1));
  Result.AddPair('debug_platforms', TJSONArray.Create.Add('Win32').Add('Win64').Add('Linux64'));
  Result.AddPair('state', ProcessState(P));
  if (P = nil) and FLaunchRequested then
  begin
    Result.RemovePair('state').Free;
    if GetTickCount64 - FLaunchTick < 15000 then Result.AddPair('state', 'starting')
    else if FRemoteLaunch then Result.AddPair('state', 'launch_pending')
    else if FAttached then Result.AddPair('state', 'attach_failed')
    else Result.AddPair('state', 'launch_failed');
  end;
  Result.AddPair('event_sequence', TJSONNumber.Create(FEventId));
  Result.AddPair('bridge_directory', ExtractFileDir(FDiscovery));
  Result.AddPair('win64_pause_helper', PauseHelperPath);
  Result.AddPair('win64_pause_helper_available', TJSONBool.Create(TFile.Exists(PauseHelperPath)));
  Result.AddPair('address_breakpoint_count', TJSONNumber.Create(FServices.AddressBkptCount));
  IsLinux := ((P <> nil) and (P.GetProcessType = optLinux64)) or
    ((P = nil) and (GetActiveProject <> nil) and (GetActiveProject.CurrentPlatform = 'Linux64'));
  if IsLinux then Result.AddPair('process_scope', 'remote')
  else Result.AddPair('process_scope', 'local');
  if P <> nil then Result.AddPair('process_type', GetEnumName(TypeInfo(TOTAProcessType), Ord(P.GetProcessType)));
  Caps := TJSONArray.Create;
  Caps.Add('launch').Add('continue').Add('stop')
    .Add('step_over').Add('step_into').Add('step_out').Add('source_breakpoints')
    .Add('conditional_breakpoints').Add('threads').Add('stack_trace')
    .Add('evaluate').Add('deferred_evaluate').Add('events');
  Result.AddPair('capabilities', Caps);
  Caps.Add('pause');
  if not IsLinux then Caps.Add('attach').Add('data_breakpoints');
  Result.AddPair('pause_pending', TJSONBool.Create(FPauseBreakpoint <> nil));
  if (P <> nil) and not (P.ProcessState in [psNothing, psTerminated, psNoProcess]) then
  begin
    Result.AddPair('process_id', TJSONNumber.Create(P.OSProcessId));
    Result.AddPair('executable', P.ExeName);
    if IsLinux and (GetActiveProject <> nil) then
      Result.AddPair('local_project_target', GetActiveProject.ProjectOptions.TargetName);
      // Source-position queries are only valid for a stopped debugger thread.
      // Querying them while the Win64 engine is running can disconnect it.
      if P.ProcessState in [psStopped, psException, psFault] then
        Result.AddPair('thread', JsonThread(P.CurrentThread));
  end;
end;

function TDebuggerBridge.ProcessRequired(Stopped: Boolean): IOTAProcess;
begin
  Result := FServices.CurrentProcess;
  if (Result = nil) or (Result.ProcessState in [psNothing, psTerminated, psNoProcess]) then
    raise Exception.Create('No active debuggee');
  if Stopped and not (Result.ProcessState in [psStopped, psException, psFault]) then
    raise Exception.Create('Debuggee must be stopped');
end;

function TDebuggerBridge.ThreadRequired(Id: LongWord): IOTAThread;
var P: IOTAProcess; I: Integer;
begin
  P := ProcessRequired(True);
  if Id = 0 then Result := P.CurrentThread
  else
  begin
    Result := nil;
    for I := 0 to P.ThreadCount - 1 do
      if P.Threads[I].OSThreadID = Id then
      begin
        Result := P.Threads[I];
        Break;
      end;
  end;
  if Result = nil then raise Exception.Create('Thread not found');
end;

function TDebuggerBridge.JsonBreakpoint(const BP: IOTABreakpoint): TJSONObject;
begin
  Result := TJSONObject.Create.AddPair('file', BP.FileName)
    .AddPair('line', TJSONNumber.Create(BP.LineNumber))
    .AddPair('enabled', TJSONBool.Create(BP.Enabled))
    .AddPair('condition', BP.Expression)
    .AddPair('pass_count', TJSONNumber.Create(BP.PassCount))
    .AddPair('valid', TJSONBool.Create(BP.ValidInCurrentProcess));
end;

function TDebuggerBridge.FindBreakpoint(const FileName: string; Line: Integer): IOTABreakpoint;
var I: Integer; BP: IOTABreakpoint;
begin
  Result := nil;
  for I := 0 to FServices.SourceBkptCount - 1 do
  begin
    BP := FServices.SourceBkpts[I];
    if SameFileName(ExpandFileName(BP.FileName), ExpandFileName(FileName)) and
      (BP.LineNumber = Line) then Exit(BP);
  end;
end;

procedure TDebuggerBridge.EvaluationComplete(const Value: string; Address: TOTAAddress;
  Size: LongWord; CanModify: Boolean; ReturnCode: Integer);
begin
  if not FPending then Exit;
  FPending := False;
  FreeAndNil(FEvaluation);
  FEvaluation := TJSONObject.Create.AddPair('evaluation_id', TJSONNumber.Create(FEvalId))
    .AddPair('status', 'complete').AddPair('success', TJSONBool.Create(ReturnCode = 0))
    .AddPair('value', Value).AddPair('address', IntToHex(Address, 16))
    .AddPair('size', TJSONNumber.Create(Size)).AddPair('can_modify', TJSONBool.Create(CanModify));
  Event('debug/evaluationComplete', FEvaluation.Clone as TJSONObject);
end;

function TDebuggerBridge.Handle(const Method: string; P: TJSONObject): TJSONValue;
var
  Proc: IOTAProcess;
  Thread: IOTAThread;
  BP: IOTABreakpoint;
  A: TJSONArray;
  O: TJSONObject;
  I, Line, Count, MaxItems: Integer;
  After, Cursor, Oldest: Int64;
  FileName, Expr, Exe, TargetPlatform: string;
  Buffer: array[0..16383] of Char;
  CanModify: Boolean;
  Address: TOTAAddress;
  Size, Value: LongWord;
  EvalResult: TOTAEvaluateResult;
  StackState: TOTACallStackState;
  Project: IOTAProject;
  Actions: IOTAActionServices;
  Editors: IOTAEditorServices;
  EditActions: IOTAEditActions;
  PM: IOTAProcessModule;
  Data: TDataBreakpoint;
  DataPair: TPair<string, TDataBreakpoint>;
  DataId, AddressText: string;
  DataGuid: TGUID;
  View: IOTAEditView;
  EditPos: TOTAEditPos;
  Identity, OwnedIdentity: IUnknown;
  IsOwned: Boolean;
begin
  if Method = 'debug/status' then Exit(Status);
  if Method = 'debug/openUnit' then
  begin
    FileName := P.GetValue<string>('file', '');
    Line := P.GetValue<Integer>('line', 1);
    if not TFile.Exists(FileName) or (Line < 1) then raise Exception.Create('Require an existing file and positive line');
    Expr := LowerCase(ExtractFileExt(FileName));
    if (Expr <> '.pas') and (Expr <> '.pp') and (Expr <> '.inc') and
      (Expr <> '.dpr') and (Expr <> '.dpk') then raise Exception.Create('Only Pascal source files can be opened');
    if (Expr = '.dpr') or (Expr = '.dpk') then
    begin
      Project := GetActiveProject;
      if (Project <> nil) and not SameFileName(ChangeFileExt(Project.FileName, ''), ChangeFileExt(FileName, '')) then
        raise Exception.Create('Refusing to replace another active project while opening a program/package');
    end;
    if not Supports(BorlandIDEServices, IOTAActionServices, Actions) or
      not Supports(BorlandIDEServices, IOTAEditorServices, Editors) then
      raise Exception.Create('IDE editor services unavailable');
    if not Actions.OpenFile(FileName) then raise Exception.Create('IDE refused to open unit');
    View := Editors.TopView;
    if (View = nil) or not SameFileName(View.Buffer.FileName, FileName) then
      raise Exception.Create('Requested unit is not the active editor; inspect IDE state');
    EditPos.Line := Line;
    EditPos.Col := 1;
    View.CursorPos := EditPos;
    View.Center(Line, 1);
    Exit(TJSONObject.Create.AddPair('file', View.Buffer.FileName)
      .AddPair('line', TJSONNumber.Create(View.CursorPos.Line)).AddPair('backend', 'ToolsAPI'));
  end;
  if Method = 'debug/pollEvents' then
  begin
    After := P.GetValue<Int64>('after', 0);
    MaxItems := P.GetValue<Integer>('max_items', 50);
    if (MaxItems < 1) or (MaxItems > 500) then raise Exception.Create('max_items must be 1..500');
    A := TJSONArray.Create;
    Cursor := After;
    Oldest := FEventId + 1;
    if FEvents.Count > 0 then Oldest := FEvents[0].GetValue<Int64>('sequence');
    for O in FEvents do
      if (O.GetValue<Int64>('sequence') > After) and (A.Count < MaxItems) then
      begin
        A.AddElement(O.Clone as TJSONValue);
        Cursor := O.GetValue<Int64>('sequence');
      end;
    Exit(TJSONObject.Create.AddPair('events', A).AddPair('cursor', TJSONNumber.Create(Cursor))
      .AddPair('overflow', TJSONBool.Create(After < Oldest - 1)));
  end;
  if Method = 'debug/listBreakpoints' then
  begin
    A := TJSONArray.Create;
    for I := 0 to FServices.SourceBkptCount - 1 do A.AddElement(JsonBreakpoint(FServices.SourceBkpts[I]));
    Exit(TJSONObject.Create.AddPair('breakpoints', A));
  end;
  if Method = 'debug/listDataBreakpoints' then
  begin
    A := TJSONArray.Create;
    for DataPair in FDataBreakpoints do
      A.AddElement(JsonDataBreakpoint(DataPair.Key, DataPair.Value));
    Exit(TJSONObject.Create.AddPair('breakpoints', A));
  end;
  if Method = 'debug/removeDataBreakpoint' then
  begin
    ProcessRequired(True);
    DataId := P.GetValue<string>('id', '');
    if not FDataBreakpoints.TryGetValue(DataId, Data) then
      raise Exception.Create('Owned data breakpoint not found');
    FServices.RemoveBreakpoint(Data.Breakpoint);
    FDataBreakpoints.Remove(DataId);
    Exit(TJSONObject.Create.AddPair('removed', TJSONBool.Create(True)));
  end;
  if Method = 'debug/setDataBreakpoint' then
  begin
    Proc := ProcessRequired(True);
    AddressText := P.GetValue<string>('address', '');
    if not AddressText.StartsWith('0x') then
      raise Exception.Create('Address must be a 0x-prefixed hexadecimal string');
    if not TryStrToUInt64('$' + Copy(AddressText, 3, MaxInt), Data.Address) or (Data.Address = 0) then
      raise Exception.Create('Invalid memory address');
    Data.Size := P.GetValue<Integer>('size', 4);
    if not (Data.Size in [1, 2, 4, 8]) or (Data.Address mod UInt64(Data.Size) <> 0) then
      raise Exception.Create('Data breakpoint requires size 1, 2, 4 or 8 and a naturally aligned address');
    if not (Proc.GetProcessType in [optWin32, optWin64, optWin64x]) then
      raise Exception.Create('Data breakpoints are supported for Windows x86/x64 targets only');
    if (Proc.GetProcessType = optWin32) and ((Data.Size = 8) or (Data.Address > High(LongWord))) then
      raise Exception.Create('Win32 data breakpoint requires a 32-bit address and size at most 4');
    if P.GetValue<string>('access', 'write') <> 'write' then
      raise Exception.Create('Only write access is supported; pure read watchpoints are not exposed');
    if P.GetValue<Integer>('pass_count', 0) < 0 then raise Exception.Create('pass_count must be nonnegative');
    if Length(P.GetValue<string>('condition', '')) > 8192 then raise Exception.Create('Condition is too long');
    try
      Count := Proc.ReadProcessMemory(Data.Address, Data.Size, Buffer[0]);
    except
      raise Exception.Create('Memory range is not readable in this debuggee');
    end;
    if Count <> Data.Size then raise Exception.Create('Memory range is not readable in this debuggee');
    // Hardware slots are shared with IDE/user breakpoints; never evict one.
    for DataPair in FDataBreakpoints do
      if DataPair.Value.Address = Data.Address then
        raise Exception.Create('An existing data breakpoint occupies this address; preserving it');
    Count := 0;
    for I := 0 to FServices.AddressBkptCount - 1 do
      if FServices.AddressBkpts[I].AccessType <> atExecute then
      begin
        Supports(FServices.AddressBkpts[I], IUnknown, Identity);
        IsOwned := False;
        for DataPair in FDataBreakpoints do
        begin
          Supports(DataPair.Value.Breakpoint, IUnknown, OwnedIdentity);
          if Identity = OwnedIdentity then IsOwned := True;
        end;
        if not IsOwned and (FServices.AddressBkpts[I].AddressInProcess(Proc) = 0) and
          (FServices.AddressBkpts[I].Address = 0) then
          raise Exception.Create('An IDE data breakpoint has no stable address; preserving it without creating a possible duplicate');
        if (FServices.AddressBkpts[I].AddressInProcess(Proc) = Data.Address) or
          (FServices.AddressBkpts[I].Address = Data.Address) then
          raise Exception.Create('An existing data breakpoint occupies this address; preserving it');
        Inc(Count);
      end;
    if Count >= 4 then raise Exception.Create('Hardware data breakpoint slots are exhausted');
    Data.Breakpoint := FServices.NewAddressBreakpoint(Data.Address, Data.Size, atWrite, Proc);
    if Data.Breakpoint = nil then raise Exception.Create('IDE refused data breakpoint');
    try
      Data.Breakpoint.Expression := P.GetValue<string>('condition', '');
      Data.Breakpoint.PassCount := P.GetValue<Integer>('pass_count', 0);
      Data.Breakpoint.Enabled := P.GetValue<Boolean>('enabled', True);
      Data.ProcessId := Proc.OSProcessId;
      CreateGUID(DataGuid);
      DataId := GUIDToString(DataGuid);
      FDataBreakpoints.Add(DataId, Data);
      Exit(JsonDataBreakpoint(DataId, Data));
    except
      FServices.RemoveBreakpoint(Data.Breakpoint);
      raise;
    end;
  end;
  if (Method = 'debug/setBreakpoint') or (Method = 'debug/removeBreakpoint') then
  begin
    FileName := P.GetValue<string>('file', '');
    Line := P.GetValue<Integer>('line', 0);
    if (FileName = '') or (Line <= 0) then raise Exception.Create('Require file and positive line');
    BP := FindBreakpoint(FileName, Line);
    if Method = 'debug/removeBreakpoint' then
    begin
      if BP = nil then raise Exception.Create('Breakpoint not found');
      FServices.RemoveBreakpoint(BP);
      Exit(TJSONObject.Create.AddPair('removed', TJSONBool.Create(True)));
    end;
    if not TFile.Exists(FileName) then raise Exception.Create('Source file not found');
    if BP = nil then BP := FServices.NewSourceBreakpoint(FileName, Line, nil);
    if BP = nil then raise Exception.Create('Debugger refused breakpoint');
    BP.Enabled := P.GetValue<Boolean>('enabled', True);
    BP.Expression := P.GetValue<string>('condition', '');
    BP.PassCount := P.GetValue<Integer>('pass_count', 0);
    Exit(JsonBreakpoint(BP));
  end;
  if (Method = 'debug/launch') or (Method = 'debug/attach') or (Method = 'debug/prepareProject') then
  begin
    Proc := FServices.CurrentProcess;
    if (Proc <> nil) and not (Proc.ProcessState in [psNothing, psTerminated, psNoProcess]) then
      raise Exception.Create('A debuggee is already active; stop it explicitly first');
    if Method <> 'debug/attach' then
    begin
      TargetPlatform := P.GetValue<string>('platform', 'Win32');
      if (TargetPlatform <> 'Win32') and (TargetPlatform <> 'Win64') and (TargetPlatform <> 'Linux64') then
        raise Exception.Create('platform must be Win32, Win64 or Linux64');
      Exe := P.GetValue<string>('project', '');
      if not TFile.Exists(Exe) then raise Exception.Create('Project not found');
      Project := GetActiveProject;
      if (Project = nil) or not SameFileName(Project.FileName, Exe) then
      begin
        if Project <> nil then
          raise Exception.Create('Another project is active. Open the requested project in this IDE explicitly first, or use a separate IDE instance.');
        if not Supports(BorlandIDEServices, IOTAActionServices, Actions) then
          raise Exception.Create('Project services unavailable');
        if not Actions.OpenProject(Exe, True) then raise Exception.Create('Could not open project');
        Project := GetActiveProject;
      end;
      if Project = nil then raise Exception.Create('No active project');
      if TargetPlatform = 'Linux64' then
      begin
        O := PrepareLinuxProject(Project, P, Method = 'debug/launch');
        try
          if Method = 'debug/prepareProject' then
            Exit(TJSONObject.Create.AddPair('project', Project.FileName)
              .AddPair('target', Project.ProjectOptions.TargetName)
              .AddPair('platform', Project.CurrentPlatform).AddPair('config', Project.CurrentConfiguration)
              .AddPair('debug_source_paths', ConfigureSourcePaths(Project))
              .AddPair('linux', O.Clone as TJSONValue));
        finally
          O.Free;
        end;
      end
      else
      begin
        Project.CurrentPlatform := TargetPlatform;
        Project.CurrentConfiguration := P.GetValue<string>('config', 'Debug');
      end;
      if Method = 'debug/prepareProject' then
        Exit(TJSONObject.Create.AddPair('project', Project.FileName)
          .AddPair('target', Project.ProjectOptions.TargetName)
          .AddPair('platform', Project.CurrentPlatform).AddPair('config', Project.CurrentConfiguration)
          .AddPair('debug_source_paths', ConfigureSourcePaths(Project)));
      ConfigureSourcePaths(Project).Free;
      Project.ProjectOptions.Values[sDebugger_RunParams] := P.GetValue<string>('arguments', '');
      if not TFile.Exists(Project.ProjectOptions.TargetName) then
        raise Exception.Create('Build the project first using compile/build; target not found: ' + Project.ProjectOptions.TargetName);
      if not Supports(BorlandIDEServices, IOTAEditorServices, Editors) or
        (Editors.TopView = nil) or not Supports(Editors.TopView, IOTAEditActions, EditActions) then
        raise Exception.Create('Open the project source editor before running');
      // The public CreateProcess method is a no-op without a project and can
      // AV in dbkdebugide290 with one. Use the IDE's supported Run command.
      FLaunchRequested := True;
      FRemoteLaunch := TargetPlatform = 'Linux64';
      FAttached := False;
      FLaunchTick := GetTickCount64;
      try
        EditActions.RunProgram;
      except
        FLaunchRequested := False;
        raise;
      end;
    end
    else
    begin
      I := P.GetValue<Integer>('process_id', 0);
      if I <= 0 then raise Exception.Create('Invalid process ID');
      if GetActiveProject = nil then
        raise Exception.Create('Prepare the matching project before attaching; this IDE has no active debugger project');
      if GetActiveProject.CurrentPlatform = 'Linux64' then
        raise Exception.Create('Linux64 Attach to Process is not supported by the Delphi debugger; use debug_launch through PAServer');
      ConfigureSourcePaths(GetActiveProject).Free;
      FAttached := True;
      FDetachOnReset := P.GetValue<Boolean>('detach_on_reset', True);
      FLaunchRequested := True;
      FRemoteLaunch := False;
      FLaunchTick := GetTickCount64;
      try
        FServices.AttachProcess(I, True, FDetachOnReset);
      except
        FLaunchRequested := False;
        FAttached := False;
        raise;
      end;
    end;
    Exit(TJSONObject.Create.AddPair('accepted', TJSONBool.Create(True)));
  end;
  if Method = 'debug/evaluationResult' then
  begin
    if (FEvaluation = nil) or (P.GetValue<Integer>('evaluation_id', 0) <> FEvalId) then
      raise Exception.Create('Evaluation result expired or unknown');
    Exit(FEvaluation.Clone as TJSONValue);
  end;
  if Method = 'debug/evaluate' then
  begin
    Thread := ThreadRequired(P.GetValue<LongWord>('thread_id', 0));
    if FPending then raise Exception.Create('Evaluation still pending');
    ClearEvalThread;
    FEvalThread := Thread;
    FEvalNotifierObject := TEvalNotifier.Create;
    FEvalNotifierObject.Owner := Self;
    FEvalNotifier := FEvalNotifierObject;
    FEvalNotifierIndex := Thread.AddNotifier(FEvalNotifier);
    Expr := P.GetValue<string>('expression', '');
    if (Expr = '') or (Length(Expr) > 8192) then raise Exception.Create('Invalid expression');
    Inc(FEvalId);
    FPending := True;
    FreeAndNil(FEvaluation);
    FEvaluation := TJSONObject.Create.AddPair('status', 'pending').AddPair('evaluation_id', TJSONNumber.Create(FEvalId));
    FillChar(Buffer, SizeOf(Buffer), 0);
    Address := 0;
    Size := 0;
    CanModify := False;
    EvalResult := Thread.Evaluate(Expr, @Buffer[0], Length(Buffer), CanModify,
      P.GetValue<Boolean>('allow_side_effects', False), nil, Address, Size, Value);
    if EvalResult in [erOK, erError] then
      EvaluationComplete(PChar(@Buffer[0]), Address, Size, CanModify, Ord(EvalResult))
    else if EvalResult = erBusy then
    begin
      FPending := False;
      FreeAndNil(FEvaluation);
      FEvaluation := TJSONObject.Create.AddPair('status', 'busy').AddPair('evaluation_id', TJSONNumber.Create(FEvalId));
    end;
    Exit(FEvaluation.Clone as TJSONValue);
  end;
  if Method = 'debug/stackTrace' then
  begin
    Thread := ThreadRequired(P.GetValue<LongWord>('thread_id', 0));
    StackState := Thread.StartCallStackAccess;
    if StackState <> csAccessible then
      raise Exception.Create('Call stack temporarily unavailable; let the IDE process events then retry');
    A := TJSONArray.Create;
    try
      Count := Thread.CallCount;
      MaxItems := P.GetValue<Integer>('max_frames', 40);
      if (MaxItems < 1) or (MaxItems > 200) then raise Exception.Create('max_frames must be 1..200');
      for I := 1 to Count do
      begin
        if I > MaxItems then Break;
        Thread.GetCallPos(I, FileName, Line);
        A.AddElement(TJSONObject.Create.AddPair('frame', TJSONNumber.Create(I))
          .AddPair('name', Thread.CallHeaders[I]).AddPair('file', FileName)
          .AddPair('line', TJSONNumber.Create(Line)));
      end;
      Result := TJSONObject.Create.AddPair('frames', A).AddPair('total_frames', TJSONNumber.Create(Count));
      A := nil;
    finally
      A.Free;
      Thread.EndCallStackAccess;
    end;
    Exit;
  end;
  if Method = 'debug/threads' then
  begin
    Proc := ProcessRequired(False);
    A := TJSONArray.Create;
    for I := 0 to Proc.ThreadCount - 1 do A.AddElement(JsonThread(Proc.Threads[I]));
    Exit(TJSONObject.Create.AddPair('threads', A));
  end;
  if Method = 'debug/pause' then
  begin
    Proc := ProcessRequired(False);
    if Proc.ProcessState <> psRunning then raise Exception.Create('Debuggee must be running');
    if Proc.GetProcessType in [optWin64, optWin64x] then Exit(PauseWin64(Proc));
    if Proc.GetProcessType = optWin32 then Exit(PauseWin32(Proc));
    if Proc.GetProcessType = optLinux64 then
    begin
      Proc.Pause;
      Exit(TJSONObject.Create.AddPair('accepted', TJSONBool.Create(True)).AddPair('method', 'linux_native'));
    end;
    raise Exception.Create('Pause is supported for Windows x86/x64 and Linux64 debuggees only');
  end
  else if (Method = 'debug/stop') or (Method = 'debug/detach') then
  begin
    Proc := ProcessRequired(False);
    ClearEvalThread;
    ClearPauseBreakpoint;
    ClearDataBreakpoints;
    if (Method = 'debug/detach') or (FAttached and FDetachOnReset) then Proc.Detach
    else Proc.Terminate;
  end
  else if (Method = 'debug/continue') or (Method = 'debug/stepOver') or
    (Method = 'debug/stepInto') or (Method = 'debug/stepOut') then
  begin
    Proc := ProcessRequired(True);
    if FPending then raise Exception.Create('Wait for pending evaluation before resuming');
    ClearEvalThread;
    ClearPauseBreakpoint;
    if Method = 'debug/continue' then Proc.Run(ormRun)
    else if Method = 'debug/stepOver' then Proc.Run(ormStmtStepOver)
    else if Method = 'debug/stepInto' then Proc.Run(ormStmtStepInto)
    else Proc.Run(ormRunUntilReturn);
  end
  else raise Exception.Create('Unknown method: ' + Method);
  Result := TJSONObject.Create.AddPair('accepted', TJSONBool.Create(True));
end;

procedure TDebugNotifier.ProcessCreated(const Process: IOTAProcess);
begin
  // OSProcessId and CurrentThread are not valid yet in this callback.
  if Owner <> nil then
  begin
    Owner.FLaunchRequested := False;
    Owner.Event('debug/created', TJSONObject.Create);
  end;
end;

procedure TDebugNotifier.ProcessDestroyed(const Process: IOTAProcess);
begin
  if Owner <> nil then
  begin
    Owner.FLaunchRequested := False;
    Owner.ClearEvalThread;
    Owner.ClearDataBreakpoints;
    // ToolsAPI does not supply an exit code here. Do not fabricate success.
    Owner.Event('debug/exited', TJSONObject.Create);
  end;
end;

procedure TDebugNotifier.ProcessStateChanged(const Process: IOTAProcess);
begin
  if Owner <> nil then
    Owner.Event('debug/stateChanged', TJSONObject.Create.AddPair('state', ProcessState(Process)));
end;

procedure TDebugNotifier.BreakpointAdded(const Breakpoint: IOTABreakpoint);
begin
end;
procedure TDebugNotifier.BreakpointDeleted(const Breakpoint: IOTABreakpoint);
begin
  if Owner <> nil then Owner.ForgetDataBreakpoint(Breakpoint);
end;
procedure TDebugNotifier.BreakpointChanged(const Breakpoint: IOTABreakpoint);
begin
end;
procedure TDebugNotifier.CurrentProcessChanged(const Process: IOTAProcess);
begin
end;
function TDebugNotifier.BeforeProgramLaunch(const Project: IOTAProject): Boolean;
begin
  Result := True;
end;
procedure TDebugNotifier.ProcessMemoryChanged;
begin
end;

procedure TEvalNotifier.ThreadNotify(Reason: TOTANotifyReason);
begin
end;
procedure TEvalNotifier.EvaluateComplete(const ExprStr, ResultStr: string;
  CanModify: Boolean; ResultAddress, ResultSize: LongWord; ReturnCode: Integer);
begin
  if Owner <> nil then Owner.EvaluationComplete(ResultStr, ResultAddress, ResultSize, CanModify, ReturnCode);
end;
procedure TEvalNotifier.EvaluateComplete(const ExprStr, ResultStr: string;
  CanModify: Boolean; ResultAddress: TOTAAddress; ResultSize: LongWord; ReturnCode: Integer);
begin
  if Owner <> nil then Owner.EvaluationComplete(ResultStr, ResultAddress, ResultSize, CanModify, ReturnCode);
end;
procedure TEvalNotifier.ModifyComplete(const ExprStr, ResultStr: string; ReturnCode: Integer);
begin
end;

procedure Register;
begin
  if Bridge = nil then Bridge := TDebuggerBridge.Create;
end;

initialization
finalization
  FreeAndNil(Bridge);

end.
