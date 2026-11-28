"""Vendor tool failures preserve backups and existing diagnostic evidence."""

from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from delphi_mcp_server import eurekalog
from delphi_mcp_server.server import DelphiMCPServer
from delphi_mcp_server.toolchain import Toolchain


@pytest.mark.asyncio
@pytest.mark.parametrize("main", [None, "", "Probe.dpr"])
async def test_prepare_dproj_validates_main_source_and_preserves_backup(
    tmp_path, monkeypatch, main
):
    server = DelphiMCPServer()
    options = tmp_path / "profile.eof"
    options.write_text("settings")
    project = tmp_path / "Probe.dproj"
    project.write_text(
        "<Project>"
        + (f"<MainSource>{main}</MainSource>" if main is not None else "")
        + "</Project>"
    )
    source = tmp_path / "Probe.dpr"
    original = b"program Probe; begin end."
    source.write_bytes(original)
    run = AsyncMock(return_value=(7, "vendor error sentinel"))
    monkeypatch.setattr(eurekalog, "run_process", run)
    if main:
        _, result = await server.mcp.call_tool(
            "eurekalog_prepare",
            {"project": str(project), "settings_file": str(options), "config": "Debug"},
        )
        assert (
            not result["success"]
            and result["exit_code"] == 7
            and not result["source_changed"]
        )
        assert Path(result["backup"]).read_bytes() == original == source.read_bytes()
        assert "vendor error sentinel" in result["output"]
    else:
        with pytest.raises(ValueError, match="MainSource"):
            await server.eurekalog.prepare(project, options, "Debug")
        run.assert_not_awaited()
        assert not list(tmp_path.glob("*.bak"))


@pytest.mark.asyncio
async def test_prepare_rejects_missing_inputs_before_backup(tmp_path):
    tools = eurekalog.EurekaLogTools(Toolchain())
    with pytest.raises(ValueError, match="existing Delphi"):
        await tools.prepare(tmp_path / "missing.dpr", tmp_path / "missing.eof", "Debug")
    with pytest.raises(ValueError, match="existing project"):
        await tools.postprocess(
            tmp_path / "missing.dpr",
            tmp_path / "missing.exe",
            tmp_path / "missing.eof",
            "Debug",
        )
    assert list(tmp_path.iterdir()) == []


@pytest.mark.asyncio
async def test_postprocess_requires_map_and_preserves_binary_on_vendor_failure(
    tmp_path, monkeypatch
):
    import shutil
    import sys

    server = DelphiMCPServer()
    project, options = tmp_path / "Probe.dpr", tmp_path / "Probe.eof"
    project.touch()
    options.touch()
    target = tmp_path / "Probe.exe"
    shutil.copy2(sys.executable, target)
    before = target.read_bytes()
    run = AsyncMock(return_value=(9, "postprocess failed"))
    monkeypatch.setattr(eurekalog, "run_process", run)
    with pytest.raises(ValueError, match="Matching .map"):
        await server.eurekalog.postprocess(project, target, options, "Debug")
    run.assert_not_awaited()
    target.with_suffix(".map").touch()
    _, result = await server.mcp.call_tool(
        "eurekalog_postprocess",
        {
            "project": str(project),
            "target": str(target),
            "settings_file": str(options),
            "config": "Debug",
        },
    )
    assert not result["success"] and result["exit_code"] == 9
    assert Path(result["backup"]).read_bytes() == before == target.read_bytes()


@pytest.mark.asyncio
async def test_report_rejections_and_preferred_sdk(tmp_path):
    server = DelphiMCPServer()

    async def call(name, **args):
        return (await server.mcp.call_tool(name, args))[1]

    for name, data in [("binary.el", b"a\0b"), ("packed.elp", b"readable")]:
        path = tmp_path / name
        path.write_bytes(data)
        with pytest.raises(ToolError, match="export"):
            await call("eurekalog_read_report", report=str(path))
    big = tmp_path / "big.el"
    with big.open("wb") as stream:
        stream.truncate(20 * 1024 * 1024 + 1)
    with pytest.raises(ToolError, match="20 MiB"):
        await call("eurekalog_read_report", report=str(big))
    with pytest.raises(ToolError, match="max_chars"):
        await call("eurekalog_read_report", report=str(big), max_chars=99)
    with pytest.raises(ToolError, match="platform"):
        await call("eurekalog_dbghelp", platform="ARM")
    info = await call("eurekalog_info")
    assert (await call("eurekalog_dbghelp", platform="Win64"))["candidates"]
    candidate = next(d["path"] for d in info["dbghelp"] if d["platform"] == "Win64")
    selected = await call(
        "eurekalog_dbghelp", platform="Win64", preferred_path=candidate
    )
    assert selected["selected"] == candidate
    with pytest.raises(ToolError, match="bitness"):
        await call("eurekalog_dbghelp", platform="Win32", preferred_path=candidate)
    with pytest.raises(ToolError, match="service_name"):
        await call("eurekalog_service_status", service_name="")
    with pytest.raises(ToolError, match="positive"):
        await call(
            "eurekalog_threads_snapshot",
            process_id=0,
            output_file=str(tmp_path / "new.txt"),
        )
    import sys

    with pytest.raises(ToolError, match="detail"):
        await call("eurekalog_module_info", image=sys.executable, detail=6)


@pytest.mark.asyncio
async def test_snapshot_refuses_invalid_pid_existing_output_and_empty_result(
    tmp_path, monkeypatch
):
    import sys

    server = DelphiMCPServer()
    with pytest.raises(ValueError, match="positive"):
        await server.eurekalog.snapshot(0, tmp_path / "new.txt")
    old = tmp_path / "old.txt"
    old.write_text("preserve")
    with pytest.raises(ValueError, match="preserved"):
        await server.eurekalog.snapshot(1, old)
    assert old.read_text() == "preserve"
    monkeypatch.setattr(eurekalog, "process_image", lambda pid: Path(sys.executable))
    monkeypatch.setattr(
        eurekalog, "run_process", AsyncMock(return_value=(0, "no report produced"))
    )
    result = await server.eurekalog.snapshot(123, tmp_path / "new.txt")
    assert not result["success"] and not (tmp_path / "new.txt").exists()


def test_wrong_ide_cannot_use_studio29_postprocessor(tmp_path):
    with pytest.raises(ValueError, match="23.0"):
        eurekalog.EurekaLogTools(Toolchain(tmp_path / "37.0")).package()


@pytest.mark.asyncio
async def test_bare_source_preparation_preserves_backup_on_vendor_error(
    tmp_path, monkeypatch
):
    server = DelphiMCPServer()
    source, options = tmp_path / "Bare.dpr", tmp_path / "Bare.eof"
    source.write_text("program Bare; begin end.")
    options.touch()
    monkeypatch.setattr(
        eurekalog, "run_process", AsyncMock(return_value=(7, "vendor refused"))
    )
    result = await server.eurekalog.prepare(source, options, "Debug")
    assert not result["success"] and result["source"] == str(source)
    assert Path(result["backup"]).read_bytes() == source.read_bytes()
