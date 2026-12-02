unit Mcp.LinuxDebug;

interface

uses System.JSON, ToolsAPI;

function PrepareLinuxProject(const Project: IOTAProject; Params: TJSONObject;
  ForLaunch: Boolean): TJSONObject;

implementation

uses Winapi.Windows, System.SysUtils, System.Classes, System.IOUtils,
  PlatformAPI, DCCStrs;

type
  // Suppress the vendor retry dialog and bound connection attempts. Credentials
  // stay in the IDE's existing profile and never enter JSON or command lines.
  TConnectionCheck = class(TInterfacedObject, IOTAConnectionCallback)
  private
    FStarted: UInt64;
  public
    constructor Create;
    function Retry: Boolean;
    function Abort: Boolean;
  end;

constructor TConnectionCheck.Create;
begin
  inherited;
  FStarted := GetTickCount64;
end;

function TConnectionCheck.Retry: Boolean;
begin
  Result := False;
end;

function TConnectionCheck.Abort: Boolean;
begin
  Result := GetTickCount64 - FStarted >= 5000;
end;

procedure CheckLinuxExecutable(const FileName: string);
var Stream: TFileStream; Header: array[0..63] of Byte; Entry: UInt64;
begin
  Stream := TFileStream.Create(FileName, fmOpenRead or fmShareDenyWrite);
  try
    if Stream.Read(Header, SizeOf(Header)) <> SizeOf(Header) then
      raise Exception.Create('Linux target is not a complete ELF64 executable; rebuild Linux64');
    Move(Header[24], Entry, SizeOf(Entry));
    if (Header[0] <> $7F) or (Header[1] <> Ord('E')) or (Header[2] <> Ord('L')) or
      (Header[3] <> Ord('F')) or (Header[4] <> 2) or (Header[5] <> 1) or
      (Header[18] <> 62) or (Header[19] <> 0) or
      not (Header[16] in [2, 3]) or (Header[17] <> 0) or (Entry = 0) then
      raise Exception.Create('Linux launch requires an x86-64 ELF application, not a PE file or a shared library; debug libraries through a host application');
  finally
    Stream.Free;
  end;
end;

function PrepareLinuxProject(const Project: IOTAProject; Params: TJSONObject;
  ForLaunch: Boolean): TJSONObject;
var Platforms: IOTAProjectPlatforms; PlatformServices: IOTAPlatformServices;
  Profiles: IOTARemoteProfileServices; SDKs: IOTAPlatformSDKServices;
  Profile: IOTARemoteProfile; SDK, SDKCandidate: IOTAPlatformSDK;
  Configurations: IOTAProjectOptionsConfigurations;
  Services: IOTAServices;
  Issues, ProfileNames, SDKNames: TJSONArray; Connection: TJSONObject;
  ProfileName, SDKName, Config, ErrorMessage, SDKRoot: string;
  Available, Enabled, Supported, ConfigFound, Connected: Boolean;
  WasModified: Boolean; I: Integer;
begin
  Config := Params.GetValue<string>('config', 'Debug');
  if not Supports(Project.ProjectOptions, IOTAProjectOptionsConfigurations, Configurations) then
    raise Exception.Create('Project configuration services unavailable');
  ConfigFound := False;
  for I := 0 to Configurations.ConfigurationCount - 1 do
    if Configurations.Configurations[I].Name = Config then ConfigFound := True;
  if not ConfigFound or SameText(Config, 'Base') or SameText(Config, 'Release') then
    raise Exception.Create('Linux debugging requires an existing Debug/test configuration, not Base or Release');
  if not Supports(Project, IOTAProjectPlatforms, Platforms) or
    not Supports(BorlandIDEServices, IOTAPlatformServices, PlatformServices) or
    not Supports(BorlandIDEServices, IOTARemoteProfileServices, Profiles) or
    not Supports(BorlandIDEServices, IOTAPlatformSDKServices, SDKs) then
    raise Exception.Create('Linux platform/profile/SDK services unavailable in this IDE');

  // Validate explicit selections before modifying any project property.
  ProfileName := Params.GetValue<string>('remote_profile', '');
  if ProfileName = '' then ProfileName := Platforms.Profile[cLinux64Platform];
  if ProfileName <> '' then Profile := Profiles.GetProfile(ProfileName)
  else Profile := Profiles.GetDefaultForPlatform(cLinux64Platform);
  if Params.GetValue('remote_profile') <> nil then
    if (Profile = nil) or (Profile.PlatformName <> cLinux64Platform) then
      raise Exception.Create('Selected remote_profile is not an existing Linux64 profile');
  SDKName := Params.GetValue<string>('sdk_name', '');
  if SDKName = '' then SDKName := Platforms.PlatformSDK[cLinux64Platform];
  if SDKName <> '' then SDK := SDKs.GetPlatformSDK(SDKName)
  else SDK := SDKs.GetDefaultForPlatform(cLinux64Platform);
  if Params.GetValue('sdk_name') <> nil then
    if (SDK = nil) or (SDK.PlatformName <> cLinux64Platform) then
      raise Exception.Create('Selected sdk_name is not an existing Linux64 SDK');

  Result := TJSONObject.Create;
  try
    Issues := TJSONArray.Create; Result.AddPair('issues', Issues);
    ProfileNames := TJSONArray.Create; Result.AddPair('available_profiles', ProfileNames);
    SDKNames := TJSONArray.Create; Result.AddPair('available_sdks', SDKNames);
    for I := 0 to Profiles.GetProfileCount(cLinux64Platform) - 1 do
      ProfileNames.Add(Profiles.GetProfile(cLinux64Platform, I).Name);
    for I := 0 to SDKs.GetPlatformSDKCount(cLinux64Platform) - 1 do
    begin
      SDKCandidate := SDKs.GetPlatformSDK(cLinux64Platform, I);
      SDKNames.Add(SDKCandidate.Name);
    end;
    Available := PlatformServices.PlatformAvailable(cLinux64Platform, Project.Personality);
    Supported := Platforms.Supported[cLinux64Platform];
    Enabled := Platforms.Enabled[cLinux64Platform];
    if not Available then Issues.Add('linux_platform_unavailable');
    if not Supported then Issues.Add('linux_platform_not_supported_by_project');
    if Available and Supported and not Enabled and Params.GetValue<Boolean>('add_platform', False) then
    begin
      Platforms.AddPlatform(cLinux64Platform);
      Enabled := Platforms.Enabled[cLinux64Platform];
    end;
    if not Enabled then Issues.Add('linux_platform_not_enabled_use_add_platform');
    Result.AddPair('platform_available', TJSONBool.Create(Available))
      .AddPair('project_supported', TJSONBool.Create(Supported))
      .AddPair('project_enabled', TJSONBool.Create(Enabled));
    if (Profile = nil) or (Profile.PlatformName <> cLinux64Platform) then
      Issues.Add('linux_connection_profile_missing')
    else
      Result.AddPair('remote_profile', TJSONObject.Create.AddPair('name', Profile.Name)
        .AddPair('host', Profile.HostName).AddPair('port', TJSONNumber.Create(Profile.PortNumber)));
    if (SDK = nil) or (SDK.PlatformName <> cLinux64Platform) then Issues.Add('linux_sdk_missing')
    else
    begin
      SDKRoot := SDK.SystemRoot;
      if Supports(BorlandIDEServices, IOTAServices, Services) then
        SDKRoot := Services.ExpandRootMacro(SDKRoot);
      Result.AddPair('sdk', TJSONObject.Create.AddPair('name', SDK.Name)
        .AddPair('version', SDK.Version).AddPair('system_root', SDKRoot)
        .AddPair('configured_system_root', SDK.SystemRoot));
      if (SDKRoot = '') or (Pos('$(', SDKRoot) > 0) or not TDirectory.Exists(SDKRoot) then
        Issues.Add('linux_sdk_cache_missing_import_sdk');
    end;
    if (Profile <> nil) and (SDK <> nil) then
      Result.AddPair('msbuild_properties', TJSONObject.Create.AddPair('Profile', Profile.Name)
        .AddPair('PlatformSDK', SDK.Name));
    if Available and Supported and Enabled then
    begin
      Project.CurrentPlatform := cLinux64Platform;
      Project.CurrentConfiguration := Config;
      if Params.GetValue('remote_profile') <> nil then Platforms.Profile[cLinux64Platform] := Profile.Name;
      if Params.GetValue('sdk_name') <> nil then Platforms.PlatformSDK[cLinux64Platform] := SDK.Name;
      WasModified := Project.ProjectOptions.ModifiedState;
      try
        Project.ProjectOptions.Values[sDebugInformation] := '2';
        Project.ProjectOptions.Values[sLocalDebugSymbols] := True;
        Project.ProjectOptions.Values[sDebugInfoInExe] := True;
        Project.ProjectOptions.Values[sOptimize] := False;
        Project.ProjectOptions.Values[sGenerateStackFrames] := True;
      finally
        Project.ProjectOptions.ModifiedState := WasModified;
      end;
    end;
    Connection := TJSONObject.Create.AddPair('tested', TJSONBool.Create(False));
    Result.AddPair('connection', Connection);
    if ForLaunch and (Issues.Count = 0) then
    begin
      if not TFile.Exists(Project.ProjectOptions.TargetName) then
        raise Exception.Create('Build Linux64 first; target not found: ' + Project.ProjectOptions.TargetName);
      CheckLinuxExecutable(Project.ProjectOptions.TargetName);
    end;
    if (Issues.Count = 0) and (ForLaunch or Params.GetValue<Boolean>('test_connection', False)) then
    begin
      Connected := Profiles.TestConnection(Profile, ErrorMessage, TConnectionCheck.Create);
      Connection.RemovePair('tested').Free;
      Connection.AddPair('tested', TJSONBool.Create(True)).AddPair('success', TJSONBool.Create(Connected));
      // Vendor errors can contain sensitive connection details. Return a stable
      // diagnostic; inspect the IDE/PAServer privately for transport details.
      if not Connected then Issues.Add('paserver_connection_failed');
    end;
    Result.AddPair('ready', TJSONBool.Create(Issues.Count = 0));
    if ForLaunch and (Issues.Count <> 0) then
      raise Exception.Create('Linux64 prerequisites failed; inspect debug_prepare_project linux.issues before launch');
  except
    Result.Free;
    raise;
  end;
end;

end.
