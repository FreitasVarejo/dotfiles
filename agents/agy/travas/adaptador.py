#!/usr/bin/env python3
"""Adaptador das travas para o Antigravity CLI: traduz o evento dele para o JSON de hook do Claude Code.

    python3 -I adaptador.py antes|depois|parar     (o JSON do evento no stdin)

`antes` é o `PreToolUse`, `depois` o `PostToolUse` e `parar` o `Stop` do agy. A resposta sai no stdout:

  {"decision": "deny", "reason"}       antes: o deny.json ou uma trava recusou
  {"decision": "force_ask", "reason"}  antes: o `permissions.ask` ou uma trava pede a aprovação do dono
  {"decision": "continue", "reason"}   parar: uma trava pede mais um turno
  {}                                   nada a dizer (antes: segue o fluxo normal de permissão)

Nunca sai `"allow"`: isso aprovaria a ferramenta sem perguntar ao dono.

Em `antes`, primeiro vêm as regras do pi (`permissoes.ts`, no Node), sobre o comando de shell lido pelo `commands`
do `pi/extensions/travas/adaptador.py`, e o que elas não leem é o que o cabeçalho do `regras.ts` diz. Depois, as
travas do `travas.json`, pelo miolo comum aos harnesses, `agents/comum/travas.py`. A recusa ganha da pergunta. As
regras nativas do `settings.json` do agy são a segunda camada. `TOOLS` diz o nome que cada ferramenta do agy tem
para as travas; a de fora dela passa.

Falha fechada em `antes`. Comando ilegível, ou veredito que não sai (deny.json torto, Node ausente), vira deny com
o motivo. O resto (entrada que não se lê, ferramenta de arquivo sem caminho, exceção) sai com código diferente de
0 e sem stdout: o agy deixa passar quando o hook falha, e o comando registrado troca essa saída por um deny. Em
`depois` e em `parar`, a falha vira `{}`.
"""

import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
PERMISSOES = os.path.join(HERE, "permissoes.ts")
# Somado ao tempo das travas do `PreToolUse`, cabe no `timeout` que o hooks.json dá ao adaptador.
NODE_TIMEOUT = 15
TOOLS = {
    "run_command": "Bash",
    "read_file": "Read",
    "write_file": "Write",
    "write_to_file": "Write",
    "edit_file": "Edit",
    "replace_file_content": "Edit",
    "multi_replace_file_content": "Edit",
    "notebook_edit": "NotebookEdit",
    "invoke_subagent": "Agent",
}
# Ferramenta de arquivo: em qual argumento o caminho vem. Todos os presentes se conferem.
PATH_KEYS = ("Path", "TargetFile", "AbsolutePath")
REGRA = {"Read": "read", "Write": "write", "Edit": "edit", "NotebookEdit": "edit"}
NEGADO = "Barrado pela regra %s. Não há aprovação para este uso, e não o faça por outro caminho."
PERGUNTA = "Pede a aprovação do dono pela regra %s."
ILEGIVEL = "Comando que não se lê (%s): sem a leitura não há como conferir o deny.json. Escreva-o mais simples."
SEM_VEREDITO = "Não deu para conferir o agents/permissions/deny.json (%s): nada passa. Avise o dono."


class SemVeredito(Exception):
    """As regras do pi não responderam."""


def load(name, *parts):
    """Um módulo por caminho, a partir da pasta deste arquivo: o `python3 -I` a tira do `sys.path`."""
    sys.dont_write_bytecode = True
    path = os.path.join(HERE, *parts)
    loader = importlib.machinery.SourceFileLoader(name, path)
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


def load_miolo():
    return load("travas_comum", "..", "..", "comum", "travas.py")


def load_pi():
    """O adaptador das travas do pi: daqui saem o leitor do comando de shell e o caminho absoluto."""
    return load("travas_pi", "..", "..", "pi", "extensions", "travas", "adaptador.py")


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


def calls_of(data, pi):
    """(chamadas no formato do Claude Code para as travas, as mesmas para o `permissoes.ts`), vazias para a
    ferramenta que não se confere. Ferramenta conferida com argumento que não se lê é erro."""
    call = data["toolCall"]
    name = texto(call["name"], "toolCall.name")
    if name not in TOOLS:
        return [], []
    tool, args, cwd = TOOLS[name], call["args"], pasta_da_sessao(data)
    if tool == "Bash":
        command = texto(args["CommandLine"], "CommandLine")
        where = args.get("Cwd")
        where = pi.absolute(where, cwd) if isinstance(where, str) and where else cwd
        tool_input = {"command": command}
        return [(tool, tool_input, where)], [{"tool": "bash", "input": tool_input, "cwd": where}]
    if tool == "Agent":
        kind = texto(args["TypeName"], "TypeName")
        return [(tool, {"subagent_type": kind}, cwd)], [{"tool": "agent", "input": {"name": kind}, "cwd": cwd}]
    paths = [texto(args[key], key) for key in PATH_KEYS if args.get(key) not in (None, "")]
    if not paths:
        raise ValueError("%s sem %s" % (name, ", ".join(PATH_KEYS)))
    return ([(tool, {"file_path": pi.absolute(path, cwd)}, cwd) for path in paths],
            [{"tool": REGRA[tool], "input": {"path": path}, "cwd": cwd} for path in paths])


def veredito(pedidos):
    """(regra que barra ou None, regras que perguntam), pelo `permissoes.ts`."""
    node = shutil.which("node")
    if node is None:
        raise SemVeredito("não há `node` no PATH")
    try:
        done = subprocess.run([node, "--no-warnings", PERMISSOES], input=json.dumps({"calls": pedidos}),
                              capture_output=True, text=True, timeout=NODE_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as error:
        raise SemVeredito("o node não respondeu: %s" % type(error).__name__)
    try:
        answer = json.loads(done.stdout)
    except ValueError:
        answer = None
    if done.returncode != 0 or not isinstance(answer, dict) or not isinstance(answer.get("ask"), list):
        why = answer.get("erro") if isinstance(answer, dict) else None
        raise SemVeredito(why or done.stderr.strip()[-300:] or "o node saiu %d" % done.returncode)
    return answer.get("deny"), answer["ask"]


def deny(reason):
    return {"decision": "deny", "reason": reason}


def antes(data):
    pi = load_pi()
    calls, pedidos = calls_of(data, pi)
    if not calls:
        return {}
    session = texto(data["conversationId"], "conversationId")
    for pedido in pedidos:
        if pedido["tool"] == "bash":
            try:
                pedido["commands"] = list(pi.commands(pedido["input"]["command"], pedido["cwd"]))
            except pi.comando.Unreadable as error:
                return deny(ILEGIVEL % error)
    try:
        negado, perguntas = veredito(pedidos)
    except SemVeredito as error:
        return deny(SEM_VEREDITO % error)
    if negado:
        return deny(NEGADO % negado)
    answer = load_miolo().dispatch("PreToolUse", session, calls, call_id=str(data["toolCall"].get("id") or ""))
    if "barra" in answer:
        return deny(answer["barra"])
    perguntas = [PERGUNTA % regra for regra in dict.fromkeys(perguntas)]
    if "pergunta" in answer:
        perguntas.append(answer["pergunta"])
    return {"decision": "force_ask", "reason": "\n\n".join(perguntas)} if perguntas else {}


def depois(data):
    calls, _ = calls_of(data, load_pi())
    if calls:
        event = "PostToolUseFailure" if data.get("error") else "PostToolUse"
        load_miolo().dispatch(event, texto(data["conversationId"], "conversationId"), calls,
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
