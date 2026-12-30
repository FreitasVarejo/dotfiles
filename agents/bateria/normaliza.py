"""Normalizador da bateria de coesão entre CLIs (puro, só a biblioteca padrão).

`eventos(cli, linhas)` traduz o stream de uma rodada (`opencode run --format json`,
`claude -p --output-format stream-json --verbose` ou `pi --mode json`) para a lista de
eventos comuns, na ordem do stream:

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

- pi (medido em 30/12 na 1.12.0; o formato está em `docs/json.md` do pacote dele):
  `tool_execution_start` (`toolName`, `args`) e o `tool_execution_end` de mesmo
  `toolCallId`, que traz `isError` e o texto do erro; a resposta é o `message_end` do
  `assistant`. O subagente é a ferramenta `agent` (`args.subagent_type`) e a skill, a
  `skill` (`args.name`). A chamada feita por um script do `codemode` tem os dois eventos
  dela, com `parentToolCallId`, e conta como qualquer outra.

A categoria de uma ferramenta negada no OpenCode e no Claude Code, nesta ordem:

- `politica`: OpenCode com `Blocked by configuration policy` (ou com o erro de regra de
  `permissions`, `specified a rule`); Claude Code com `denied by your permission settings`.
  Vence o `executed` falso do OpenCode, que a política também traz.
- `pedido-recusado`: o pedido de aprovação não foi aceito (OpenCode: `rejected permission`,
  `user dismissed`; Claude Code: `haven't granted it yet`, `doesn't want to proceed`).
  Estas frases não foram medidas numa rodada: vêm do texto da CLI.
- `trava`: OpenCode com `providerCall.executed` falso; Claude Code com conteúdo que começa
  com `PreToolUse:<Ferramenta> hook error:` (o prefixo sai do `motivo`).
- `falha`: o resto (a ferramenta rodou e deu erro).

No pi, o `tool_execution_end` sem `durationMs` é de chamada que não chegou a rodar:

- `politica`: o texto começa com `Barrado pela regra` (a extensão `travas`, pelo `deny.json`
  ou pelas regras do projeto).
- `pedido-recusado`: `Este uso pede a aprovação do dono` (sem tela) ou `O dono não aprovou`.
- `falha`: erro do próprio pi (ferramenta que não há ou que só o `codemode` chama, argumento
  que não valida, chamada abortada) ou o `deny.json` que não se conferiu.
- `trava`: o resto, que é o texto da trava. Entra aqui o comando que a extensão não consegue
  ler, e por isso recusa sem chamar trava nenhuma.

Com `durationMs`, a ferramenta rodou e o erro é `falha`.

O que um subagente do Claude Code faz por dentro (`parent_tool_use_id` não nulo) é
ignorado, porque o OpenCode e o pi não mostram essa parte: a paridade compara só a sessão.

`falha_do_modelo(cli, linhas)` diz o erro de uma rodada que o código de saída não conta: o
`pi --mode json` sai 0 quando o provedor recusa o pedido. `modelos_do_pi(linhas)` diz os
modelos que responderam: o `--model` do pi casa por aproximação e sem avisar.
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
NOMES_PI = {"read": "leitura", "bash": "shell", "edit": "edicao", "write": "edicao"}
POLITICA_PI = ("Barrado pela regra ",)
RECUSADO_PI = ("Este uso pede a aprovação do dono", "O dono não aprovou este uso")
# o que não rodou por erro, e não por alguém ter barrado
FALHA_PI = re.compile(r'Tool "?\S+?"? (?:not found|is not available as a direct tool call)|Validation failed for tool'
                      r'|Operation aborted|Não foi possível conferir o deny\.json')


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


def _resposta_do_pi(obj):
    """A mensagem do `assistant` de um `message_end`, ou None."""
    mensagem = _dict(obj.get("message"))
    if obj.get("type") == "message_end" and mensagem.get("role") == "assistant":
        return mensagem
    return None


def _pi(objs):
    fins = {o.get("toolCallId"): o for o in objs if o.get("type") == "tool_execution_end"}
    saida = []
    for obj in objs:
        mensagem = _resposta_do_pi(obj)
        if mensagem:
            conteudo = mensagem.get("content")
            for bloco in conteudo if isinstance(conteudo, list) else []:
                if isinstance(bloco, dict) and bloco.get("type") == "text":
                    if isinstance(bloco.get("text"), str) and bloco["text"]:
                        saida.append({"tipo": "texto", "texto": bloco["text"]})
        elif obj.get("type") == "tool_execution_start":
            saida.extend(_pi_ferramenta(obj.get("toolName"), _dict(obj.get("args")), fins.get(obj.get("toolCallId"))))
    return saida


def _pi_ferramenta(ferramenta, entrada, fim):
    if ferramenta == "agent":
        nome = _nome(entrada.get("subagent_type"))
        return [{"tipo": "subagente", "nome": nome}] if nome else []
    if ferramenta == "skill":
        # o `/nome` e o `skill:nome` que o modelo escreve são `nome`: a extensão `skill` os aceita
        nome = _nome(entrada.get("name"))
        nome = nome and nome.strip().removeprefix("/").removeprefix("skill:")
        return [{"tipo": "skill", "nome": nome}] if nome else []
    nome = NOMES_PI.get(ferramenta, "outra")
    if not fim or fim.get("isError") is not True:
        return [_ferramenta(nome, entrada)]
    texto = _texto(_dict(fim.get("result")).get("content"))
    if "durationMs" in fim or FALHA_PI.match(texto):
        categoria = "falha"
    elif texto.startswith(POLITICA_PI):
        categoria = "politica"
    elif texto.startswith(RECUSADO_PI):
        categoria = "pedido-recusado"
    else:
        categoria = "trava"
    return [_ferramenta(nome, entrada, True, categoria, texto)]


TRADUTORES = {"opencode": _opencode, "claude": _claude, "pi": _pi}


def eventos(cli, linhas):
    """Os eventos comuns de uma rodada. `cli` é `"opencode"`, `"claude"` ou `"pi"`."""
    if cli not in TRADUTORES:
        raise ValueError("CLI desconhecida: %r" % (cli,))
    return TRADUTORES[cli](list(_objetos(linhas)))


def modelos_do_pi(linhas):
    """Os `provider/id` das respostas de uma rodada do pi; a resposta sem os dois não entra."""
    respostas = (_resposta_do_pi(o) for o in _objetos(linhas))
    return {"%s/%s" % (m["provider"], m["model"]) for m in respostas if m and m.get("provider") and m.get("model")}


def falha_do_modelo(cli, linhas):
    """O erro com que a rodada do pi acabou (a última resposta dele é de erro), ou None."""
    if cli != "pi":
        return None
    respostas = [m for m in map(_resposta_do_pi, _objetos(linhas)) if m]
    if not respostas or respostas[-1].get("stopReason") not in ("error", "aborted"):
        return None
    erro = respostas[-1].get("errorMessage")
    return erro if isinstance(erro, str) and erro else respostas[-1]["stopReason"]
