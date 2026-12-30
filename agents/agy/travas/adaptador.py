#!/usr/bin/env python3
"""Adaptador das travas para o Antigravity CLI: traduz o evento dele para o JSON de hook do Claude Code.

    python3 -I adaptador.py antes|depois|parar     (o JSON do evento no stdin)

`antes` é o `PreToolUse`, `depois` o `PostToolUse` e `parar` o `Stop` do agy. A resposta sai no stdout:

  {"decision": "deny", "reason"}       antes: uma trava, ou o `edit` do deny.json, recusou
  {"decision": "force_ask", "reason"}  antes: uma trava pede a aprovação do dono
  {"decision": "continue", "reason"}   parar: uma trava pede mais um turno
  {}                                   nada a dizer (antes: segue o fluxo normal de permissão)

Nunca sai `"allow"`: isso aprovaria a ferramenta sem perguntar ao dono.

Quem despacha para as travas do `travas.json` é o miolo comum aos harnesses, `agents/comum/travas.py`. Nome de
ferramenta: `run_command` vira Bash, `write_file` vira Write, `edit_file` vira Edit; as outras não têm trava.

Além das travas, `antes` recusa a escrita no que o `edit` do `agents/permissions/deny.json` nega com curinga no meio
do caminho: o agy ignora em silêncio regra com curinga, e este é o único lugar que a segura.

Falha em `antes` (entrada que não se lê ou exceção) sai com código diferente de 0 e sem stdout: o agy deixa passar
quando o hook falha, e o comando registrado troca essa saída por um deny. Em `depois` e em `parar`, a falha vira `{}`.
"""

import importlib.machinery
import importlib.util
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
DENY_FILE = os.path.join(HERE, "..", "..", "permissions", "deny.json")
# Ferramenta do agy → (nome que as travas conhecem, argumento de onde sai o comando ou o caminho).
TOOLS = {"run_command": ("Bash", "CommandLine"), "write_file": ("Write", "Path"), "edit_file": ("Edit", "Path")}
CURINGA = re.compile(r"[*?\[{]")
SEM_DENY = "Não deu para ler o agents/permissions/deny.json: sem ele, nenhuma escrita passa. Avise o dono."
NEGADO = "O deny.json não deixa escrever neste caminho (%s). Deixe o arquivo como está e avise o dono."


def load_miolo():
    """`agents/comum/travas.py`, por caminho: o `python3 -I` tira a pasta do script do `sys.path`."""
    sys.dont_write_bytecode = True
    path = os.path.join(HERE, "..", "..", "comum", "travas.py")
    loader = importlib.machinery.SourceFileLoader("travas_comum", path)
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("travas_comum", loader))
    loader.exec_module(module)
    return module


def texto(valor, nome):
    if not isinstance(valor, str) or not valor or "\0" in valor:
        raise ValueError("evento sem " + nome)
    return valor


def pasta_da_sessao(data):
    cwd = data.get("cwd")
    if not cwd:
        workspaces = data.get("workspacePaths")
        cwd = workspaces[0] if isinstance(workspaces, list) and workspaces else None
    if not os.path.isabs(texto(cwd, "cwd")):
        raise ValueError("cwd relativo")
    return cwd


def absolute(path, cwd):
    return os.path.normpath(os.path.join(cwd, os.path.expanduser(path)))


def claude_call(data):
    """(tool_name, tool_input, cwd) com que o Claude Code chamaria as travas, ou None para ferramenta sem trava.
    Ferramenta com trava e argumento que não se lê é erro."""
    call = data["toolCall"]
    name = texto(call["name"], "toolCall.name")
    if name not in TOOLS:
        return None
    tool, key = TOOLS[name]
    args = call["args"]
    value = texto(args[key], key)
    cwd = pasta_da_sessao(data)
    if tool != "Bash":
        return tool, {"file_path": absolute(value, cwd)}, cwd
    where = args.get("Cwd")
    return tool, {"command": value}, absolute(where, cwd) if isinstance(where, str) and where else cwd


def glob_regex(pattern):
    """Glob de caminho: `**/` casa zero ou mais pastas, `*` e `?` ficam dentro de um nome."""
    out, i = [], 0
    while i < len(pattern):
        ch = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
            continue
        if pattern.startswith("**", i):
            out.append(".*")
            i += 2
            continue
        end = pattern.find("}" if ch == "{" else "]", i + 2) if ch in "{[" else -1
        if ch == "*":
            out.append("[^/]*")
        elif ch == "?":
            out.append("[^/]")
        elif ch == "{" and end > 0:
            out.append("(?:%s)" % "|".join(re.escape(item) for item in pattern[i + 1:end].split(",")))
            i = end
        elif ch == "[" and end > 0:
            body = pattern[i + 1:end]
            body = "^" + body[1:] if body.startswith("!") else body
            out.append("[%s]" % body.replace("\\", "\\\\"))
            i = end
        else:
            out.append(re.escape(ch))
        i += 1
    return re.compile("".join(out) + r"\Z", re.S)


def variants(entry):
    """A entrada do deny como caminho absoluto, e com o trecho fixo do começo resolvido (o vault pode ser link)."""
    if entry.startswith("~/"):
        pattern = os.path.expanduser("~") + entry[1:]
    elif entry.startswith("//"):
        pattern = entry[1:]
    elif entry.startswith("/"):
        pattern = entry
    else:
        pattern = "/**/" + (entry[2:] if entry.startswith("./") else entry)
    parts = pattern.split("/")
    fixed = next((n for n, part in enumerate(parts) if CURINGA.search(part)), len(parts))
    real = "/".join([os.path.realpath("/".join(parts[:fixed]) or "/")] + parts[fixed:])
    return {pattern, real}


def edit_entries(deny_file=None):
    """O `edit` do deny.json. Levanta quando o arquivo não se lê ou não tem essa forma."""
    with open(deny_file or DENY_FILE, encoding="utf-8") as fh:
        data = json.load(fh)
    entries = data.get("edit", []) if isinstance(data, dict) else None
    if not isinstance(entries, list) or not all(isinstance(entry, str) for entry in entries):
        raise ValueError("'edit' não é lista de textos")
    return entries


def denied_by_glob(path, entries):
    """A entrada com curinga fora de um `/**` final que casa com `path`, ou None. O caminho vale como foi pedido e
    como o destino do link, ele ou uma pasta acima."""
    candidates = []
    for current in (path, os.path.realpath(path)):
        while current != os.path.dirname(current):
            candidates.append(current)
            current = os.path.dirname(current)
    for entry in entries:
        prefix = entry[:-3] if entry.endswith("/**") else entry
        if not CURINGA.search(prefix):
            continue
        for pattern in variants(entry):
            regexes = [glob_regex(pattern)]
            if pattern.endswith("/**"):
                regexes.append(glob_regex(pattern[:-3]))
            if any(regex.match(candidate) for regex in regexes for candidate in candidates):
                return entry
    return None


def antes(data):
    call = claude_call(data)
    if call is None:
        return {}
    session = texto(data["conversationId"], "conversationId")
    tool, tool_input, _ = call
    if tool != "Bash":
        try:
            entries = edit_entries()
        except (OSError, ValueError):
            return {"decision": "deny", "reason": SEM_DENY}
        entry = denied_by_glob(tool_input["file_path"], entries)
        if entry:
            return {"decision": "deny", "reason": NEGADO % entry}
    answer = load_miolo().dispatch("PreToolUse", session, [call], call_id=str(data["toolCall"].get("id") or ""))
    if "barra" in answer:
        return {"decision": "deny", "reason": answer["barra"]}
    if "pergunta" in answer:
        return {"decision": "force_ask", "reason": answer["pergunta"]}
    return {}


def depois(data):
    call = claude_call(data)
    if call is not None:
        event = "PostToolUseFailure" if data.get("error") else "PostToolUse"
        load_miolo().dispatch(event, texto(data["conversationId"], "conversationId"), [call],
                              call_id=str(data["toolCall"].get("id") or ""))
    return {}


def parar(data):
    """Só a parada normal se segura. Com `continuationActive`, o turno já é a continuação pedida: as travas rodam
    sabendo disso, para fechar o que têm aberto, e a resposta delas não segura de novo."""
    if data.get("terminationReason") != "NO_TOOL_CALL":
        return {}
    active = bool(data.get("continuationActive"))
    answer = load_miolo().dispatch("Stop", texto(data["conversationId"], "conversationId"),
                                   [(None, {}, pasta_da_sessao(data))], stop_active=active)
    if "bloqueia" in answer and not active:
        return {"decision": "continue", "reason": answer["bloqueia"]}
    return {}


MODES = {"antes": antes, "depois": depois, "parar": parar}


def main(argv):
    mode = argv[0] if len(argv) == 1 else ""
    if mode not in MODES:
        print("uso: adaptador.py antes|depois|parar", file=sys.stderr)
        return 2
    try:
        data = json.loads(sys.stdin.buffer.read())
        if not isinstance(data, dict):
            raise ValueError("o evento não é um objeto")
        response = json.dumps(MODES[mode](data))
    except Exception as error:
        if mode == "antes":
            print("adaptador das travas falhou: %s: %s" % (type(error).__name__, error), file=sys.stderr)
            return 1
        response = "{}"
    sys.stdout.write(response)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
