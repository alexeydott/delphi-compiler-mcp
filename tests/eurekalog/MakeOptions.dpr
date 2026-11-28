program MakeOptions;
{$APPTYPE CONSOLE}
uses System.SysUtils, EClasses, ETypes;
type
  TTestOptions = class(TEurekaModuleOptions)
  public
    procedure Configure(const Kind, ReportFile: string);
  end;
procedure TTestOptions.Configure(const Kind, ReportFile: string);
begin
  SetToDefaultOptions;
  _ActivateEurekaLog := True;
  _InjectCode := True;
  _InjectInfo := True;
  _InjectOptions := True;
  _Debug := True;
  _DebugMap := True;
  _DeleteServiceFiles := False;
  _StripDebugInfo := False;
  _AppTypeVCL := Kind = 'gui';
  _AppTypeConsole := Kind = 'console';
  _AppTypeService := Kind = 'service';
  _AppTypeDLL := Kind = 'dll';
  ExceptionDialogType := edtNone;
  SaveLogFile := True;
  OutputPath := ReportFile;
  SenderClasses := '';
  sndShowSendDialog := False;
  sndShowFailureMsg := False;
  sndShowSuccessMsg := False;
  sndShowSuccessBugClosedOnlyMsg := False;
end;
var Options: TTestOptions;
begin
  if ParamCount <> 3 then Halt(2);
  Options := TTestOptions.Create(ParamStr(0));
  try
    Options.Configure(ParamStr(1), ExpandFileName(ParamStr(3)));
    Options.SaveToFile(ParamStr(2));
  finally Options.Free; end;
end.
