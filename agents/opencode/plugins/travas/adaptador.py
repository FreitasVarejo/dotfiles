#!/usr/bin/env python3
"""Adaptador das travas para o OpenCode: traduz o evento dele para o JSON de hook do Claude Code.

O plugin `server.ts` (só cola) manda um pedido em JSON no stdin e lê a resposta no stdout:

  {"evento": "antes",  "sessao": <id>, "cwd": <pasta>, "ferramenta": "shell|edit|write|patch|...",
   "entrada": {...}, "chamada": <id da chamada>}
  {"evento": "depois", ..., "status": "completed|error", "aplicados": [{"target": <caminho>}, ...]}
  {"evento": "parar",  "sessao": <id>, "cwd": <pasta>, "parada_ativa": <bool>}

  → {"nega": "<motivo>"}     (antes: a trava recusou a ferramenta; `deny`, ou `ask` com SEM_APROVACAO no fim)
  → {"bloqueia": "<motivo>"} (parar: a trava pede mais um turno)
  → {}                       (nada a dizer)

Esta é a casca do OpenCode: quem despacha para as travas do `travas.json` é o miolo comum aos harnesses,
`agents/comum/travas.py` (o docstring dele diz o que cada hook recebe e o que acontece quando um falha).
Aqui o evento do OpenCode vira chamadas no formato do Claude Code. Nome de ferramenta: shell vira Bash, edit
vira Edit, write vira Write; um patch do OpenCode vira um Edit por arquivo. Ferramenta sem trava (read,
grep…) não dispara nada.
O `ask` de uma trava (o Claude Code abre um pedido de aprovação) aqui também é recusa: o pedido do
OpenCode não segura (o `session.permissions: "autoaccept"` o aprova sozinho), então o uso fica para o
Claude Code. Se uma trava nega e outra pergunta, vale a recusa da que nega.

Falha do adaptador ou de uma trava nunca vira recusa nem bloqueio: o hook que falha derruba a execução
do OpenCode, e a trava de que ninguém sente falta é a que não segurou (ADR 0027).
"""

import importlib.machinery
import importlib.util
import json
import os
import re
import sys


def load_miolo():
    """`agents/comum/travas.py`, por caminho: o `python3 -I` tira a pasta do script do `sys.path`."""
    sys.dont_write_bytecode = True
    path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..", "comum", "travas.py")
    loader = importlib.machinery.SourceFileLoader("travas_comum", path)
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("travas_comum", loader))
    loader.exec_module(module)
    return module


miolo = load_miolo()
TRAVAS_DIR, load_spec, hooks_for = miolo.TRAVAS_DIR, miolo.load_spec, miolo.hooks_for

# Ferramenta do OpenCode → nome que as travas conhecem.
TOOL_NAMES = {"shell": "Bash", "edit": "Edit", "write": "Write"}
# Cabeçalhos do patch do OpenCode que nomeiam um arquivo.
PATCH_HEADER = re.compile(r"^\*\*\* (?:Add File|Update File|Delete File|Move to):\s*(.+?)\s*$", re.M)
EVENTS = {"antes": "PreToolUse", "parar": "Stop"}
# O que o modelo lê depois do motivo de uma trava que pede aprovação: no OpenCode não há aprovação caso a caso.
SEM_APROVACAO = "No OpenCode este uso não é aprovado caso a caso: peça ao dono que rode pelo Claude Code."


def absolute(path, cwd):
    return os.path.normpath(os.path.join(cwd, os.path.expanduser(path)))


def claude_calls(request):
    """Os pares (tool_name, tool_input, cwd) com que o Claude Code chamaria as travas por este pedido.

    Lista vazia: a ferramenta não tem trava. `cwd` do Bash é o `workdir` da chamada, que é de onde
    o comando roda; o das ferramentas de arquivo é o da sessão.
    """
    tool, data, cwd = request.get("ferramenta"), request.get("entrada"), request.get("cwd") or os.getcwd()
    if not isinstance(data, dict):
        return []
    if tool == "shell":
        command = data.get("command")
        if not isinstance(command, str):
            return []
        workdir = data.get("workdir")
        where = absolute(workdir, cwd) if isinstance(workdir, str) and workdir else cwd
        tool_input = {"command": command}
        if data.get("background") is True:
            tool_input["run_in_background"] = True
        return [("Bash", tool_input, where)]
    if tool in ("edit", "write"):
        path = data.get("path")
        return [(TOOL_NAMES[tool], {"file_path": absolute(path, cwd)}, cwd)] if isinstance(path, str) and path else []
    if tool == "patch":
        # Depois da ferramenta, os caminhos que ela aplicou; antes, os cabeçalhos do texto do patch.
        applied = request.get("aplicados")
        if request.get("evento") == "depois" and isinstance(applied, list):
            paths = [a.get("target") or a.get("resource") for a in applied if isinstance(a, dict)]
        else:
            text = data.get("patchText")
            paths = PATCH_HEADER.findall(text) if isinstance(text, str) else []
        return [("Edit", {"file_path": absolute(p, cwd)}, cwd) for p in dict.fromkeys(paths) if isinstance(p, str) and p]
    return []


def hook_event(request):
    """O nome do evento do Claude Code, ou None."""
    if request.get("evento") == "depois":
        return "PostToolUse" if request.get("status") == "completed" else "PostToolUseFailure"
    return EVENTS.get(request.get("evento"))


def handle(request, spec=None, travas_dir=TRAVAS_DIR):
    """O pedido do plugin → a resposta. O despacho é do miolo; aqui a pergunta vira recusa com SEM_APROVACAO."""
    event = hook_event(request)
    session = request.get("sessao")
    if not event or not isinstance(session, str) or not session:
        return {}
    if request.get("evento") == "parar":
        calls = [(None, {}, request.get("cwd") or os.getcwd())]
    else:
        calls = claude_calls(request)
    answer = miolo.dispatch(event, session, calls, spec, travas_dir,
                            call_id=str(request.get("chamada") or ""), stop_active=bool(request.get("parada_ativa")))
    if "barra" in answer:
        return {"nega": answer["barra"]}
    if "pergunta" in answer:
        return {"nega": answer["pergunta"] + "\n\n" + SEM_APROVACAO}
    return answer


def main():
    try:
        request = json.load(sys.stdin)
        response = handle(request) if isinstance(request, dict) else {}
    except Exception:  # o adaptador nunca derruba o OpenCode: sem resposta, nenhuma trava age
        response = {}
    json.dump(response, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
