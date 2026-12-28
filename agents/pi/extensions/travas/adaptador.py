#!/usr/bin/env python3
"""Adaptador das travas para o pi: traduz o evento dele para o JSON de hook do Claude Code.

A extensão (`index.ts`, por `travas.ts`) manda um pedido em JSON no stdin e lê a resposta no stdout:

  {"evento": "antes",  "sessao": <id>, "cwd": <pasta>, "ferramenta": "bash|edit|write|read|...",
   "entrada": {...}, "chamada": <id da chamada>}
  {"evento": "depois", ..., "erro": <bool>}
  {"evento": "prompt", "sessao": <id>, "cwd": <pasta>, "prompt": <texto do dono>}
  {"evento": "parar",  "sessao": <id>, "cwd": <pasta>, "parada_ativa": <bool>}

A resposta é a do miolo comum, `agents/comum/travas.py` (o docstring dele diz as formas e o que cada hook
recebe): quem decide o que fazer com uma pergunta é a extensão. Aqui o evento do pi vira chamadas no formato
do Claude Code: `bash` é Bash, `edit` é Edit, `write` é Write, com o caminho absoluto como o pi o abre.

Uma trava que falha não muda a resposta (ADR 0027), e um pedido torto responde `{}`.
"""

import importlib.machinery
import importlib.util
import json
import os
import sys
import urllib.parse


def load(name, *parts):
    """Um módulo por caminho, a partir da pasta deste arquivo: o `python3 -I` a tira do `sys.path`."""
    sys.dont_write_bytecode = True
    path = os.path.join(os.path.dirname(os.path.realpath(__file__)), *parts)
    loader = importlib.machinery.SourceFileLoader(name, path)
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


miolo = load("travas_comum", "..", "..", "..", "comum", "travas.py")
TRAVAS_DIR = miolo.TRAVAS_DIR

# Ferramenta do pi → nome que as travas e os hooks conhecem; as outras vão com o nome do pi (MCP).
TOOL_NAMES = {"bash": "Bash", "edit": "Edit", "write": "Write", "read": "Read", "grep": "Grep",
              "find": "Glob", "ls": "LS"}


def absolute(path, cwd):
    """O caminho como o pi o abre: `~`, `file://` e relativo à pasta da sessão."""
    if path.startswith("file://"):
        path = urllib.parse.unquote(urllib.parse.urlparse(path).path)
    return os.path.normpath(os.path.join(cwd, os.path.expanduser(path)))


def claude_calls(request):
    """Os pares (tool_name, tool_input, cwd) com que o Claude Code chamaria os hooks por este pedido."""
    tool, data, cwd = request.get("ferramenta"), request.get("entrada"), request.get("cwd") or os.getcwd()
    if not isinstance(tool, str) or not isinstance(data, dict):
        return []
    name = TOOL_NAMES.get(tool, tool)
    if name == "Bash":
        command = data.get("command")
        return [("Bash", {"command": command}, cwd)] if isinstance(command, str) else []
    if name in ("Read", "Edit", "Write"):
        path = data.get("path")
        if not isinstance(path, str) or not path:
            return []
        tool_input = {"file_path": absolute(path, cwd)}
        if name == "Write" and isinstance(data.get("content"), str):
            tool_input["content"] = data["content"]
        edits = data.get("edits")
        if name == "Edit" and isinstance(edits, list) and edits and isinstance(edits[0], dict):
            tool_input.update(old_string=edits[0].get("oldText"), new_string=edits[0].get("newText"))
        return [(name, tool_input, cwd)]
    return [(name, data, cwd)]


def hook_event(request):
    """O nome do evento do Claude Code, ou None."""
    event = request.get("evento")
    if event == "depois":
        return "PostToolUseFailure" if request.get("erro") else "PostToolUse"
    return {"antes": "PreToolUse", "parar": "Stop", "prompt": "UserPromptSubmit"}.get(event)


def handle(request, spec=None, travas_dir=TRAVAS_DIR):
    """O pedido da extensão → a resposta do miolo."""
    event = hook_event(request)
    session = request.get("sessao")
    if not event or not isinstance(session, str) or not session:
        return {}
    cwd = request.get("cwd") or os.getcwd()
    calls = [(None, {}, cwd)] if event in ("Stop", "UserPromptSubmit") else claude_calls(request)
    extra = {"prompt": str(request.get("prompt") or "")} if event == "UserPromptSubmit" else None
    return miolo.dispatch(event, session, calls, spec, travas_dir, call_id=str(request.get("chamada") or ""),
                          stop_active=bool(request.get("parada_ativa")), extra=extra)


def main():
    try:
        request = json.load(sys.stdin)
        response = handle(request) if isinstance(request, dict) else {}
    except Exception:  # a trava que falha não barra
        response = {}
    json.dump(response, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
