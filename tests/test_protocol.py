import json
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from urllib.parse import urlencode

import pytest

from delphi_mcp_server import protocol
from delphi_mcp_server.debugger import BridgeError
from delphi_mcp_server.toolchain import Toolchain


@pytest.fixture
def source(tmp_path):
    file = tmp_path / "Карта + #.pas"
    file.write_text(
        "unit Map;\ninterface\nimplementation\n\nprocedure TMap.Draw;\nbegin end;\nend.\n",
        encoding="utf-8",
    )
    return file


def test_url_roundtrip_encoding_and_member_location(source):
    url = protocol.make_url(source, 5, 123)
    assert "%2B" in url and "%23" in url
    assert protocol.parse_url(url) == {"file": str(source), "line": 5, "ide_pid": 123}
    assert protocol.parse_url(protocol.make_url(source))["ide_pid"] is None
    member = "dpt://openunit/?" + urlencode(
        {"file": str(source), "member": "TMap.Draw"}
    )
    assert protocol.parse_url(member)["line"] == 5


@pytest.mark.parametrize(
    "url",
    [
        "x" * 32769,
        "dpt://openunit/?file=x\n",
        "http://openunit/?file=x",
        "dpt://other/?file=x",
        "dpt://openunit/bad?file=x",
        "dpt://openunit/?file=x#bad",
        "dpt://openunit/?file=x&file=y",
        "dpt://openunit/?file=x&unknown=1",
        "dpt://openunit/?file=missing.pas",
        "dpt://openunit/?file=invalid.txt",
    ],
)
def test_invalid_protocol_urls_refused(url):
    with pytest.raises(ValueError):
        protocol.parse_url(url)


@pytest.mark.parametrize(
    "extra",
    [
        {"line": 0},
        {"ide_pid": 0},
        {"line": "bad"},
        {"member": "x", "line": 1},
        {"member": "x" * 513},
        {"member": "Missing"},
    ],
)
def test_invalid_navigation_parameters(source, extra):
    with pytest.raises(ValueError):
        protocol.parse_url(
            "dpt://openunit/?" + urlencode({"file": str(source), **extra})
        )


def test_member_without_implementation_and_overloads_are_not_guessed(source):
    url = "dpt://openunit/?" + urlencode({"file": str(source), "member": "Draw"})
    source.write_text("unit Map; interface end.")
    with pytest.raises(ValueError, match="section"):
        protocol.parse_url(url)
    source.write_text(
        "unit Map;\ninterface\nimplementation\nprocedure Draw;\nprocedure Draw(A:Integer);\nend."
    )
    with pytest.raises(ValueError, match="overloaded"):
        protocol.parse_url(url)


def server_fixture(tmp_path):
    return SimpleNamespace(
        toolchain=SimpleNamespace(
            root=tmp_path, environment=Mock(return_value={"BDS": str(tmp_path)})
        ),
        debugger=SimpleNamespace(
            endpoints=Mock(return_value=[{}]),
            connect=AsyncMock(),
            call=AsyncMock(return_value={"opened": True}),
            close=AsyncMock(),
        ),
        log_dir=tmp_path,
    )


async def test_handler_existing_ide_and_failure_cleanup(source):
    server = server_fixture(source.parent)
    result = await protocol.open_url(protocol.make_url(source, 5, 123), server)
    assert result["opened"]
    server.debugger.connect.assert_awaited_once_with(123)
    server.debugger.call.assert_awaited_once_with(
        "debug/openUnit", {"file": str(source), "line": 5}
    )
    server.debugger.close.assert_awaited_once()
    server.debugger.connect.side_effect = BridgeError("Ambiguous IDE")
    with pytest.raises(BridgeError, match="Ambiguous"):
        await protocol.open_url(protocol.make_url(source), server)
    assert server.debugger.close.await_count == 2


@pytest.mark.parametrize("outcome", ["ready", "exit", "timeout"])
async def test_handler_starts_only_selected_ide_with_bounded_readiness(
    source, monkeypatch, outcome
):
    server = server_fixture(source.parent)
    server.debugger.endpoints.return_value = []
    process = SimpleNamespace(
        pid=987, poll=Mock(return_value=1 if outcome == "exit" else None)
    )
    launch = Mock(return_value=process)
    monkeypatch.setattr(
        protocol,
        "subprocess",
        SimpleNamespace(
            Popen=launch,
            DEVNULL=subprocess.DEVNULL,
            CREATE_NEW_PROCESS_GROUP=subprocess.CREATE_NEW_PROCESS_GROUP,
        ),
    )
    monkeypatch.setattr(protocol, "asyncio", SimpleNamespace(sleep=AsyncMock()))
    monkeypatch.setattr(
        protocol,
        "time",
        SimpleNamespace(
            monotonic=Mock(side_effect=[0, 61] if outcome == "timeout" else [0, 1])
        ),
    )
    server.debugger.connect.side_effect = (
        [BridgeError("not ready"), None]
        if outcome == "ready"
        else BridgeError("not ready")
    )
    if outcome == "ready":
        assert (await protocol.open_url(protocol.make_url(source), server))["opened"]
        assert server.debugger.connect.await_count == 2
    else:
        with pytest.raises(RuntimeError if outcome == "exit" else TimeoutError):
            await protocol.open_url(protocol.make_url(source), server)
    assert launch.call_args.args[0][0] == str(source.parent / "bin/bds.exe")
    server.debugger.close.assert_awaited_once()


@pytest.mark.parametrize("failure,stderr", [(False, True), (True, True), (True, False)])
def test_handler_entrypoint_reports_outcome(source, monkeypatch, failure, stderr):
    server = server_fixture(source.parent)
    profile = source.parent / "profile.json"
    profile.write_text(
        json.dumps(
            {"delphi_root": str(source.parent), "bridge_directory": str(source.parent)}
        )
    )
    monkeypatch.setattr(protocol, "DelphiMCPServer", Mock(return_value=server))
    monkeypatch.setattr(protocol, "open_url", Mock(return_value=None))
    execute = Mock(
        side_effect=RuntimeError("handler failure") if failure else None,
        return_value={"file": str(source)},
    )
    monkeypatch.setattr(protocol.asyncio, "run", execute)
    monkeypatch.setattr(
        sys, "argv", ["protocol", "--profile", str(profile), protocol.make_url(source)]
    )
    if not stderr:
        monkeypatch.setattr(sys, "stderr", None)
    if failure:
        with pytest.raises(SystemExit) as error:
            protocol.main()
        assert error.value.code == 1
    else:
        protocol.main()
    report = next(source.parent.glob("dpt-url-*.json"))
    assert json.loads(report.read_text())["success"] is not failure


def test_real_cli_refuses_non_dpt_url_without_opening_ide(tmp_path):
    profile = tmp_path / "profile.json"
    profile.write_text(json.dumps({"delphi_root": str(Toolchain().root)}))
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "coverage",
            "run",
            "--parallel-mode",
            "-m",
            "delphi_mcp_server.protocol",
            "--profile",
            str(profile),
            "--",
            "https://example.com",
        ],
        capture_output=True,
        timeout=15,
    )
    assert result.returncode == 1 and b"Only dpt://openunit" in result.stderr
