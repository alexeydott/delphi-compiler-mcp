"""Protocol test peer; deliberate framing/EOF/notification cases."""

import json
import sys


def send(message):
    data = json.dumps(message, ensure_ascii=False).encode()
    sys.stdout.buffer.write(f"Content-Length: {len(data)}\r\n\r\n".encode() + data)
    sys.stdout.buffer.flush()


waiting = None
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
                "method": "workspace/configuration",
                "params": {"items": [{}]},
            }
        )
        continue
    if message.get("id") == "server1":
        send({"jsonrpc": "2.0", "id": waiting, "result": message["result"]})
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
