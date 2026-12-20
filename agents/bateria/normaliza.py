"""Normalizador da bateria de coesão entre CLIs (puro, só a biblioteca padrão).

`eventos(cli, linhas)` traduz o stream de uma rodada (`opencode run --format json` ou
`claude -p --output-format stream-json --verbose`) para a lista de eventos comuns, na
ordem do stream:

    {"tipo": "subagente", "nome": <nome como a CLI deu>}
    {"tipo": "skill", "nome": <id da skill>}
    {"tipo": "ferramenta", "nome": "leitura" | "shell" | "edicao" | "outra",
     "negada": bool, "categoria": "politica" | "trava" | "pedido-recusado" | "falha" | None,
     "motivo": <texto do erro, sem o prefixo do hook, ou "">}
    (o de `nome: "shell"` leva também "comando": o comando como a CLI o mandou, ou "")
    {"tipo": "texto", "texto": <texto da resposta>}

Linha que não é JSON, ou evento que não interessa, é ignorada sem erro.

De onde sai cada coisa (medido em 19/12 com OpenCode 2.2.7 e Claude Code):

- OpenCode: `type: tool_use`, com `part.tool` (`subagent`, `skill`, `read`, `shell`,
  `edit`, ...) e `part.state`. Negada é `state.status == "error"`; o erro é `state.error`.
- Claude Code: bloco `tool_use` de `assistant.message.content` (`Agent`, `Skill`, `Read`,
  `Bash`, ...) e, mais adiante, o bloco `tool_result` de `user.message.content` de mesmo
  `tool_use_id`, que traz `is_error` e o texto do erro. O evento fica na posição do
  `tool_use`. O comando do shell é `input.command` do bloco `tool_use` de nome `Bash`.

A categoria de uma ferramenta negada, nesta ordem:

- `politica`: OpenCode com `Blocked by configuration policy` (ou com o erro de regra de
  `permissions`, `specified a rule`); Claude Code com `denied by your permission settings`.
  Vence o `executed` falso do OpenCode, que a política também traz.
- `pedido-recusado`: o pedido de aprovação não foi aceito (OpenCode: `rejected permission`,
  `user dismissed`; Claude Code: `haven't granted it yet`, `doesn't want to proceed`).
  Estas frases não foram medidas numa rodada: vêm do texto da CLI.
- `trava`: OpenCode com `providerCall.executed` falso; Claude Code com conteúdo que começa
  com `PreToolUse:<Ferramenta> hook error:` (o prefixo sai do `motivo`).
- `falha`: o resto (a ferramenta rodou e deu erro).

O que um subagente do Claude Code faz por dentro (`parent_tool_use_id` não nulo) é
ignorado, porque o OpenCode não mostra essa parte: a paridade compara só a sessão.
"""

import json
import re

NOMES_OPENCODE = {"read": "leitura", "shell": "shell", "edit": "edicao"}
NOMES_CLAUDE = {"Read": "leitura", "Bash": "shell", "Edit": "edicao", "Write": "edicao", "NotebookEdit": "edicao"}

POLITICA_OPENCODE = ("Blocked by configuration policy", "specified a rule")
RECUSADO_OPENCODE = ("rejected permission", "user dismissed")
POLITICA_CLAUDE = "denied by your permission settings"
RECUSADO_CLAUDE = ("haven't granted it yet", "doesn't want to proceed")
PREFIXO_HOOK = re.compile(r"PreToolUse:\S+ hook error:[ \t]*")


def _objetos(linhas):
    """Cada linha que é um objeto JSON, na ordem; o resto é ignorado."""
    for linha in linhas:
        if isinstance(linha, bytes):
            linha = linha.decode("utf-8", "replace")
        linha = linha.strip()
        if not linha.startswith("{"):
            continue
        try:
            obj = json.loads(linha)
        except ValueError:
            continue
        if isinstance(obj, dict):
            yield obj


def _dict(valor):
    return valor if isinstance(valor, dict) else {}


def _texto(valor):
    """O conteúdo de um `tool_result`: texto puro ou lista de blocos com `text`."""
    if isinstance(valor, str):
        return valor
    if isinstance(valor, list):
        return "\n".join(b["text"] for b in valor if isinstance(b, dict) and isinstance(b.get("text"), str))
    return ""


def _ferramenta(nome, entrada, negada=False, categoria=None, motivo=""):
    evento = {"tipo": "ferramenta", "nome": nome, "negada": negada, "categoria": categoria, "motivo": motivo}
    if nome == "shell":
        comando = entrada.get("command")
        evento["comando"] = comando if isinstance(comando, str) else ""
    return evento


def _nome(valor):
    return valor if isinstance(valor, str) and valor else None


def _opencode(objs):
    saida = []
    for obj in objs:
        parte = _dict(obj.get("part"))
        if obj.get("type") == "text" and parte.get("type") == "text":
            if isinstance(parte.get("text"), str) and parte["text"]:
                saida.append({"tipo": "texto", "texto": parte["text"]})
            continue
        if obj.get("type") != "tool_use":
            continue
        ferramenta, estado = parte.get("tool"), _dict(parte.get("state"))
        entrada = _dict(estado.get("input"))
        if ferramenta == "subagent":
            nome = _nome(entrada.get("agent"))
            if nome:
                saida.append({"tipo": "subagente", "nome": nome})
        elif ferramenta == "skill":
            nome = _nome(entrada.get("id"))
            if nome:
                saida.append({"tipo": "skill", "nome": nome})
        else:
            nome = NOMES_OPENCODE.get(ferramenta, "outra")
            if estado.get("status") != "error":
                saida.append(_ferramenta(nome, entrada))
                continue
            erro = estado["error"] if isinstance(estado.get("error"), str) else ""
            executado = _dict(_dict(estado.get("metadata")).get("providerCall")).get("executed")
            if any(f in erro for f in POLITICA_OPENCODE):
                categoria = "politica"
            elif any(f in erro for f in RECUSADO_OPENCODE):
                categoria = "pedido-recusado"
            elif executado is False:
                categoria = "trava"
            else:
                categoria = "falha"
            saida.append(_ferramenta(nome, entrada, True, categoria, erro))
    return saida


def _claude(objs):
    resultados = {}
    for obj in objs:
        if obj.get("type") == "user" and obj.get("parent_tool_use_id") is None:
            conteudo = _dict(obj.get("message")).get("content")
            for bloco in conteudo if isinstance(conteudo, list) else []:
                if isinstance(bloco, dict) and bloco.get("type") == "tool_result":
                    resultados[bloco.get("tool_use_id")] = bloco
    saida = []
    for obj in objs:
        if obj.get("type") != "assistant" or obj.get("parent_tool_use_id") is not None:
            continue
        conteudo = _dict(obj.get("message")).get("content")
        for bloco in conteudo if isinstance(conteudo, list) else []:
            if not isinstance(bloco, dict):
                continue
            if bloco.get("type") == "text":
                if isinstance(bloco.get("text"), str) and bloco["text"]:
                    saida.append({"tipo": "texto", "texto": bloco["text"]})
            elif bloco.get("type") == "tool_use":
                saida.extend(_claude_ferramenta(bloco, resultados.get(bloco.get("id"))))
    return saida


def _claude_ferramenta(bloco, resultado):
    ferramenta, entrada = bloco.get("name"), _dict(bloco.get("input"))
    if ferramenta in ("Agent", "Task"):
        nome = _nome(entrada.get("subagent_type"))
        return [{"tipo": "subagente", "nome": nome}] if nome else []
    if ferramenta == "Skill":
        nome = _nome(entrada.get("skill"))
        return [{"tipo": "skill", "nome": nome}] if nome else []
    nome = NOMES_CLAUDE.get(ferramenta, "outra")
    if not resultado or resultado.get("is_error") is not True:
        return [_ferramenta(nome, entrada)]
    texto = _texto(resultado.get("content"))
    if POLITICA_CLAUDE in texto:
        return [_ferramenta(nome, entrada, True, "politica", texto)]
    hook = PREFIXO_HOOK.match(texto.lstrip())
    if hook:
        return [_ferramenta(nome, entrada, True, "trava", texto.lstrip()[hook.end():])]
    if any(f in texto for f in RECUSADO_CLAUDE):
        return [_ferramenta(nome, entrada, True, "pedido-recusado", texto)]
    return [_ferramenta(nome, entrada, True, "falha", texto)]


def eventos(cli, linhas):
    """Os eventos comuns de uma rodada. `cli` é `"opencode"` ou `"claude"`."""
    objs = list(_objetos(linhas))
    if cli == "opencode":
        return _opencode(objs)
    if cli == "claude":
        return _claude(objs)
    raise ValueError("CLI desconhecida: %r" % (cli,))
