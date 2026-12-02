"""Authenticated, version-pinned client for the Delphi ToolsAPI bridge."""

from __future__ import annotations

import asyncio
import json
import subprocess
import time
from pathlib import Path
from typing import Any

from .settings import bridge_directory


class BridgeError(RuntimeError):
    pass


def linux_options(
    platform, remote_profile, sdk_name, add_platform=False, test_connection=False
):
    if platform != "Linux64":
        if (
            remote_profile is not None
            or sdk_name is not None
            or add_platform
            or test_connection
        ):
            raise ValueError("Remote profile/SDK options require Linux64")
        return {}
    options = {"add_platform": add_platform, "test_connection": test_connection}
    for key, value in (("remote_profile", remote_profile), ("sdk_name", sdk_name)):
        if value is not None:
            if not value.strip() or any(c in value for c in "\0\r\n"):
                raise ValueError(
                    "Profile/SDK names must be nonempty and contain no control separators"
                )
            options[key] = value
    return options


class JsonRpcClient:
    """Serialized calls, no automatic replay of debugger mutations."""

    def __init__(self):
        self.reader = None
        self.writer = None
        self._lock = asyncio.Lock()
        self._sequence = 0

    async def connect(self, endpoint: dict):
        await self.close()
        if endpoint.get("host") != "127.0.0.1":
            raise BridgeError("Bridge must be on 127.0.0.1")
        self.reader, self.writer = await asyncio.wait_for(
            asyncio.open_connection(
                endpoint["host"], endpoint["port"], limit=4 * 1024 * 1024
            ),
            5,
        )
        try:
            await self.call("auth/handshake", {"token": endpoint["token"]})
        except BaseException:
            await self.close()
            raise

    async def close(self):
        writer, self.writer, self.reader = self.writer, None, None
        if writer:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass

    async def call(self, method: str, params: dict | None = None, timeout: float = 20):
        async with self._lock:
            if self.writer is None:
                raise BridgeError("Connect to a Delphi IDE first with debug_connect")
            self._sequence += 1
            request_id = self._sequence
            try:
                self.writer.write(
                    (
                        json.dumps(
                            {
                                "jsonrpc": "2.0",
                                "id": request_id,
                                "method": method,
                                "params": params or {},
                            },
                            ensure_ascii=False,
                        )
                        + "\n"
                    ).encode("utf-8")
                )
                await self.writer.drain()
                line = await asyncio.wait_for(self.reader.readline(), timeout)
                if not line:
                    raise ConnectionError("Delphi IDE disconnected")
                response = json.loads(line)
                if response.get("id") != request_id:
                    raise ConnectionError("Out-of-sequence bridge response")
            except asyncio.CancelledError:
                await self.close()
                raise
            except (OSError, ValueError, asyncio.TimeoutError):
                await self.close()
                raise BridgeError(
                    "Bridge connection lost or timed out. Command outcome may be unknown; inspect state after reconnecting before retrying."
                ) from None
            if "error" in response:
                raise BridgeError(
                    str(response["error"].get("message", response["error"]))
                )
            return response["result"]


class DebuggerBridge:
    def __init__(
        self,
        root: Path,
        discovery_dir: Path | None = None,
        ide_version: str | None = None,
    ):
        self.root = root.resolve()
        self.version = ide_version or self.root.name
        self.discovery_dir, self.discovery_source = bridge_directory(
            discovery_dir, self.version
        )
        self.rpc = JsonRpcClient()
        self.ide_pid = None
        self._event_cursor = 0
        self._connect_lock = asyncio.Lock()

    def endpoints(self) -> list[dict]:
        result = []
        for path in sorted(self.discovery_dir.glob("*.json")):
            try:
                item = json.loads(path.read_text(encoding="utf-8-sig"))
                if not isinstance(item, dict):
                    continue
                if (
                    Path(item["delphi_root"]).resolve() == self.root
                    and item["protocol"] == 1
                ):
                    result.append(item)
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return result

    async def connect(self, ide_pid: int | None = None):
        async with self._connect_lock:
            candidates = [
                e for e in self.endpoints() if ide_pid is None or e["pid"] == ide_pid
            ]
            live = []
            for candidate in candidates:
                probe = JsonRpcClient()
                try:
                    await probe.connect(candidate)
                    status = await probe.call("debug/status")
                    if (
                        status["pid"] != candidate["pid"]
                        or Path(status["delphi_root"]).resolve() != self.root
                    ):
                        continue
                    live.append(candidate)
                except (OSError, BridgeError, TimeoutError):
                    continue
                finally:
                    await probe.close()
            if len(live) != 1:
                raise BridgeError(
                    f"Expected one live IDE for {self.root}; found {[e['pid'] for e in live]}. Start the installed bridge or pass ide_pid explicitly."
                )
            await self.rpc.connect(live[0])
            self.ide_pid = live[0]["pid"]
            self._event_cursor = 0
            return await self.rpc.call("debug/status")

    async def close(self):
        await self.rpc.close()
        self.ide_pid = None

    async def call(self, method, params=None):
        if self.rpc.writer is None:
            await self.connect(self.ide_pid)
        return await self.rpc.call(method, params)

    async def require_platform_support(self, platform):
        if platform == "Linux64":
            status = await self.call("debug/status")
            if "Linux64" not in status.get("debug_platforms", []):
                raise BridgeError(
                    "Linux64 requires the updated IDE debugger package; install it and restart the selected IDE before preparation/launch"
                )

    def register_tools(self, mcp):
        @mcp.tool()
        async def debug_discovery_info() -> dict[str, Any]:
            """Show configured discovery directory and its source; never returns tokens."""
            return {
                "directory": str(self.discovery_dir),
                "source": self.discovery_source,
                "delphi_root": str(self.root),
                "ide_pid": self.ide_pid,
            }

        @mcp.tool()
        async def debug_set_bridge_directory(directory: str) -> dict[str, Any]:
            """Change this MCP server's bridge lookup directory and disconnect. Does not move files or reconfigure a running IDE; configure its publisher with installer --bridge-dir/environment/registry."""
            path, source = bridge_directory(directory, self.version)
            await self.close()
            self.discovery_dir, self.discovery_source = path, source
            return {"directory": str(path), "disconnected": True}

        @mcp.tool()
        async def debug_list_ides() -> list[dict[str, Any]]:
            """List discovery entries for the selected Delphi only. debug_connect verifies liveness and identity. Secrets are omitted."""
            return [
                {k: v for k, v in e.items() if k != "token"} for e in self.endpoints()
            ]

        @mcp.tool()
        async def debug_connect(ide_pid: int | None = None) -> dict[str, Any]:
            """Connect to one live, authenticated IDE of the selected version. Multiple IDEs require an explicit PID."""
            return await self.connect(ide_pid)

        @mcp.tool()
        async def debug_disconnect() -> dict[str, Any]:
            """Close bridge connection; leaves the debuggee unchanged."""
            await self.close()
            return {"disconnected": True}

        @mcp.tool()
        async def debug_status() -> dict[str, Any]:
            """Return real process state, source position, IDE identity and capabilities."""
            return await self.call("debug/status")

        @mcp.tool()
        async def debug_prepare_project(
            project: str,
            platform: str = "Win32",
            config: str = "Debug",
            remote_profile: str | None = None,
            sdk_name: str | None = None,
            add_platform: bool = False,
            test_connection: bool = False,
        ) -> dict[str, Any]:
            """Prepare Win32/Win64/Linux64 before breakpoints. Returns actual target and local source paths. Linux64 reports platform/profile/SDK readiness; optional explicit remote_profile/sdk_name select existing IDE entries, add_platform enables the supported Linux target, test_connection tests PAServer without retry. Inspect linux.ready/issues; missing setup never launches a wizard. Changes remain in memory; refuses replacing another project."""
            path = Path(project).resolve()
            if (
                not path.is_file()
                or path.suffix.lower() != ".dproj"
                or platform not in ("Win32", "Win64", "Linux64")
            ):
                raise ValueError("Require existing .dproj and Win32/Win64/Linux64")
            options = linux_options(
                platform, remote_profile, sdk_name, add_platform, test_connection
            )
            await self.require_platform_support(platform)
            return await self.call(
                "debug/prepareProject",
                {
                    "project": str(path),
                    "platform": platform,
                    "config": config,
                    **options,
                },
            )

        @mcp.tool()
        async def debug_launch(
            project: str,
            args: list[str] | None = None,
            platform: str = "Win32",
            config: str = "Debug",
            remote_profile: str | None = None,
            sdk_name: str | None = None,
        ) -> dict[str, Any]:
            """Run a built Win32/Win64/Linux64 .dproj through IDE F9. Linux64 validates existing profile/SDK and PAServer, then IDE deployment launches remotely. args use the IDE's Run Parameters tokenizer on every target, not Linux shell quoting. Preparation/build and source breakpoints come first. Accepted is asynchronous, not proof of deployment or a stop; never replay after timeout."""
            path = Path(project).resolve()
            if not path.is_file() or path.suffix.lower() != ".dproj":
                raise ValueError("project must be an existing .dproj")
            if platform not in ("Win32", "Win64", "Linux64"):
                raise ValueError("platform must be Win32, Win64 or Linux64")
            options = linux_options(platform, remote_profile, sdk_name)
            if any("\0" in arg for arg in args or []):
                raise ValueError("Run arguments cannot contain NUL")
            await self.require_platform_support(platform)
            return await self.call(
                "debug/launch",
                {
                    "project": str(path),
                    "platform": platform,
                    "config": config,
                    "arguments": subprocess.list2cmdline(args or []),
                    **options,
                },
            )

        @mcp.tool()
        async def debug_attach(
            process_id: int, detach_on_reset: bool = True
        ) -> dict[str, Any]:
            """Attach to an explicitly selected process after debug_prepare_project for the matching project/platform. By default reset detaches instead of killing it. Accepted is asynchronous: inspect the observed state; attach_failed means the IDE did not create a debug session."""
            if process_id <= 0:
                raise ValueError("process_id must be positive")
            return await self.call(
                "debug/attach",
                {"process_id": process_id, "detach_on_reset": detach_on_reset},
            )

        for name, method, doc in [
            ("debug_continue", "continue", "Resume a stopped process."),
            (
                "debug_pause",
                "pause",
                "Request pause; confirm the observed stop with debug_wait_for_stop. Linux64 uses its IDE remote backend, never Windows PID APIs. Windows uses a verified break-in and owned temporary breakpoint (Win64 helper). A stop can be on a synthetic thread without a Pascal source line.",
            ),
            (
                "debug_stop",
                "stop",
                "Reset the debuggee; terminates launched processes, detaches attached processes when detach_on_reset was true.",
            ),
            (
                "debug_detach",
                "detach",
                "Detach from the selected debuggee without terminating it.",
            ),
            (
                "debug_step_over",
                "stepOver",
                "Step over one source statement; requires a stopped debuggee.",
            ),
            (
                "debug_step_into",
                "stepInto",
                "Step into one source statement; requires a stopped debuggee.",
            ),
            (
                "debug_step_out",
                "stepOut",
                "Run until the current function returns; requires a stopped debuggee.",
            ),
            (
                "debug_threads",
                "threads",
                "List debuggee threads and their source locations.",
            ),
            (
                "debug_list_breakpoints",
                "listBreakpoints",
                "List all IDE source breakpoints, including validity in the current process.",
            ),
        ]:

            def make_tool(rpc_method):
                async def command() -> dict[str, Any]:
                    return await self.call("debug/" + rpc_method)

                return command

            mcp.tool(name=name, description=doc)(make_tool(method))

        @mcp.tool()
        async def debug_set_breakpoint(
            file: str,
            line: int,
            condition: str = "",
            enabled: bool = True,
            pass_count: int = 0,
        ) -> dict[str, Any]:
            """Add/update a source breakpoint, optionally conditional. Absolute source path and one-based line. Returns actual validity, not an assumed verified state."""
            path = Path(file).resolve()
            if not path.is_file() or line <= 0 or pass_count < 0:
                raise ValueError(
                    "Require existing source file, positive line, nonnegative pass_count"
                )
            return await self.call(
                "debug/setBreakpoint",
                {
                    "file": str(path),
                    "line": line,
                    "condition": condition,
                    "enabled": enabled,
                    "pass_count": pass_count,
                },
            )

        @mcp.tool()
        async def debug_remove_breakpoint(file: str, line: int) -> dict[str, Any]:
            """Remove one source breakpoint by absolute file and one-based line; preserves other breakpoints."""
            return await self.call(
                "debug/removeBreakpoint",
                {"file": str(Path(file).resolve()), "line": line},
            )

        @mcp.tool()
        async def debug_set_data_breakpoint(
            address: str,
            size: int = 4,
            condition: str = "",
            enabled: bool = True,
            pass_count: int = 0,
        ) -> dict[str, Any]:
            """Watch writes to a naturally aligned memory range in a stopped Win32/Win64 debuggee. Address is 0x-prefixed hex: use evaluate(variable).address for its storage, including a pointer slot; use a pointer's evaluated value for its pointee. Size 1/2/4, also 8 on Win64. Optional Pascal condition is evaluated at the hit. Inspect valid; only bridge-owned IDs can be removed. Addresses expire when the process/allocation ends. Pure read watchpoints are not exposed."""
            if not address.startswith(("0x", "0X")):
                raise ValueError("address must be 0x-prefixed hexadecimal")
            value = int(address, 16)
            if not 0 < value < 2**64 or size not in (1, 2, 4, 8) or value % size:
                raise ValueError(
                    "Require a nonzero UInt64 address, size 1/2/4/8 and natural alignment"
                )
            if pass_count < 0 or len(condition) > 8192:
                raise ValueError(
                    "Require nonnegative pass_count and condition up to 8192 characters"
                )
            return await self.call(
                "debug/setDataBreakpoint",
                {
                    "address": f"0x{value:016X}",
                    "size": size,
                    "condition": condition,
                    "enabled": enabled,
                    "pass_count": pass_count,
                },
            )

        @mcp.tool()
        async def debug_open_unit(file: str, line: int = 1) -> dict[str, Any]:
            """Open a Pascal source at a one-based line in the explicitly connected IDE. Preserves unsaved buffers/project. OpenUnit functionality uses this authenticated PID-specific ToolsAPI channel. Resolve member implementations with LSP first, then pass their real line."""
            path = Path(file)
            if not path.is_absolute() or not path.is_file() or line < 1:
                raise ValueError(
                    "Require an existing absolute source file and positive line"
                )
            if self.ide_pid is None:
                raise ValueError(
                    "Call debug_connect with the intended IDE PID before opening a unit"
                )
            return await self.call(
                "debug/openUnit", {"file": str(path.resolve()), "line": line}
            )

        @mcp.tool()
        async def debug_list_data_breakpoints() -> dict[str, Any]:
            """List bridge-owned memory-write breakpoints, IDs, addresses, process IDs, sizes, conditions and actual validity; IDE/user breakpoints are preserved."""
            return await self.call("debug/listDataBreakpoints")

        @mcp.tool()
        async def debug_remove_data_breakpoint(id: str) -> dict[str, Any]:
            """Remove one bridge-owned data breakpoint by its returned ID while stopped. Never removes an arbitrary IDE/user breakpoint."""
            if not id or len(id) > 80:
                raise ValueError("Require the data breakpoint ID returned by set/list")
            return await self.call("debug/removeDataBreakpoint", {"id": id})

        @mcp.tool()
        async def debug_stack_trace(
            thread_id: int = 0, max_frames: int = 40
        ) -> dict[str, Any]:
            """Read a stopped thread's call stack. 0 selects current thread. Frames are one-based as in ToolsAPI."""
            if not 1 <= max_frames <= 200:
                raise ValueError("max_frames must be 1..200")
            return await self.call(
                "debug/stackTrace", {"thread_id": thread_id, "max_frames": max_frames}
            )

        @mcp.tool()
        async def debug_evaluate(
            expression: str, thread_id: int = 0, allow_side_effects: bool = False
        ) -> dict[str, Any]:
            """Evaluate a Pascal expression/local/global in the current stopped frame. Function calls disabled by default. Handles deferred results through debug_evaluation_result."""
            if not expression or len(expression) > 8192:
                raise ValueError("expression must contain 1..8192 characters")
            return await self.call(
                "debug/evaluate",
                {
                    "expression": expression,
                    "thread_id": thread_id,
                    "allow_side_effects": allow_side_effects,
                },
            )

        @mcp.tool()
        async def debug_evaluation_result(evaluation_id: int) -> dict[str, Any]:
            """Poll a deferred evaluation without blocking the IDE's message loop."""
            return await self.call(
                "debug/evaluationResult", {"evaluation_id": evaluation_id}
            )

        @mcp.tool()
        async def debug_poll_events(max_items: int = 50) -> dict[str, Any]:
            """Read buffered lifecycle/stop/evaluation events with an independent cursor. Reports ring-buffer overflow explicitly."""
            if not 1 <= max_items <= 500:
                raise ValueError("max_items must be 1..500")
            result = await self.call(
                "debug/pollEvents",
                {"after": self._event_cursor, "max_items": max_items},
            )
            self._event_cursor = result["cursor"]
            return result

        @mcp.tool()
        async def debug_wait_for_stop(
            timeout: float = 15, poll_interval: float = 0.1
        ) -> dict[str, Any]:
            """Wait asynchronously until stopped, exception, fault, or exited. Bounded timeout; returns final observed state."""
            if not 0 < timeout <= 60 or not 0.05 <= poll_interval <= 2:
                raise ValueError("timeout must be (0,60], poll_interval .05..2")
            deadline = time.monotonic() + timeout
            while True:
                status = await self.call("debug/status")
                if status["state"] in (
                    "stopped",
                    "exception",
                    "fault",
                    "no_process",
                    "terminated",
                    "launch_failed",
                    "attach_failed",
                ):
                    return {"matched": True, **status}
                if time.monotonic() >= deadline:
                    return {"matched": False, **status}
                await asyncio.sleep(poll_interval)
