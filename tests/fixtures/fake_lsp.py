"""Protocol test peer; deliberate framing/EOF/notification cases."""

import json
import sys
import time


def send(message):
    data = json.dumps(message, ensure_ascii=False).encode()
    sys.stdout.buffer.write(f"Content-Length: {len(data)}\r\n\r\n".encode() + data)
    sys.stdout.buffer.flush()


waiting = None
ignore_shutdown = False
while True:
    headers = {}
    while line := sys.stdin.buffer.readline():
        if line == b"\r\n":
            break
        key, value = line.decode().split(":", 1)
        headers[key.lower()] = value.strip()
    if not line:
        break
    message = json.loads(sys.stdin.buffer.read(int(headers["content-length"])))
    method = message.get("method")
    if method == "ignore_shutdown":
        ignore_shutdown = True
    if method == "shutdown" and ignore_shutdown:
        continue
    if method == "exit":
        break
    if method == "hang":
        continue
    if method == "crash":
        sys.exit(0)
    if method == "oversized":
        sys.stdout.buffer.write(b"Content-Length: 999999999\r\n\r\n")
        sys.stdout.buffer.flush()
        continue
    if method == "server_request":
        waiting = message["id"]
        send(
            {
                "jsonrpc": "2.0",
                "id": "server1",
                "method": message.get("params", {}).get(
                    "request", "workspace/configuration"
                ),
                "params": message.get("params", {}).get(
                    "requestParams", {"items": [{}]}
                ),
            }
        )
        continue
    if message.get("id") == "server1":
        send({"jsonrpc": "2.0", "id": waiting, "result": message["result"]})
        continue
    if method == "late":
        time.sleep(0.1)
    if method == "error":
        send(
            {
                "jsonrpc": "2.0",
                "id": message["id"],
                "error": {"code": -32601, "message": "unknown method sentinel"},
            }
        )
        continue
    if method == "cancelled_response":
        send({"jsonrpc": "2.0", "id": 456, "result": "stale"})
    if method == "log":
        sys.stderr.write("stderr sentinel\n")
        sys.stderr.flush()
        send(
            {
                "jsonrpc": "2.0",
                "method": "window/logMessage",
                "params": {"message": "notification sentinel"},
            }
        )
    if method == "delphi/navigation":
        params = message["params"]
        indexed = params["method"] == "textDocument/references"
        send(
            {
                "jsonrpc": "2.0",
                "id": message["id"],
                "result": {
                    "backend": "index" if indexed else "native",
                    "approximate": indexed,
                    "result": {"method": params["method"], "params": params["params"]},
                },
            }
        )
        continue
    if method == "diagnostics":
        send(
            {
                "jsonrpc": "2.0",
                "method": "textDocument/publishDiagnostics",
                "params": {
                    "uri": "file:///test.pas",
                    "diagnostics": [{"message": "real notification"}],
                },
            }
        )
    if "id" in message:
        send({"jsonrpc": "2.0", "id": message["id"], "result": message.get("params")})
