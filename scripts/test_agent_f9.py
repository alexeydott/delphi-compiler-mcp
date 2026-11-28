"""Installed packages + persisted Debug settings + autonomous ordinary F9.

Uses only generic generated fixtures and an owned cloned IDE registry profile.
No external compile, debug_launch, application source rewriting or manual login.
"""

import asyncio
import json
import os
import subprocess
import uuid
import winreg
from pathlib import Path

from delphi_mcp_server.server import DelphiMCPServer
from delphi_mcp_server.toolchain import Toolchain, installed_configuration
from prepare_agent_project import prepare
from start_test_ide import copy_key


SOURCE = """unit AgentWindowUnit;
interface
uses System.Classes, System.SysUtils, Vcl.Forms, Vcl.StdCtrls;
type
  TAgentWindow = class(TForm)
  public
    FCount: Integer;
    AdvanceButton: TButton;
    StatusLabel: TLabel;
    constructor Create(AOwner: TComponent); override;
    procedure Advance(Sender: TObject);
  end;
var AgentWindow: TAgentWindow;
implementation
constructor TAgentWindow.Create(AOwner: TComponent);
begin
  inherited CreateNew(AOwner);
  Name := 'AgentWindow'; Caption := 'Agent F9 fixture'; FCount := 41;
  StatusLabel := TLabel.Create(Self); StatusLabel.Name := 'StatusLabel';
  StatusLabel.Parent := Self; StatusLabel.Caption := '41';
  AdvanceButton := TButton.Create(Self); AdvanceButton.Name := 'AdvanceButton';
  AdvanceButton.Parent := Self; AdvanceButton.Top := 40;
  AdvanceButton.Caption := 'Advance'; AdvanceButton.OnClick := Advance;
end;
procedure TAgentWindow.Advance(Sender: TObject);
begin
  Inc(FCount); // AGENT_STOP
  StatusLabel.Caption := IntToStr(FCount);
end;
end.
"""

DPR = """program AgentF9;
uses Winapi.Windows, Vcl.Forms,
{$IFDEF AUTOPILOT} Autopilot.Bridge.Vcl, {$ENDIF}
AgentWindowUnit in 'AgentWindowUnit.pas';
begin
  Application.Initialize;
{$IFDEF AUTOPILOT}
  Autopilot.Bridge.Vcl.StartBridge;
  try
{$ENDIF}
    MessageBox(0, 'Agent startup dialog', 'Agent startup dialog', MB_OK);
    Application.CreateForm(TAgentWindow, AgentWindow);
    Application.Run;
{$IFDEF AUTOPILOT}
  finally Autopilot.Bridge.Vcl.StopBridge; end;
{$ENDIF}
end.
"""


async def main():
    root = Path(__file__).resolve().parents[1]
    profile = installed_configuration()
    toolchain = Toolchain()
    pilot = profile.get("components", {}).get("ide_autopilot", {})
    if pilot.get("status") != "installed":
        raise ValueError("Run the full installer with the Autopilot IDE bridge before this test")
    assert Path(pilot["delphi_root"]) == toolchain.root
    pilot_package = Path(pilot["package"])
    key_name = r"Software\Embarcadero\BDS\23.0\Known Packages"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_name) as key:
        debugger_packages = []
        index = 0
        while True:
            try:
                name, _, _ = winreg.EnumValue(key, index)
            except OSError:
                break
            if Path(name).name.casefold() == "delphimcpdebugger.bpl":
                debugger_packages.append(Path(name))
            index += 1
    assert len(debugger_packages) == 1
    debugger_package = debugger_packages[0]
    token = uuid.uuid4().hex[:12]
    folder = root / "tests/artifacts/agent-f9" / token
    folder.mkdir(parents=True)
    project = folder / "AgentF9.dproj"
    text = (root / "tests/fixtures/DebugTarget.dproj").read_text(encoding="utf-8-sig")
    project.write_text(text.replace("DebugTarget", "AgentF9").replace(
        "<FrameworkType>None</FrameworkType>", "<FrameworkType>VCL</FrameworkType>"
    ).replace("<AppType>Console</AppType>", "<AppType>Application</AppType>"), encoding="utf-8")
    source = folder / "AgentWindowUnit.pas"
    source.write_text(SOURCE, encoding="utf-8")
    project.with_suffix(".dpr").write_text(DPR, encoding="utf-8")
    prepare(project, profile["components"]["autopilot"]["bridge_source"], apply=True, isolate_dcus=True)
    line = next(i for i, s in enumerate(SOURCE.splitlines(), 1) if "AGENT_STOP" in s)
    registry_name = "DelphiMcpAgent" + token
    registry = "Software\\Embarcadero\\" + registry_name + "\\23.0"
    copy_key(r"Software\Embarcadero\BDS\23.0", registry)
    for sub in ("Known Packages", "Experts"):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, registry + "\\" + sub) as key:
            remove = []
            index = 0
            while True:
                try:
                    name, value, _ = winreg.EnumValue(key, index)
                except OSError:
                    break
                path = Path(str(name if sub == "Known Packages" else value).replace("$(BDS)", str(toolchain.root)))
                if not path.resolve().is_relative_to(toolchain.root):
                    remove.append(name)
                index += 1
            for name in remove:
                winreg.DeleteValue(key, name)
            if sub == "Known Packages":
                for package in (debugger_package, pilot_package):
                    winreg.SetValueEx(key, str(package), 0, winreg.REG_SZ, "Owned agent F9 test")
    env = toolchain.environment()
    discovery = folder / "bridges"
    env["DELPHI_MCP_BRIDGE_DIR"] = str(discovery)
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    ide = subprocess.Popen([str(toolchain.root / "bin/bds.exe"), "-pDelphi", "-r" + registry_name, "-np", "-ns"], env=env, startupinfo=startup)
    server = DelphiMCPServer(bridge_dir=discovery)
    evidence = []
    rows = []

    async def call(name, **arguments):
        result = (await server.mcp.call_tool(name, arguments))[1]
        evidence.append({"tool": name, "arguments": arguments, "result": result})
        return result

    async def gui(tool, **arguments):
        result = await call("gui_call", tool=tool, arguments=arguments)
        assert result["success"], result
        response = result["response"]
        if "ok" in response:
            assert response["ok"], result
            response = response["result"]
        if tool == "wait_for":
            assert response["matched"], result
        return response

    async def state(expected):
        for _ in range(300):
            result = await call("debug_status")
            if result["state"] == expected:
                return result
            await asyncio.sleep(0.1)
        raise AssertionError(result)

    try:
        for _ in range(300):
            try:
                await server.debugger.connect(ide.pid)
                break
            except Exception:
                assert ide.poll() is None, "Owned IDE exited during startup"
                await asyncio.sleep(0.2)
        else:
            raise AssertionError("Installed debugger did not start")
        # Read actual loaded paths, not merely registry entries/build results.
        command = f"@((Get-Process -Id {ide.pid}).Modules | Where-Object {{ $_.ModuleName -like 'Autopilot.IdeBridge*.bpl' -or $_.ModuleName -eq 'DelphiMcpDebugger.bpl' }} | Select-Object -ExpandProperty FileName) | ConvertTo-Json -Compress"
        shell = Path(os.environ["WINDIR"]) / "SysWOW64/WindowsPowerShell/v1.0/powershell.exe"
        loaded = subprocess.run([str(shell), "-NoProfile", "-Command", command], capture_output=True, check=True)
        modules = json.loads(loaded.stdout.decode("utf-8-sig"))
        assert {p.casefold() for p in modules} == {str(debugger_package).casefold(), str(pilot_package).casefold()}, modules
        active = await gui("call_method", pid=ide.pid, name="ide.activeProject")
        assert active["result"]["fileName"] is None, active
        opened = await gui("call_method", pid=ide.pid, name="ide.openProject", args={"fileName": str(project)})
        assert opened["result"]["opened"] and Path(opened["result"]["activeProject"]["fileName"]) == project, opened
        for platform in ("Win32", "Win64"):
            await call("debug_prepare_project", project=str(project), platform=platform)
            await call("debug_set_breakpoint", file=str(source), line=line)
            f9 = await call("gui_call", tool="send_keys", arguments={"pid": ide.pid, "path": "EditWindow_0", "keys": "F9"})
            if not f9["success"]:
                assert f9["response"]["error"]["data"]["started"], f9
            running = await state("running")
            pid = running["process_id"]
            for _ in range(100):
                attached = await gui("attach", pid=pid)
                if attached["count"] == 1:
                    break
                await asyncio.sleep(0.1)
            else:
                raise AssertionError("F9 target lacks an active application bridge")
            dialogs = await gui("dismiss_dialog", pid=pid, waitms=3000)
            assert any(d["caption"] == "Agent startup dialog" for d in dialogs["dialogs"]), dialogs
            startup_dialog = next(d for d in dialogs["dialogs"] if d["caption"] == "Agent startup dialog")
            assert len(startup_dialog["buttons"]) == 1, startup_dialog
            button = startup_dialog["buttons"][0]
            dismissed = await gui("dismiss_dialog", pid=pid, hwnd=startup_dialog["hwnd"], button=str(button["id"]) if button["id"] else button["caption"])
            assert dismissed["clicked"], dismissed
            await gui("wait_for", pid=pid, path="AgentWindow.StatusLabel", expectedtext="41", timeoutms=10000)
            await gui("click", pid=pid, path="AgentWindow.AdvanceButton", mode="message")
            stopped = await call("debug_wait_for_stop", timeout=20)
            assert stopped["state"] == "stopped" and stopped["thread"]["line"] == line, stopped
            before = await call("debug_evaluate", expression="FCount")
            assert before["success"] and before["value"] == "41", before
            await call("debug_step_over")
            await call("debug_wait_for_stop", timeout=20)
            after = await call("debug_evaluate", expression="FCount")
            assert after["success"] and after["value"] == "42", after
            await call("debug_remove_breakpoint", file=str(source), line=line)
            await call("debug_continue")
            await state("running")
            await gui("wait_for", pid=pid, path="AgentWindow.StatusLabel", expectedtext="42", timeoutms=10000)
            await gui("send_keys", pid=pid, path="AgentWindow", keys="Alt+F4")
            await state("no_process")
            rows.append({"platform": platform, "startup_dialog_automated": True, "f9": True, "field_before": 41, "field_after": 42, "gui_value": "42", "passed": True})
        report = {"success": True, "ide_pid": ide.pid, "loaded_packages": modules, "scenarios": rows, "calls": evidence}
        (root / "tests/artifacts/agent-f9-results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps({"success": True, "scenarios": rows}))
    finally:
        try:
            if server.debugger.ide_pid == ide.pid:
                current = await call("debug_status")
                if current["state"] not in ("no_process", "terminated"):
                    await call("debug_stop")
        finally:
            await server.gui.close()
            await server.debugger.close()
            if ide.poll() is None:
                ide.terminate()  # Only this script's cloned, disposable IDE.
                ide.wait(timeout=15)


if __name__ == "__main__":
    asyncio.run(main())
