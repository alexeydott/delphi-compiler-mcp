import re
from pathlib import Path

import pytest

from delphi_mcp_server.server import DelphiMCPServer
from delphi_mcp_server.toolchain import run_process


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", ["Win32", "Win64"])
async def test_stock_manager_balanced_retained_and_invalid_free(platform):
    server = DelphiMCPServer()
    built = await server._compile_project(
        str(Path(__file__).parent / "native/MemoryProbe.dpr"), platform=platform
    )
    assert built["success"], built
    folder = Path(built["output_dir"])
    for mode, expected_exit in [("balanced", 0), ("retained", 23), ("double-free", 23)]:
        code, output = await run_process(
            [str(folder / "MemoryProbe.exe"), mode],
            folder,
            server.toolchain.environment(),
            10,
        )
        assert code == expected_exit, (platform, mode, code, output)
        if mode == "double-free":
            assert "INVALID_POINTER_DETECTED" in output
        else:
            allocated = int(re.search(r"ALLOCATED_DELTA=(\d+)", output)[1])
            retained = int(re.search(r"RETAINED_DELTA=(\d+)", output)[1])
            assert allocated >= 4 * 1024 * 1024
            assert retained == 0 if mode == "balanced" else retained >= 4 * 1024 * 1024
