"""Um servidor MCP falso por stdio, com as ferramentas `ping` e `outra`, para os testes do pi."""

import json
import sys

for line in sys.stdin:
    try:
        message = json.loads(line)
    except ValueError:
        continue
    if "id" not in message:
        continue
    method = message.get("method")
    if method == "initialize":
        result = {"protocolVersion": message["params"]["protocolVersion"], "capabilities": {"tools": {}},
                  "serverInfo": {"name": "falso", "version": "1"}}
    elif method == "tools/list":
        result = {"tools": [{"name": name, "description": "tool " + name,
                             "inputSchema": {"type": "object", "properties": {}}} for name in ("ping", "outra")]}
        # Só a `ping` se declara de leitura, para o modo plano do pi.
        result["tools"][0]["annotations"] = {"readOnlyHint": True}
    elif method == "tools/call":
        result = {"content": [{"type": "text", "text": "PONG-" + message["params"]["name"]}]}
    else:
        result = {}
    print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}), flush=True)
