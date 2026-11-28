program ELGui;
uses
  System.SysUtils, System.Classes, Vcl.Forms, Vcl.StdCtrls, Vcl.ExtCtrls,
  EBase,
  Autopilot.Bridge.Vcl;
type
  TProbeForm = class(TForm)
  private
    FTimer: TTimer;
    procedure Arm(Sender: TObject);
    procedure FailOutsideBridge(Sender: TObject);
  public
    constructor Create(AOwner: TComponent); override;
  end;
constructor TProbeForm.Create(AOwner: TComponent);
var Button: TButton;
begin
  inherited CreateNew(AOwner);
  Name := 'ELGuiForm';
  Caption := 'Delphi MCP EurekaLog GUI test';
  FTimer := TTimer.Create(Self);
  FTimer.Enabled := False;
  FTimer.Interval := 100;
  FTimer.OnTimer := FailOutsideBridge;
  Button := TButton.Create(Self);
  Button.Name := 'btnTrigger';
  Button.Caption := 'Trigger test exception';
  Button.Parent := Self;
  Button.SetBounds(20, 20, 200, 30);
  Button.OnClick := Arm;
end;
procedure TProbeForm.Arm(Sender: TObject);
begin
  FTimer.Enabled := True;
end;
procedure TProbeForm.FailOutsideBridge(Sender: TObject);
begin
  FTimer.Enabled := False;
  raise Exception.Create('MCP EUREKA GUI SENTINEL');
end;
var Main: TProbeForm;
begin
  Application.Initialize;
  Application.CreateForm(TProbeForm, Main);
  StartBridge;
  Application.Run;
  Main.Free;
end.
