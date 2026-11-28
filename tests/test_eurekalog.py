import json
import subprocess
import sys
from pathlib import Path

import pytest

from delphi_mcp_server.eurekalog import EurekaLogTools, pe_platform, process_image
from delphi_mcp_server.server import DelphiMCPServer
from delphi_mcp_server.toolchain import Toolchain, decode_output


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "utf-16-be"])
def test_unicode_report_decoding(encoding):
    value = "Отчёт: Ошибка 42"
    data = value.encode(encoding)
    if encoding == "utf-16-be":
        data = b"\xfe\xff" + data
    assert decode_output(data) == value


def test_real_pe_and_winsdk_bitness():
    info = EurekaLogTools(Toolchain()).info()
    assert all(
        d["platform"] == "Win32" for d in info["dbghelp"] if "WinSDK" in d["path"]
    )
    assert any(d["platform"] == "Win64" for d in info["dbghelp"])
    assert pe_platform(process_image(__import__("os").getpid())) == "Win64"


def test_invalid_image_rejected(tmp_path):
    path = tmp_path / "broken.exe"
    path.write_bytes(b"bad image")
    with pytest.raises(ValueError):
        pe_platform(path)


@pytest.mark.asyncio
async def test_real_vendor_analyzer_nonzero_success_code():
    info = await EurekaLogTools(Toolchain()).module_info(Path(sys.executable))
    assert (
        info["success"]
        and info["eurekalog"] == "absent"
        and info["exit_code"] == 0x20040000
    )


@pytest.mark.asyncio
async def test_real_snapshot_and_readable_report(tmp_path):
    target = subprocess.Popen(
        [sys.executable, "-c", "import time;time.sleep(30)"],
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    try:
        output = tmp_path / "threads.txt"
        result = await EurekaLogTools(Toolchain()).snapshot(target.pid, output)
        assert result["success"], result
        text = decode_output(output.read_bytes())
        assert "Thread" in text and len(text) > 100, text[:500]
        with pytest.raises(ValueError, match="preserved"):
            await EurekaLogTools(Toolchain()).snapshot(target.pid, output)
    finally:
        target.terminate()
        target.wait(timeout=10)


@pytest.mark.asyncio
async def test_mcp_report_and_sdk_validation(tmp_path):
    server = DelphiMCPServer()
    path = tmp_path / "report.el"
    path.write_text("Ошибка: проверка", encoding="utf-16")
    content = await server.mcp.call_tool("eurekalog_read_report", {"report": str(path)})
    text = json.dumps(content, default=lambda x: x.model_dump(), ensure_ascii=False)
    assert "Ошибка: проверка" in text
    with pytest.raises(Exception, match="bitness"):
        await server.mcp.call_tool(
            "eurekalog_dbghelp",
            {
                "platform": "Win64",
                "preferred_path": r"D:\tools\EurekaLog7\WinSDK\Win10_10_0\x86\dbghelp.dll",
            },
        )
    packed = tmp_path / "report.elp"
    packed.write_bytes(b"PKzip")
    with pytest.raises(Exception, match="Packed"):
        await server.mcp.call_tool("eurekalog_read_report", {"report": str(packed)})
