"""Read-only MCP navigation over a real LSP stdio session."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import re
import sys
from collections import deque
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from .toolchain import Toolchain, installed_configuration, run_process


class LspError(RuntimeError):
    pass


def source_text(path: Path) -> str:
    data = path.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("mbcs" if os.name == "nt" else "utf-8", errors="replace")


class LspClient:
    def __init__(self):
        self.process = None
        self.reader_task = None
        self.stderr_task = None
        self.pending = {}
        self.next_id = 0
        self.write_lock = asyncio.Lock()
        self.notifications = deque(maxlen=500)
        self.stderr = deque(maxlen=30)
        self.diagnostics = {}
        self.configuration = {}
        self.request_timeout = 20

    async def start(self, command, cwd, env):
        self.notifications.clear()
        self.stderr.clear()
        self.diagnostics.clear()
        self.process = await asyncio.create_subprocess_exec(
            *command,
            cwd=cwd,
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self.reader_task = asyncio.create_task(self._read())
        self.stderr_task = asyncio.create_task(self._stderr())

    async def _stderr(self):
        while line := await self.process.stderr.readline():
            self.stderr.append(line.decode("utf-8", errors="replace")[:2000])

    async def send(self, message):
        if self.process is None or self.process.returncode is not None:
            raise LspError("LSP is disconnected; reconnect explicitly")
        body = json.dumps(message, ensure_ascii=False).encode("utf-8")
        async with self.write_lock:
            self.process.stdin.write(
                f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body
            )
            await self.process.stdin.drain()

    async def notify(self, method, params=None):
        await self.send({"jsonrpc": "2.0", "method": method, "params": params or {}})

    async def request(self, method, params=None, timeout=None):
        self.next_id += 1
        request_id = self.next_id
        future = asyncio.get_running_loop().create_future()
        self.pending[request_id] = future
        try:
            await self.send(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "method": method,
                    "params": params or {},
                }
            )
            response = await asyncio.wait_for(
                future, self.request_timeout if timeout is None else timeout
            )
            if "error" in response:
                raise LspError(str(response["error"]))
            return response.get("result")
        finally:
            self.pending.pop(request_id, None)

    async def _read(self):
        try:
            while True:
                headers = await self.process.stdout.readuntil(b"\r\n\r\n")
                fields = dict(
                    line.split(":", 1)
                    for line in headers.decode("ascii").strip().split("\r\n")
                )
                length = int(
                    next(v for k, v in fields.items() if k.lower() == "content-length")
                )
                if not 0 < length <= 16 * 1024 * 1024:
                    raise LspError("Invalid LSP Content-Length")
                message = json.loads(await self.process.stdout.readexactly(length))
                if "id" in message and ("result" in message or "error" in message):
                    future = self.pending.get(message["id"])
                    if future is not None and not future.done():
                        future.set_result(message)
                elif "id" in message:
                    method = message.get("method")
                    if method == "workspace/configuration":
                        value = [
                            self.configuration.get("settings", {})
                            for _ in message.get("params", {}).get("items", [])
                        ]
                    elif method == "workspace/applyEdit":
                        value = {
                            "applied": False,
                            "failureReason": "Read-only navigation bridge",
                        }
                    else:
                        value = None
                    await self.send(
                        {"jsonrpc": "2.0", "id": message["id"], "result": value}
                    )
                else:
                    self.notifications.append(message)
                    if message.get("method") == "textDocument/publishDiagnostics":
                        p = message.get("params", {})
                        self.diagnostics[p["uri"]] = p
        except (Exception, asyncio.CancelledError) as error:
            for future in list(self.pending.values()):
                if not future.done():
                    future.set_exception(
                        LspError("LSP transport closed: " + str(error))
                    )

    async def close(self):
        if self.process is not None:
            if self.process.returncode is None:
                try:
                    await self.request("shutdown", timeout=2)
                    await self.notify("exit")
                except (Exception, asyncio.CancelledError):
                    pass
                try:
                    await asyncio.wait_for(self.process.wait(), 2)
                except asyncio.TimeoutError:
                    self.process.kill()
                    await self.process.wait()
            for task in (self.reader_task, self.stderr_task):
                if task:
                    task.cancel()
            await asyncio.gather(
                *(t for t in (self.reader_task, self.stderr_task) if t),
                return_exceptions=True,
            )
            self.process = None


class LspBridge:
    def __init__(
        self,
        toolchain: Toolchain,
        executable: Path | None = None,
        lookup_home: Path | None = None,
        lookup_database: Path | None = None,
    ):
        self.toolchain = toolchain
        configured = (
            {}
            if lookup_home or os.environ.get("DELPHI_LOOKUP_HOME")
            else installed_configuration()
        )
        configured_lookup = (
            configured.get("components", {}).get("lookup", {}).get("home")
            if configured.get("delphi_root")
            and Path(configured["delphi_root"]).resolve() == toolchain.root
            else None
        )
        self.executable = Path(
            executable
            or os.environ.get(
                "DELPHI_LSP_EXE", str(toolchain.root / "bin/DelphiLSP.exe")
            )
        ).resolve()
        self.lookup_home = Path(
            lookup_home
            or os.environ.get(
                "DELPHI_LOOKUP_HOME",
                configured_lookup or str(toolchain.root / "tools/delphi-lookup"),
            )
        ).resolve()
        self.library_database = Path(
            lookup_database
            or os.environ.get("DELPHI_LOOKUP_DATABASE")
            or (
                configured["components"]["lookup"].get("library_database")
                if configured_lookup
                else None
            )
            or self.lookup_home / "delphi_symbols.db"
        ).resolve()
        self.rpc = LspClient()
        self.workspace = None
        self.backend = None
        self.capabilities = {}
        self.documents = {}
        self.session_lock = asyncio.Lock()

    def database(self, root: Path) -> Path:
        digest = hashlib.sha256(str(root.resolve()).casefold().encode()).hexdigest()[
            :16
        ]
        return (
            Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
            / "delphi-lookup"
            / ("mcp-" + digest)
            / "symbols.db"
        )

    async def index(
        self,
        root: Path,
        database: Path | None = None,
        *,
        index_context: Path | None = None,
        extensions: str = "pas",
        force: bool = False,
    ):
        root = root.resolve()
        database = database or self.database(root)
        if database.resolve() in {
            self.library_database,
            (self.lookup_home / "delphi_symbols.db").resolve(),
        }:
            raise ValueError(
                "Never update the shared Delphi symbol database; choose a project database"
            )
        if not root.is_dir():
            raise ValueError("Workspace directory not found")
        if database.resolve().is_relative_to(root):
            raise ValueError("Keep the symbol database outside the checkout")
        selected_extensions = [value.strip().lower() for value in extensions.split(",")]
        if any(
            value not in {"pas", "inc", "dpr", "dpk", "lpr", "pp"}
            for value in selected_extensions
        ):
            raise ValueError(
                "extensions must be a comma-separated selection of pas,inc,dpr,dpk,lpr,pp"
            )
        options = ["--no-config", "--extensions", ",".join(selected_extensions)]
        if index_context:
            options += ["--index-context", str(index_context.resolve())]
        if force:
            options.append("--force")
        env = dict(self.toolchain.environment())
        for key in ("EMBEDDING_URL", "OLLAMA_URL", "DELPHI_LOOKUP_FILE_LIST"):
            env.pop(key, None)
        database.parent.mkdir(parents=True, exist_ok=True)
        code, output = await run_process(
            [
                str(self.lookup_home / "delphi-indexer.exe"),
                str(root),
                "--database",
                str(database),
                "--category",
                "user",
                *options,
            ],
            root,
            env,
            300,
        )
        return {
            "success": code == 0,
            "database": str(database),
            "exit_code": code,
            "output": output[-12000:],
        }

    async def connect(
        self,
        root: Path,
        backend="delphi",
        settings_file: Path | None = None,
        database: Path | None = None,
        *,
        native_restart_attempts: int = 3,
        native_timeout: float = 20,
        native_health_interval: float = 30,
    ):
        if (
            type(native_restart_attempts) is not int
            or not 0 <= native_restart_attempts <= 20
            or not math.isfinite(native_timeout)
            or native_timeout <= 0
            or not math.isfinite(native_health_interval)
            or native_health_interval < 0
        ):
            raise ValueError(
                "native_restart_attempts must be an integer in 0..20; native_timeout must be finite and positive; native_health_interval must be finite and nonnegative"
            )
        async with self.session_lock:
            await self.close()
            root = root.resolve()
            if not root.is_dir():
                raise ValueError("Workspace directory not found")
            if backend not in ("delphi", "lookup", "hybrid"):
                raise ValueError("backend must be delphi, lookup or hybrid")
            command = [str(self.executable)]
            config = {}
            if backend == "lookup":
                database = (database or self.database(root)).resolve()
                if not database.is_file():
                    raise ValueError(
                        "Project symbol DB missing; call lsp_index_workspace first"
                    )
                command = [
                    str(self.lookup_home / "delphi-lsp-server.exe"),
                    "--database",
                    str(database),
                ]
            elif backend == "hybrid":
                if sys.version_info < (3, 11):
                    raise ValueError("Hybrid lookup requires Python 3.11 or newer")
                launcher = self.lookup_home / "delphi-lsp-server.exe"
                if (
                    not launcher.is_file()
                    or not (self.lookup_home / "LSP/delphi_lsp.py").is_file()
                ):
                    raise ValueError(
                        "Hybrid lookup requires the updated alexeydott/delphi-lookup installation including LSP Python files"
                    )
                if not self.executable.is_relative_to(self.toolchain.root):
                    raise ValueError(
                        "Native DelphiLSP must belong to the selected Delphi installation"
                    )
                command = [
                    str(launcher),
                    "--hybrid",
                    "--lookup-home",
                    str(self.lookup_home),
                    "--database",
                    str(database or self.library_database),
                    "--delphi-root",
                    str(self.toolchain.root),
                    "--native-lsp",
                    str(self.executable),
                    "--state-home",
                    str(self.database(root).parents[1]),
                    "--native-restart-attempts",
                    str(native_restart_attempts),
                    "--native-timeout",
                    str(native_timeout),
                    "--native-health-interval",
                    str(native_health_interval),
                ]
                if settings_file:
                    command += ["--settings", str(settings_file.resolve())]
            else:
                if not self.executable.is_relative_to(self.toolchain.root):
                    raise ValueError(
                        "Native DelphiLSP must belong to the selected Delphi installation"
                    )
                if settings_file is None:
                    raise ValueError(
                        "Pass the project .delphilsp.json generated by the selected IDE"
                    )
                config = json.loads(settings_file.read_text(encoding="utf-8-sig"))
                if not isinstance(config.get("settings"), dict):
                    raise ValueError("Expected .delphilsp.json with settings object")
                dll = config["settings"].get("dllname", "")
                if (
                    not dll
                    or not (self.toolchain.root / "bin" / dll)
                    .resolve()
                    .is_relative_to(self.toolchain.root)
                    or not (self.toolchain.root / "bin" / dll).is_file()
                ):
                    raise ValueError(
                        "LSP compiler DLL is missing or belongs to another installation"
                    )
                versions = re.findall(
                    re.escape(str(self.toolchain.root.parent)) + r"\\(\d+\.\d+)",
                    unquote(json.dumps(config).replace("\\\\", "\\")).replace(
                        "/", "\\"
                    ),
                    re.I,
                )
                if any(v != self.toolchain.root.name for v in versions):
                    raise ValueError(
                        "LSP settings contain paths to another RAD Studio version"
                    )
            self.rpc = LspClient()
            if backend == "hybrid":
                self.rpc.request_timeout = max(
                    60, (native_timeout * 2 + 5) * (native_restart_attempts + 1) + 15
                )
            self.rpc.configuration = config
            env = await asyncio.to_thread(self.toolchain.environment)
            env["DELPHI_LOOKUP_PYTHON"] = sys.executable
            await self.rpc.start(command, root, env)
            try:
                initialized = await self.rpc.request(
                    "initialize",
                    {
                        "processId": os.getpid(),
                        "rootUri": root.as_uri(),
                        "rootPath": str(root),
                        "workspaceFolders": [{"uri": root.as_uri(), "name": root.name}],
                        "capabilities": {
                            "workspace": {"configuration": True},
                            "textDocument": {"synchronization": {"didSave": True}},
                        },
                        "initializationOptions": {
                            "serverType": "agent",
                            "returnDccFlags": True,
                            "enableFileWatcher": False,
                        },
                    },
                )
                self.capabilities = initialized.get("capabilities", {})
                self.workspace = root
                self.backend = backend
                self.documents = {}
                await self.rpc.notify("initialized")
                if config:
                    await self.rpc.notify("workspace/didChangeConfiguration", config)
                return {
                    "backend": backend,
                    "workspace": str(root),
                    "executable": command[0],
                    "capabilities": self.capabilities,
                    "server": initialized.get("serverInfo"),
                    "database": str(database) if database else None,
                    "request_timeout": self.rpc.request_timeout,
                }
            except BaseException:
                await self.close()
                raise

    async def close(self):
        await self.rpc.close()
        self.workspace = None
        self.documents = {}
        self.capabilities = {}

    async def open(self, file: Path, text: str | None = None):
        if self.workspace is None:
            raise LspError("Call lsp_connect first")
        file = file.resolve()
        uri = file.as_uri()
        previous = self.documents.get(uri)
        if text is None:
            text = source_text(file)
        if previous and previous["text"] == text:
            return previous
        doc = {
            "text": text,
            "version": previous["version"] + 1 if previous else 1,
            "uri": uri,
        }
        sync = self.capabilities.get("textDocumentSync", 0)
        if isinstance(sync, dict):
            sync = sync.get("change", 0)
        if sync:
            if previous:
                await self.rpc.notify(
                    "textDocument/didChange",
                    {
                        "textDocument": {"uri": uri, "version": doc["version"]},
                        "contentChanges": [{"text": text}],
                    },
                )
            else:
                await self.rpc.notify(
                    "textDocument/didOpen",
                    {
                        "textDocument": {
                            "uri": uri,
                            "languageId": "Delphi",
                            "version": 1,
                            "text": text,
                        }
                    },
                )
        elif text != source_text(file):
            raise LspError(
                "Connected backend does not advertise text synchronization; cannot use unsaved text"
            )
        self.documents[uri] = doc
        return doc

    async def position(self, file: Path, line: int, character: int):
        doc = self.documents.get(file.resolve().as_uri()) or await self.open(file)
        lines = doc["text"].splitlines()
        if (
            not 0 <= line < len(lines)
            or not 0 <= character <= len(lines[line].encode("utf-16-le")) // 2
        ):
            raise ValueError(
                "Position must be zero-based line and UTF-16 character within document"
            )
        return doc

    async def at(self, method, file: Path, line: int, character: int):
        return (await self.positioned(method, file, line, character))["result"]

    async def positioned(self, method, file: Path, line: int, character: int):
        doc = await self.position(file, line, character)
        return await self.navigation(
            method,
            {
                "textDocument": {"uri": doc["uri"]},
                "position": {"line": line, "character": character},
            },
        )

    async def navigation(self, method, params):
        if self.backend == "hybrid":
            value = await self.rpc.request(
                "delphi/navigation",
                {"method": "textDocument/" + method, "params": params},
            )
            return {
                "result": value["result"],
                "provenance": value["backend"],
                "approximate": value["approximate"],
            }
        return {
            "result": await self.rpc.request("textDocument/" + method, params),
            "provenance": "native" if self.backend == "delphi" else "index",
            "approximate": self.backend != "delphi",
        }

    def register_tools(self, mcp):
        @mcp.tool()
        async def lsp_index_workspace(
            workspace: str,
            database: str | None = None,
            index_context: str | None = None,
            extensions: str = "pas",
            force: bool = False,
        ) -> dict[str, Any]:
            """Index into a unique external DB, never the shared library DB. Optional index_context is an exported selected-compiler snapshot; use it for real defines/includes, regenerate after configuration changes. extensions selects pas,inc,dpr,dpk,lpr,pp (default pas); keep selection on refresh. force rebuilds. One writer per DB; hybrid already owns its project refresh."""
            async with self.session_lock:
                return await self.index(
                    Path(workspace),
                    Path(database) if database else None,
                    index_context=Path(index_context) if index_context else None,
                    extensions=extensions,
                    force=force,
                )

        @mcp.tool()
        async def lsp_connect(
            workspace: str,
            backend: str = "delphi",
            settings_file: str | None = None,
            database: str | None = None,
            native_restart_attempts: int = 3,
            native_timeout: float = 20,
            native_health_interval: float = 30,
        ) -> dict[str, Any]:
            """Start native DelphiLSP, indexed lookup or supervised hybrid. Hybrid uses IDE settings and restores unsaved buffers within native_restart_attempts (total session budget); native_timeout and native_health_interval are seconds, health 0 disables idle checks. Inspect lsp_index_status for recovery/provenance. Client deadline must exceed returned request_timeout."""
            return await self.connect(
                Path(workspace),
                backend,
                Path(settings_file) if settings_file else None,
                Path(database) if database else None,
                native_restart_attempts=native_restart_attempts,
                native_timeout=native_timeout,
                native_health_interval=native_health_interval,
            )

        @mcp.tool()
        async def lsp_disconnect() -> dict[str, Any]:
            """Shutdown only this bridge's LSP child process and discard document buffers."""
            await self.close()
            return {"disconnected": True}

        @mcp.tool()
        async def lsp_open_document(
            file: str, text: str | None = None
        ) -> dict[str, Any]:
            """Synchronize source from disk or an explicit unsaved buffer; does not write files. Versioned full-text updates where supported."""
            doc = await self.open(Path(file), text)
            return {k: v for k, v in doc.items() if k != "text"}

        for name, method, cap in [
            ("lsp_definition", "definition", "definitionProvider"),
            ("lsp_declaration", "declaration", "declarationProvider"),
            ("lsp_implementation", "implementation", "implementationProvider"),
            ("lsp_hover", "hover", "hoverProvider"),
            ("lsp_completion", "completion", "completionProvider"),
            ("lsp_signature_help", "signatureHelp", "signatureHelpProvider"),
            ("lsp_type_definition", "typeDefinition", "typeDefinitionProvider"),
        ]:

            def make_query(method, cap):
                async def query(file: str, line: int, character: int) -> dict[str, Any]:
                    if not self.capabilities.get(cap):
                        return {
                            "supported": False,
                            "backend": self.backend,
                            "capability": cap,
                        }
                    result = await self.positioned(method, Path(file), line, character)
                    return {
                        "supported": True,
                        "backend": self.backend,
                        "workspace": str(self.workspace),
                        **result,
                    }

                return query

            description = (
                "LSP "
                + method
                + ": zero-based line and UTF-16 character; reads synchronized buffer, reports unsupported capabilities."
            )
            if method == "declaration":
                description += " DelphiLSP 23.0 can toggle the enclosing routine's declaration. Use definition/hover/signature help at the original use site to resolve the callee; verify returned signatures."
            mcp.tool(name=name, description=description)(make_query(method, cap))

        @mcp.tool()
        async def lsp_document_symbols(file: str) -> dict[str, Any]:
            """Read document symbols from the connected backend; source coordinates are LSP zero-based."""
            if not self.capabilities.get("documentSymbolProvider"):
                return {"supported": False, "backend": self.backend}
            doc = self.documents.get(Path(file).resolve().as_uri()) or await self.open(
                Path(file)
            )
            return {
                "supported": True,
                "backend": self.backend,
                **await self.navigation(
                    "documentSymbol", {"textDocument": {"uri": doc["uri"]}}
                ),
            }

        @mcp.tool()
        async def lsp_workspace_symbols(query: str, limit: int = 100) -> dict[str, Any]:
            """Search indexed workspace symbols when backend supports it. Native DelphiLSP often does not; use lookup backend for that case."""
            if not 1 <= limit <= 500:
                raise ValueError("limit must be 1..500")
            if not self.capabilities.get("workspaceSymbolProvider"):
                return {
                    "supported": False,
                    "backend": self.backend,
                    "alternative": "Use an independently indexed lookup workspace; this is not an empty search result.",
                }
            result = await self.rpc.request("workspace/symbol", {"query": query})
            return {
                "supported": True,
                "backend": self.backend,
                "provenance": "native" if self.backend == "delphi" else "index",
                "approximate": self.backend != "delphi",
                "result": (result or [])[:limit],
                "truncated": len(result or []) > limit,
            }

        @mcp.tool()
        async def lsp_references(
            file: str, line: int, character: int, include_declaration: bool = True
        ) -> dict[str, Any]:
            """Find backend references only if advertised. Lookup results are index-based candidates, not authoritative semantic rename targets."""
            if not self.capabilities.get("referencesProvider"):
                return {
                    "supported": False,
                    "backend": self.backend,
                    "alternative": "Use lookup references plus rg and verify each candidate definition; native DelphiLSP does not advertise references.",
                }
            doc = await self.position(Path(file), line, character)
            result = await self.navigation(
                "references",
                {
                    "textDocument": {"uri": doc["uri"]},
                    "position": {"line": line, "character": character},
                    "context": {"includeDeclaration": include_declaration},
                },
            )
            return {
                "supported": True,
                "backend": self.backend,
                "semantics": "indexed_candidates"
                if result["approximate"]
                else "backend_references",
                **result,
            }

        @mcp.tool()
        async def lsp_search_identifiers(
            query: str, scope: str = "all", limit: int = 100
        ) -> dict[str, Any]:
            """Hybrid identifier candidates in project, index (shared libraries), or all. Empty query enumerates a bounded set. This is index search, not semantic binding."""
            if scope not in ("project", "index", "all") or not 1 <= limit <= 500:
                raise ValueError("scope must be project/index/all and limit 1..500")
            if self.backend != "hybrid":
                return {"supported": False, "backend": self.backend}
            return {
                "supported": True,
                "backend": "hybrid",
                "provenance": "index",
                "approximate": True,
                "result": await self.rpc.request(
                    "delphi/searchIdentifiers",
                    {"query": query, "scope": scope, "limit": limit},
                ),
            }

        @mcp.tool()
        async def lsp_index_status() -> dict[str, Any]:
            """Hybrid native availability/reason, actual native capabilities, background project-index progress/errors and read-only shared DB status."""
            if self.backend != "hybrid":
                return {"supported": False, "backend": self.backend}
            return {
                "supported": True,
                "backend": "hybrid",
                "status": await self.rpc.request("delphi/indexStatus"),
            }

        @mcp.tool()
        async def lsp_reindex(force: bool = False) -> dict[str, Any]:
            """Refresh only hybrid isolated project indexes after saved source/include edits. Force requests a full reparse. Regenerate IDE settings and reconnect after project/compiler/define configuration changes; force cannot repair a stale context. Inspect contextValid/requiresReconnect. Never writes shared libraries or source files."""
            if self.backend != "hybrid":
                return {"supported": False, "backend": self.backend}
            return {
                "supported": True,
                "backend": "hybrid",
                "status": await self.rpc.request("delphi/reindex", {"force": force}),
            }

        @mcp.tool()
        async def lsp_diagnostics(file: str | None = None) -> dict[str, Any]:
            """Return actual published diagnostics and recent progress/log notifications. Absence of diagnostics is not proof of a successful compile."""
            uri = Path(file).resolve().as_uri() if file else None
            return {
                "backend": self.backend,
                "diagnostics": self.rpc.diagnostics.get(uri)
                if uri
                else self.rpc.diagnostics,
                "notifications": list(self.rpc.notifications)[-30:],
                "stderr": list(self.rpc.stderr),
            }
