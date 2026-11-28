import importlib.util
from pathlib import Path

import pytest
import tomlkit


def test_installer_timeout_preserves_comments_other_servers_and_larger_value(tmp_path):
    spec = importlib.util.spec_from_file_location(
        "configure_codex", Path(__file__).parents[1] / "scripts/configure_codex.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    config = tmp_path / "config.toml"
    text = (
        '# user comment\n[mcp_servers.other]\ncommand = "keep"\n'
        '[mcp_servers.delphi-compiler-mcp]\ncommand = "python"\n'
    )
    config.write_text(text, encoding="utf-8")
    module.configure(config)
    result = config.read_text(encoding="utf-8")
    assert "# user comment" in result
    parsed = tomlkit.parse(result)
    assert parsed["mcp_servers"]["other"]["command"] == "keep"
    assert parsed["mcp_servers"]["delphi-compiler-mcp"]["tool_timeout_sec"] == 300
    module.configure(config, 600)
    module.configure(config)
    assert (
        tomlkit.parse(config.read_text())["mcp_servers"]["delphi-compiler-mcp"][
            "tool_timeout_sec"
        ]
        == 600
    )
    before = config.read_bytes()
    with pytest.raises(ValueError, match="positive"):
        module.configure(config, 0)
    assert config.read_bytes() == before
