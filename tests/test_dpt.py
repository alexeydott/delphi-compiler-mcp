"""Compiled DCU/PE contracts and isolated real DPT/FitNesse lint acceptance."""

import hashlib
import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from delphi_mcp_server import dpt
from delphi_mcp_server.dpt import DptTools
from delphi_mcp_server.server import DelphiMCPServer
from delphi_mcp_server.toolchain import Toolchain, installed_configuration


async def call(server, tool_name, **args):
    return (await server.mcp.call_tool(tool_name, args))[1]


async def test_real_compiled_artifact_analysis_index_and_project_configs(tmp_path):
    server = DelphiMCPServer()
    info = await call(server, "dpt_info")
    assert info["available"] and "DcuIndex" in info["help"]
    link_source = Path(__file__).resolve().parent / "fixtures/lsp/MathUnit.pas"
    assert (await call(server, "dpt_make_url", file=str(link_source), line=2))[
        "url"
    ].startswith("dpt://openunit/")
    (tmp_path / "SecondUnit.pas").write_text(
        "unit SecondUnit; interface function SecondValue: Integer; implementation function SecondValue: Integer; begin Result:=42 end; end."
    )
    (tmp_path / "FirstUnit.pas").write_text(
        "unit FirstUnit; interface uses SecondUnit; function UnitValue: Integer; implementation function UnitValue: Integer; begin Result:=SecondValue end; end."
    )
    source = tmp_path / "Probe.dpr"
    source.write_text(
        "program Probe; {$APPTYPE CONSOLE} uses FirstUnit; begin Writeln(UnitValue) end."
    )
    builds = []
    for platform in ("Win32", "Win64"):
        built = await call(
            server, "compile", project=str(source), platform=platform, map_file=True
        )
        assert built["success"], built
        output = Path(built["output_dir"])
        builds.append(output)
        result = (
            await call(server, "dpt_analyze_dcu", file=str(output / "FirstUnit.dcu"))
        )["analysis"]
        assert result["isDcu"] and result["header"]["platform"] == platform
        assert result["header"]["unit"] == "FirstUnit"
        assert "SecondUnit" in json.dumps(result)
        binary = (
            await call(server, "dpt_analyze_executable", file=str(output / "Probe.exe"))
        )["analysis"]
        assert (
            binary["header"]["platform"] == platform
            and binary["detection"]["method"] == "map"
        )
        assert {"FirstUnit", "SecondUnit"} <= {u["name"] for u in binary["units"]}
    first, second = (str(folder / "FirstUnit.dcu") for folder in builds)
    assert not (await call(server, "dpt_diff_dcu", first=first, second=first))[
        "different"
    ]
    assert (await call(server, "dpt_diff_dcu", first=first, second=second))["different"]
    indexed = await call(server, "dpt_index_dcus", directories=[str(p) for p in builds])
    index = indexed["index_file"]
    assert not Path(index).is_relative_to(tmp_path)
    recursive = await call(
        server, "dpt_index_dcus", directories=[str(tmp_path)], recursive=True
    )
    assert (
        await call(
            server,
            "dpt_query_dcus",
            index_file=recursive["index_file"],
            operation="unit",
            name="FirstUnit",
        )
    )["matches"]
    for operation, name, expected in [
        ("unit", "FirstUnit", "FirstUnit"),
        ("imports_of", "FirstUnit", "SecondUnit"),
        ("imported_by", "SecondUnit", "FirstUnit"),
        ("defined_in", "UnitValue", "FirstUnit"),
    ]:
        matches = (
            await call(
                server,
                "dpt_query_dcus",
                index_file=index,
                operation=operation,
                name=name,
            )
        )["matches"]
        assert expected in "\n".join(matches), (operation, matches)
    absent = await call(
        server,
        "dpt_query_dcus",
        index_file=index,
        operation="unit",
        name="MissingUnit_123",
    )
    assert absent["exit_code"] == 1 and absent["matches"] == []
    with_index = await call(
        server,
        "dpt_analyze_executable",
        file=str(builds[0] / "Probe.exe"),
        index_file=index,
        sort_by="Name",
    )
    assert with_index["analysis"]["header"]["isPE"]
    project = Path(__file__).parent / "fixtures/DebugTarget.dproj"
    before = project.read_bytes()
    config = await call(server, "dpt_project_info", project=str(project.resolve()))
    assert {"Base", "Debug", "Release"} <= set(config["configurations"])
    assert Path(config["output_file"]).name == "DebugTarget.exe"
    assert config["search_paths"] and project.read_bytes() == before


async def test_real_lint_positive_negative_and_source_preservation(tmp_path):
    server = DelphiMCPServer()
    component = installed_configuration()["components"]["dpt"]
    style = tmp_path / "TestStyle.pas"
    shutil.copy2(
        Path(component["source_root"]) / "Projects/DPT/Lint/TaifunUnitStyle.pas", style
    )
    style.with_suffix(".Linting.wiki").write_text(
        "|script|Dpt Lint Unit Context Fixture|${TargetFile}|\n|$Context=|get fixture|\n|push fixture|\n\n|script|Dpt Lint Fixture|\n|Set Context|$Context|\n|check|Unit Name Matches File Name|true|\n",
        encoding="utf-8",
    )
    for name, declaration, passed in [
        ("Good", "Good", True),
        ("Bad", "WrongName", False),
    ]:
        target = tmp_path / (name + ".pas")
        target.write_text(f"unit {declaration};\ninterface\nimplementation\nend.\n")
        before = target.read_bytes()
        result = await call(
            server, "dpt_lint", style_file=str(style), files=[str(target)]
        )
        assert result["passed"] is passed, result
        assert result["reports"] and all(Path(p).is_file() for p in result["reports"])
        assert target.read_bytes() == before


@pytest.mark.parametrize(
    "arguments",
    [
        {"directories": []},
        {"directories": ["."]},
        {"directories": ["missing"] * 17},
    ],
)
async def test_index_refuses_invalid_roots(arguments):
    with pytest.raises(ToolError):
        await call(DelphiMCPServer(), "dpt_index_dcus", **arguments)


async def test_invalid_inputs_and_missing_optional_installation(tmp_path, monkeypatch):
    server = DelphiMCPServer(dpt_exe=tmp_path / "missing.exe")
    assert not (await call(server, "dpt_info"))["available"]
    with pytest.raises(ValueError, match="not installed"):
        await server.dpt.run(["Help"])
    artifact = tmp_path / "One.dcu"
    artifact.touch()
    for path in ("One.dcu", str(tmp_path / "absent.dcu"), str(tmp_path / "Wrong.txt")):
        with pytest.raises(ValueError, match="artifact path"):
            DptTools.file(path, (".dcu",))
    for name, args in [
        ("dpt_analyze_executable", {"file": str(artifact), "sort_by": "injected"}),
        (
            "dpt_query_dcus",
            {"index_file": str(artifact), "operation": "wrong", "name": "A"},
        ),
        (
            "dpt_query_dcus",
            {"index_file": str(artifact), "operation": "unit", "name": ""},
        ),
        (
            "dpt_query_dcus",
            {"index_file": str(artifact), "operation": "unit", "name": "a" * 1025},
        ),
    ]:
        with pytest.raises(ToolError):
            await call(server, name, **args)
    server.dpt.executable = artifact
    for deadline in (0, 601):
        with pytest.raises(ValueError, match="timeout"):
            await server.dpt.run(["DcuAnalyze"], deadline)
    server.dpt.toolchain = SimpleNamespace(ide_version="unknown")
    with pytest.raises(ValueError, match="version selector"):
        await server.dpt.run(["DcuAnalyze"])


@pytest.mark.parametrize("returncode,root", [(1, ""), (0, "C:/foreign/Delphi")])
async def test_selected_ide_mismatch_refused_before_project_action(
    tmp_path, monkeypatch, returncode, root
):
    exe = tmp_path / "dpt.exe"
    exe.touch()
    bridge = DptTools(Toolchain(), exe)
    bridge.state = tmp_path / "state"
    execute = AsyncMock(return_value=(returncode, root))
    monkeypatch.setattr(dpt, "run_process", execute)
    with pytest.raises(ValueError, match="does not match"):
        await bridge.run(["DProjPrintConfigs", "Project.dproj"])
    execute.assert_awaited_once()
    cwd = execute.await_args.args[1]
    assert (cwd / ".DptAiWorkflow").is_file()


async def test_process_failure_timeout_invalid_json_and_query_error(
    tmp_path, monkeypatch
):
    exe = tmp_path / "dpt.exe"
    exe.touch()
    server = DelphiMCPServer(dpt_exe=exe)
    bridge = server.dpt
    bridge.state = tmp_path / "state"
    execute = AsyncMock(return_value=(2, "expected vendor failure"))
    monkeypatch.setattr(dpt, "run_process", execute)
    with pytest.raises(RuntimeError, match="exit code 2"):
        await bridge.run(["DcuAnalyze"])
    assert (
        next(bridge.state.rglob("output.txt")).read_text() == "expected vendor failure"
    )
    execute.side_effect = TimeoutError("expired deadline")
    with pytest.raises(TimeoutError, match="expired deadline"):
        await bridge.run(["DcuAnalyze"], timeout=0.1)
    assert execute.await_count == 2
    execute.side_effect = None
    execute.return_value = (0, "not JSON")
    with pytest.raises(RuntimeError, match="valid JSON"):
        await bridge.json(["DcuAnalyze"])
    index = tmp_path / "index.json"
    index.write_text("{}")
    execute.return_value = (1, "ERROR: unsupported index schema")
    with pytest.raises(ToolError, match="query failed"):
        await call(
            server,
            "dpt_query_dcus",
            index_file=str(index),
            operation="unit",
            name="UnitA",
        )


async def test_invalid_project_and_lint_preconditions(tmp_path):
    server = DelphiMCPServer()
    project = Path(__file__).resolve().parent / "fixtures/DebugTarget.dproj"
    for arguments in [{"platform": "Linux"}, {"config": ""}, {"config": "a" * 201}]:
        with pytest.raises(ToolError, match="configuration"):
            await call(server, "dpt_project_info", project=str(project), **arguments)
    with pytest.raises(ToolError, match="absent"):
        await call(
            server, "dpt_project_info", project=str(project), config="MissingConfig"
        )
    style = tmp_path / "Style.pas"
    style.touch()
    style.with_suffix(".Linting.wiki").touch()
    for files in ([], [str(style)] * 101):
        with pytest.raises(ToolError, match="1..100"):
            await call(server, "dpt_lint", style_file=str(style), files=files)
    server.dpt.lint_digest = None
    with pytest.raises(ToolError, match="loopback-adapted"):
        await call(server, "dpt_lint", style_file=str(style), files=[str(style)])
    server.dpt.lint_digest = "bad digest"
    server.dpt.executable = tmp_path / "missing.exe"
    with pytest.raises(ToolError, match="loopback-adapted"):
        await call(server, "dpt_lint", style_file=str(style), files=[str(style)])
    server.dpt.executable = style
    with pytest.raises(ToolError, match="loopback-adapted"):
        await call(server, "dpt_lint", style_file=str(style), files=[str(style)])
    server.dpt.lint_digest = hashlib.sha256(style.read_bytes()).hexdigest()
    server.dpt.fitnesse_home = tmp_path / "fitnesse"
    server.dpt.java_home = tmp_path / "java"
    for step in range(3):
        with pytest.raises(ToolError, match="Java 21"):
            await call(server, "dpt_lint", style_file=str(style), files=[str(style)])
        if step == 0:
            server.dpt.fitnesse_home.mkdir()
            (server.dpt.fitnesse_home / "fitnesse-standalone.jar").touch()
        elif step == 1:
            (server.dpt.fitnesse_home / "FitNesseRoot").mkdir()


@pytest.mark.parametrize(
    "case,message",
    [
        ("incomplete", "did not complete"),
        ("missing_xml", "no fresh XML"),
        ("missing_counts", "no assertions"),
        ("zero", "no assertions"),
        ("exception", "execution exceptions"),
        ("inconsistent", None),
    ],
)
async def test_fresh_lint_report_contracts(tmp_path, monkeypatch, case, message):
    server = DelphiMCPServer()
    bridge = server.dpt
    bridge.state = tmp_path / "state"
    exe = tmp_path / "dpt.exe"
    exe.write_bytes(b"controlled process boundary")
    bridge.executable = exe
    bridge.lint_digest = hashlib.sha256(exe.read_bytes()).hexdigest()
    bridge.fitnesse_home = tmp_path / "fitnesse"
    bridge.java_home = tmp_path / "java"
    (bridge.fitnesse_home / "FitNesseRoot").mkdir(parents=True)
    (bridge.fitnesse_home / "fitnesse-standalone.jar").touch()
    (bridge.java_home / "bin").mkdir(parents=True)
    (bridge.java_home / "bin/java.exe").touch()
    style = tmp_path / "Style.pas"
    style.touch()
    style.with_suffix(".Linting.wiki").touch()

    async def execute(arguments, cwd, env, timeout):
        if "PrintPath" in arguments:
            return 0, str(server.toolchain.root)
        folder = Path(
            next(
                a.split("=", 1)[1] for a in arguments if a.startswith("--fitnesse-dir=")
            )
        )
        assert env["JAVA_HOME"] == str(bridge.java_home)
        assert (cwd / ".DptAiWorkflow").is_file()
        if case == "incomplete":
            return 1, "Java failed before suite startup"
        if case != "missing_xml":
            reports = folder / "FitNesseRoot/files/testResults"
            reports.mkdir(parents=True)
            xml = (
                "<suiteResults/>"
                if case == "missing_counts"
                else "<suiteResults><finalCounts><right>"
                + ("0" if case == "zero" else "1")
                + "</right><wrong>"
                + ("1" if case == "inconsistent" else "0")
                + "</wrong><exceptions>"
                + ("1" if case == "exception" else "0")
                + "</exceptions></finalCounts></suiteResults>"
            )
            (reports / "new.xml").write_text(xml)
        return 0, "Linting passed."

    monkeypatch.setattr(dpt, "run_process", execute)
    if message:
        with pytest.raises(ToolError, match=message):
            await call(server, "dpt_lint", style_file=str(style), files=[str(style)])
    else:
        result = await call(
            server, "dpt_lint", style_file=str(style), files=[str(style)]
        )
        assert not result["passed"] and result["counts"][0]["wrong"] == 1
