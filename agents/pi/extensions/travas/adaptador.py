#!/usr/bin/env python3
"""Adaptador das travas para o pi: traduz o evento dele para o JSON de hook do Claude Code.

A extensão (`index.ts`, por `travas.ts`) manda um pedido em JSON no stdin e lê a resposta no stdout:

  {"evento": "antes",  "sessao": <id>, "cwd": <pasta>, "ferramenta": "bash|edit|write|read|...",
   "entrada": {...}, "chamada": <id da chamada>}
  {"evento": "depois", ..., "erro": <bool>}
  {"evento": "prompt", "sessao": <id>, "cwd": <pasta>, "prompt": <texto do dono>}
  {"evento": "parar",  "sessao": <id>, "cwd": <pasta>, "parada_ativa": <bool>}
  {"evento": "inicio", "sessao": <id>, "cwd": <pasta>, "origem": "startup|resume|clear|compact"}

Com `"projeto": {"raiz": <pasta>, "hooks": {...}}` rodam os hooks do projeto e não as travas, pelo
`hooks_do_projeto.py` (o docstring dele diz o protocolo e a resposta); `inicio` só vale para eles.

Com o argumento `comandos`, o pedido é {"command": <texto>, "cwd": <pasta>} e a resposta é
{"comandos": [{"words", "raw", "cwd", "redirects", "globs"}, ...]}: cada comando simples que o texto roda,
lido pelo `agents/travas/comando.py`, inclusive o que ele esconde dentro de `bash -c`, `eval`, `timeout`,
`xargs`, `find -exec`, `$(...)` e um heredoc que um shell lê. É o que `regras.ts` compara com as regras de
permissão; aqui a falha sai com código diferente de 0, porque sem a leitura não há como conferir o
`deny.json`.

Antes do `comando.py`, o texto perde o que ele leria errado: o comentário (ele corta a linha em qualquer `#`,
e junta as linhas antes), a continuação de linha, o `$'...'` e o corpo dos heredocs, que é dado.

Não se lê: o texto que chega a um shell por um `|`, o que um `ssh`, `watch` ou `parallel` roda, e um script em
arquivo.

A resposta é a do miolo comum, `agents/comum/travas.py` (o docstring dele diz as formas e o que cada hook
recebe): quem decide o que fazer com uma pergunta é a extensão. Aqui o evento do pi vira chamadas no formato
do Claude Code: `bash` é Bash, `edit` é Edit, `write` é Write, com o caminho absoluto como o pi o abre.

Uma trava que falha não muda a resposta (ADR 0027), e um pedido torto responde `{}`.
"""

import glob
import importlib.machinery
import importlib.util
import json
import os
import re
import shlex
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


comando = load("comando", "..", "..", "..", "travas", "comando.py")

MAX_DEPTH = 4
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
# Comando que roda outro: as opções dele que levam um argumento à parte. O `comando.py` já tira os prefixos dele
# (`sudo`, `nice`, `env`…), que não entram aqui.
WRAPPERS = {
    "timeout": {"-s", "--signal", "-k", "--kill-after"},
    "stdbuf": {"-i", "-o", "-e"},
    "setsid": set(),
    "noglob": set(),
    "ionice": {"-c", "-n", "-p"},
    "xargs": {"-n", "-P", "-I", "-d", "-L", "-s", "-a", "-E"},
}
# Opção de um prefixo que o `comando.py` tira sem o argumento dela, que sobra como primeira palavra.
PREFIX_ARGS = {"-u", "-g", "-C", "-D", "-h", "-p", "-r", "-t", "-U", "--unset", "--chdir", "--user"}
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
# Palavra do shell que vem colada no comando de um `for`, `if`, `while`, `coproc` ou grupo.
KEYWORDS = {"!", "{", "if", "then", "else", "elif", "while", "until", "do", "coproc"}
HEREDOC = re.compile(r"""<<(-?)[ \t]*(?:'([^'\n]*)'|"([^"\n]*)"|(\\?)([^\s;&|<>()'"`]+))""")
ANSI_QUOTE = re.compile(r"\$'((?:\\.|[^'\\])*)'", re.S)
# Guardam, no texto limpo, um `#` que não abre comentário e o lugar de um `$(...)` que estava entre aspas.
HASH = "\x01"
PLACE = re.compile("\x02(\\d+)\x02")
SHELL_LINE = re.compile(r"(?:^|[\s;&|(/])(?:(?:ba|z|da|k)?sh|ssh|source|eval)(?=[\s;&|<)]|$)")


class Unreadable(ValueError):
    """O shell também recusaria o comando, ou a leitura não o alcança."""


def scan(text, inners, i=0, close=None):
    """Lê `text` a partir de `i` até `close` fora de aspas (`)` ou crase) ou até o fim: (texto limpo, onde parou).

    O `$(...)` e a crase entre aspas vão para `inners` e deixam no lugar um marcador, para serem lidos com a
    pasta do comando que os contém; fora de aspas ficam onde estão.
    """
    out, pending, quote, depth, line = [], [], None, 0, 0

    def place(body):
        inners.append(body)
        return "\x02%d\x02" % (len(inners) - 1)

    while i < len(text):
        ch = text[i]
        if quote == "'":
            quote = None if ch == "'" else quote
            out.append(ch.replace("#", HASH))
        elif ch == "\\":
            if text[i + 1:i + 2] != "\n":
                out.append(text[i:i + 2].replace("#", HASH))
            i += 2
            continue
        elif text.startswith("$((", i) or (quote is None and text.startswith("((", i)):
            end = text.find("))", i + 2)
            if end < 0:
                raise Unreadable("conta sem fechar")
            out.append("0")
            i = end + 2
            continue
        elif text.startswith("$(", i):
            body, i = scan(text, inners, i + 2, ")")
            out.append(place(body) if quote else "$(%s)" % body)
            continue
        elif quote == '"' and ch == "`":
            body, i = scan(text, inners, i + 1, "`")
            out.append(place(body))
            continue
        elif ch == '"':
            quote = None if quote else '"'
            out.append(ch)
        elif quote:
            out.append(ch.replace("#", HASH))
        elif ch == close and not depth:
            return "".join(out), i + 1
        elif text.startswith("$'", i) and ANSI_QUOTE.match(text, i):
            found = ANSI_QUOTE.match(text, i)
            out.append("'%s'" % found[1].replace("\\'", "").replace("#", HASH))
            i = found.end()
            continue
        elif ch == "'":
            quote = "'"
            out.append(ch)
        elif ch == "#" and (not out or out[-1][-1] in " \t\n;&|()<>"):
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
            continue
        elif text.startswith("<<<", i):
            out.append("<<<")
            i += 3
            continue
        elif text.startswith("<<", i) and HEREDOC.match(text, i):
            found = HEREDOC.match(text, i)
            quoted = found[2] is not None or found[3] is not None or bool(found[4])
            pending.append((next(g for g in (found[2], found[3], found[5]) if g is not None), bool(found[1]), quoted))
            out.append(" ")
            i = found.end()
            continue
        elif ch == "\n":
            owner = "".join(out[line:])
            for delimiter, tabs, quoted in pending:
                body, i = heredoc_body(text, i + 1, delimiter, tabs)
                i -= 1
                if SHELL_LINE.search(owner):
                    out.append("\n" + scan(body, inners)[0])
                elif not quoted:
                    out.extend(" " + place(inner) for inner in expanded(body, inners))
            pending = []
            out.append("\n")
            line = len(out)
        else:
            depth += {"(": 1, ")": -1}.get(ch, 0) if close == ")" else 0
            out.append(ch.replace("#", HASH))
        i += 1
    if quote or close:
        raise Unreadable("aspas ou parêntese sem fechar")
    return "".join(out), i


def heredoc_body(text, start, delimiter, tabs):
    """(corpo, onde começa o que vem depois da linha do delimitador)."""
    at = start
    while at < len(text):
        end = text.find("\n", at)
        end = len(text) if end < 0 else end
        current = text[at:end]
        if (current.lstrip("\t") if tabs else current) == delimiter:
            return text[start:at], end + 1
        at = end + 1
    return text[start:], len(text)


def expanded(body, inners):
    """Os comandos que o shell roda ao expandir o corpo de um heredoc sem aspas no delimitador."""
    found, i = [], 0
    while i < len(body):
        if body[i] == "\\":
            i += 2
        elif body.startswith("$(", i) and not body.startswith("$((", i):
            inner, i = scan(body, inners, i + 2, ")")
            found.append(inner)
        elif body[i] == "`":
            inner, i = scan(body, inners, i + 1, "`")
            found.append(inner)
        else:
            i += 1
    return found


def shell_script(args):
    """O texto que `bash -c <texto>` roda, ou None."""
    i, inline = 0, False
    while i < len(args):
        word = args[i]
        if word == "-":
            i += 1
            continue
        if len(word) < 2 or word[0] not in "-+":
            return word if inline else None
        if word.startswith("--"):
            i += 2 if word in ("--rcfile", "--init-file") else 1
            continue
        inline = inline or (word[0] == "-" and "c" in word)
        # `-o` e `-O` levam o argumento na palavra seguinte, mesmo juntos (`-euo pipefail`).
        i += 1 + word.count("o") + word.count("O")
    return None


def wrapped(name, args):
    """O comando que `name` roda: os argumentos sem as opções dele (e sem a duração do `timeout`)."""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in WRAPPERS[name] else 1
    return args[i + 1 if name == "timeout" else i:]


def expansions(words, cwd):
    """{palavra com curinga: arquivos que ela pega}."""
    found = {}
    for word in words:
        if not re.search(r"[*?[]", word):
            continue
        pattern = os.path.expanduser(word.replace("${HOME}", "~").replace("$HOME", "~"))
        matched = glob.glob(pattern, root_dir=cwd if os.path.isdir(cwd) else None)[:200]
        if matched:
            found[word] = matched
    return found


def records(prefixes, words, cwd, redirects, depth):
    """O comando simples e os que ele roda por dentro."""
    while words and words[0] in KEYWORDS | {"function"}:
        more, words = comando.strip_prefixes(words[2 if words[0] == "function" else 1:])
        prefixes = prefixes + more
    raw = [p for p in prefixes if not ASSIGNMENT.match(p)] + words
    yield {"words": words, "raw": raw, "cwd": cwd, "redirects": redirects,
           "globs": expansions(words + redirects, cwd)}
    # `nohup env`, `time env`: cada prefixo também é um comando.
    for at, word in enumerate(raw[1:len(raw) - len(words) + 1], 1):
        if os.path.basename(word) in comando.PREFIXES:
            yield {"words": [], "raw": raw[at:], "cwd": cwd, "redirects": [], "globs": {}}
    if depth >= MAX_DEPTH or not words:
        return
    name = os.path.basename(words[0])
    if prefixes and prefixes[-1] in PREFIX_ARGS:
        yield from records([], words[1:], cwd, [], depth + 1)
    if name in SHELLS:
        # O script do `-c`, ou o que um `<<<` entrega.
        script = shell_script(words[1:])
        for text in [script] if script else redirects:
            yield from commands(text, cwd, depth + 1)
    elif name == "eval":
        yield from commands(" ".join(words[1:]), cwd, depth + 1)
    elif name in WRAPPERS:
        yield from records([], wrapped(name, words[1:]), cwd, [], depth + 1)
    elif name == "find":
        for i, word in enumerate(words):
            if word in ("-exec", "-execdir", "-ok", "-okdir"):
                yield from records([], words[i + 1:], cwd, [], depth + 1)


def commands(text, cwd, depth=0):
    inners = []
    clean = scan(text, inners)[0]
    seen = set()

    def read(source, where, depth):
        lexer = shlex.shlex(source.replace("\n", " ; ").replace("`", " ; "), posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        list(lexer)  # o `comando.py` engole as aspas sem fechar e devolve só o começo: aqui isso é erro
        for cmd in comando.simple_commands(source, where):
            parts = [[w.replace(HASH, "#") for w in part] for part in (cmd.prefixes, cmd.words, cmd.redirects)]
            inside = [int(n) for part in parts for word in part for n in PLACE.findall(word)]
            prefixes, words, redirects = [[PLACE.sub("$()", w) for w in part] for part in parts]
            yield from records(prefixes, words, cmd.cwd, redirects, depth)
            for n in inside:
                seen.add(n)
                if depth < MAX_DEPTH:
                    yield from read(inners[n], cmd.cwd, depth + 1)

    yield from read(clean, cwd, depth)
    for n, inner in enumerate(inners):
        if n not in seen:
            yield from read(inner, cwd, MAX_DEPTH)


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
    return {"antes": "PreToolUse", "parar": "Stop", "prompt": "UserPromptSubmit", "inicio": "SessionStart"}.get(event)


def handle(request, spec=None, travas_dir=None):
    """O pedido da extensão → a resposta do miolo, carregado só aqui: ler um comando não depende dele."""
    event = hook_event(request)
    session = request.get("sessao")
    if not event or not isinstance(session, str) or not session:
        return {}
    cwd = request.get("cwd") or os.getcwd()
    calls = [(None, {}, cwd)] if event in ("Stop", "UserPromptSubmit", "SessionStart") else claude_calls(request)
    extra = {"prompt": str(request.get("prompt") or "")} if event == "UserPromptSubmit" else None
    miolo = load("travas_comum", "..", "..", "..", "comum", "travas.py")
    project = request.get("projeto")
    if project is not None:
        extra = dict(extra or {})
        if event == "Stop":
            extra["stop_hook_active"] = bool(request.get("parada_ativa"))
        elif event == "SessionStart":
            extra["source"] = str(request.get("origem") or "startup")
        elif event != "UserPromptSubmit":
            extra["tool_use_id"] = str(request.get("chamada") or "")
        hooks = load("hooks_do_projeto", "hooks_do_projeto.py")
        return hooks.dispatch(miolo, event, session, calls, project["hooks"], project["raiz"], extra)
    return miolo.dispatch(event, session, calls, spec, travas_dir or miolo.TRAVAS_DIR,
                          call_id=str(request.get("chamada") or ""), stop_active=bool(request.get("parada_ativa")),
                          extra=extra)


def main():
    if sys.argv[1:] == ["comandos"]:
        request = json.load(sys.stdin)
        json.dump({"comandos": list(commands(request["command"], request.get("cwd") or None))}, sys.stdout,
                  ensure_ascii=False)
        return
    try:
        request = json.load(sys.stdin)
        response = handle(request) if isinstance(request, dict) else {}
    except Exception:  # a trava que falha não barra
        response = {}
    json.dump(response, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
