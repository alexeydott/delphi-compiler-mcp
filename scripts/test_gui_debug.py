"""Real VCL + Autopilot + IDE pause/resume acceptance in its own disposable IDE."""

import argparse
import asyncio
import json
import subprocess
import sys
import uuid
from pathlib import Path
from xml.sax.saxutils import escape

from mcp.server.fastmcp.exceptions import ToolError

from delphi_mcp_server.server import DelphiMCPServer
from delphi_mcp_server.toolchain import installed_configuration


async def main(args):
    if args.bridge_source is None:
        configured = (
            installed_configuration()
            .get("components", {})
            .get("autopilot", {})
            .get("bridge_source")
        )
        if not configured:
            raise ValueError(
                "Provide --bridge-source or run the installer to record Autopilot paths"
            )
        args.bridge_source = Path(configured)
    repo = Path(__file__).resolve().parents[1]
    folder = repo / "tests/artifacts/gui-debug" / uuid.uuid4().hex[:12]
    folder.mkdir(parents=True)
    source = folder / "GuiPause.dpr"
    source.write_text(
        """program GuiPause;
uses Vcl.Forms, Autopilot.Bridge.Vcl;
var MainForm: TForm;
begin
  Application.Initialize;
  Application.CreateForm(TForm, MainForm);
  MainForm.Name := 'PauseForm';
  MainForm.Caption := 'Pause ready';
  Autopilot.Bridge.Vcl.StartBridge;
  try Application.Run;
  finally Autopilot.Bridge.Vcl.StopBridge; end;
end.
""",
        encoding="utf-8",
    )
    project = source.with_suffix(".dproj")
    text = (
        (repo / "tests/fixtures/DebugTarget.dproj")
        .read_text(encoding="utf-8-sig")
        .replace("DebugTarget", "GuiPause")
    )
    text = text.replace(
        "<FrameworkType>None</FrameworkType>", "<FrameworkType>VCL</FrameworkType>"
    )
    text = text.replace("<AppType>Console</AppType>", "<AppType>Application</AppType>")
    text = text.replace(
        "<DCC_Namespace>",
        "<DCC_Define>AUTOPILOT</DCC_Define><DCC_UnitSearchPath>"
        + escape(str(args.bridge_source.resolve()))
        + "</DCC_UnitSearchPath><DCC_Namespace>",
    )
    project.write_text(text, encoding="utf-8")
    launched = subprocess.run(
        [sys.executable, str(repo / "scripts/start_test_ide.py")],
        cwd=repo,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert launched.returncode == 0, launched.stderr
    ide = json.loads(launched.stdout)
    server = DelphiMCPServer(bridge_dir=Path(ide["bridge_dir"]))
    rows = []

    async def call(name, **arguments):
        _, result = await server.mcp.call_tool(name, arguments)
        return result

    async def wait_state(expected):
        for _ in range(150):
            status = await call("debug_status")
            if status["state"] == expected:
                return status
            await asyncio.sleep(0.1)
        raise AssertionError(status)

    try:
        await call("debug_connect", ide_pid=ide["pid"])
        for platform in ("Win32", "Win64"):
            built = await call("compile", project=str(project), platform=platform)
            assert built["success"], built
            await call("debug_prepare_project", project=str(project), platform=platform)
            await call("debug_launch", project=str(project), platform=platform)
            running = await wait_state("running")
            pid = running["process_id"]
            for _ in range(100):
                result = await call("gui_call", tool="attach", arguments={"pid": pid})
                if result["response"].get("count") == 1:
                    break
                await asyncio.sleep(0.1)
            else:
                raise AssertionError("VCL bridge did not announce its owned PID")
            for _ in range(2):
                value = await call(
                    "gui_call",
                    tool="get_text",
                    arguments={"pid": pid, "path": "PauseForm"},
                )
                assert (
                    value["success"]
                    and value["response"]["result"]["text"] == "Pause ready"
                ), value
                pause = await call("debug_pause")
                assert pause["accepted"], pause
                stopped = await wait_state("stopped")
                assert not stopped["pause_pending"], stopped
                try:
                    await call(
                        "gui_call",
                        tool="get_text",
                        arguments={"pid": pid, "path": "PauseForm"},
                    )
                except ToolError as error:
                    assert "Continue before GUI operations" in str(error), error
                else:
                    raise AssertionError(
                        "GUI requests must be rejected while debuggee is stopped"
                    )
                await call("debug_continue")
                await wait_state("running")
            value = await call(
                "gui_call", tool="get_text", arguments={"pid": pid, "path": "PauseForm"}
            )
            assert (
                value["success"]
                and value["response"]["result"]["text"] == "Pause ready"
            ), value
            await call("debug_stop")
            await wait_state("no_process")
            rows.append(
                {
                    "platform": platform,
                    "passed": True,
                    "pause_cycles": 2,
                    "gui_recovered": True,
                }
            )
        output = {"success": True, "scenarios": rows, "ide_pid": ide["pid"]}
        (repo / "tests/artifacts/gui-debug-results.json").write_text(
            json.dumps(output, indent=2), encoding="utf-8"
        )
        print(json.dumps(output))
    finally:
        try:
            status = (
                await call("debug_status")
                if server.debugger.ide_pid == ide["pid"]
                else {"state": "no_process"}
            )
            if status["state"] not in ("no_process", "terminated"):
                await call("debug_stop")
                await wait_state("no_process")
            await server.debugger.close()
            await call(
                "gui_call",
                tool="click",
                arguments={
                    "pid": ide["pid"],
                    "path": "AppBuilder.FileExitItem",
                    "mode": "message",
                },
            )
            await asyncio.sleep(0.2)
            tree = await call(
                "gui_call",
                tool="list_tree",
                arguments={"pid": ide["pid"], "formsonly": True},
            )
            forms = tree["response"].get("result", {}).get("components", [])
            if any(form.get("class") == "TMessageForm" for form in forms):
                message = await call(
                    "gui_call",
                    tool="get_text",
                    arguments={"pid": ide["pid"], "path": ".Message"},
                )
                assert "GuiPause" in message["response"]["result"]["text"], message
                await call(
                    "gui_call",
                    tool="click",
                    arguments={"pid": ide["pid"], "path": ".No", "mode": "message"},
                )
        finally:
            await server.gui.close()
            await server.debugger.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--bridge-source",
        type=Path,
        default=None,
    )
    asyncio.run(main(parser.parse_args()))
