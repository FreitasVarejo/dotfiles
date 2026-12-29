#!/usr/bin/env python3
"""Adaptador das travas para o pi: traduz o evento dele para o JSON de hook do Claude Code.

A extensão (`index.ts`, por `travas.ts`) manda um pedido em JSON no stdin e lê a resposta no stdout:

  {"evento": "antes",  "sessao": <id>, "cwd": <pasta>, "ferramenta": "bash|edit|write|read|...",
   "entrada": {...}, "chamada": <id da chamada>}
  {"evento": "depois", ..., "erro": <bool>}
  {"evento": "prompt", "sessao": <id>, "cwd": <pasta>, "prompt": <texto do dono>}
  {"evento": "parar",  "sessao": <id>, "cwd": <pasta>, "parada_ativa": <bool>}
  {"evento": "inicio", "sessao": <id>, "cwd": <pasta>, "origem": "startup|resume|clear|compact"}

Num subagente, o pedido leva `"agente_pid"`, o processo dele, que a trava da verificação lê.

Com `"projeto": {"raiz": <pasta>, "hooks": {...}}` rodam os hooks do projeto e não as travas, pelo
`hooks_do_projeto.py` (o docstring dele diz o protocolo e a resposta); `inicio` só vale para eles.

Com o argumento `comandos`, o pedido é {"command": <texto>, "cwd": <pasta>} e a resposta é
{"comandos": [{"words", "raw", "cwd", "redirects", "globs"}, ...]}: cada comando simples que o texto roda.
A leitura do texto (o que é comando, comentário, heredoc ou substituição) é do `agents/travas/comando.py`, e o
docstring dele diz os limites; daqui é a descida no que o comando esconde dentro de `bash -c`, `eval`, `timeout`,
`xargs`, `find -exec`, `flock`, `su -c` e `trap`. É o que `regras.ts` compara com as regras de permissão; aqui a
falha sai com código diferente de 0, porque sem a leitura não há como conferir o `deny.json`.

Não se lê, além do que o `comando.py` não lê: o que um `ssh`, `watch`, `parallel`, `systemd-run`, `script -c`,
`strace` ou outro programa que não está acima lança.

A resposta é a do miolo comum, `agents/comum/travas.py` (o docstring dele diz as formas e o que cada hook
recebe): quem decide o que fazer com uma pergunta é a extensão. Aqui o evento do pi vira chamadas no formato
do Claude Code: `bash` é Bash, `edit` é Edit, `write` é Write, com o caminho absoluto como o pi o abre.

Uma trava que falha não muda a resposta (ADR 0027), e um pedido torto responde `{}`.
"""

import glob
import importlib.machinery
import importlib.util
import itertools
import json
import os
import re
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

# Passou disto, o comando é recusado: descartar o que está lá no fundo o deixaria passar.
MAX_DEPTH = 12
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
# Por prefixo do `comando.py`, as opções que levam um argumento: as curtas (também no fim de um grupo, `-Hu x`) e
# as longas. Ele tira a opção e deixa o argumento, que sobraria como o nome do programa.
PREFIX_VALUES = {
    "sudo": ("ugCDhprtURT", {"--user", "--group", "--close-from", "--chdir", "--host", "--prompt", "--role", "--type",
                             "--other-user", "--command-timeout", "--chroot"}),
    "doas": ("uCa", set()),
    # O `-S` não entra: o argumento dele é o começo do comando.
    "env": ("uCa", {"--unset", "--chdir", "--argv0"}),
    "exec": ("a", set()),
    "nice": ("n", {"--adjustment"}),
    "time": ("of", {"--output", "--format"}),
}
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
# Uma palavra que é só uma substituição entre aspas, no texto limpo pelo `comando.py`.
ALONE = re.compile("\x02\\d+\x02")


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


def unprefixed(words):
    """O que sobra de `words` depois dos prefixos, das opções deles e dos argumentos delas. Um prefixo sem nada
    depois é o próprio comando (`sudo -u x env`)."""
    i = last = 0
    while i < len(words):
        if ASSIGNMENT.match(words[i]):
            i += 1
            continue
        name = os.path.basename(words[i])
        if name not in comando.PREFIXES:
            break
        letters, longs = PREFIX_VALUES.get(name, ("", set()))
        last = i
        i += 1
        while i < len(words) and (words[i].startswith("-") or words[i].isdigit()):
            option = words[i]
            i += 1
            if option == "--":
                break
            if option in longs:
                i += 1
            elif not option.startswith("--"):
                for at, letter in enumerate(option[1:], 1):
                    if letter in letters:
                        i += at == len(option) - 1
                        break
    return words[i:] if i < len(words) else words[last:]


# Por comando que lança outro: as opções curtas e as longas que levam um argumento.
LAUNCHERS = {
    "flock": ("wE", {"--timeout", "--wait", "--conflict-exit-code"}),
    "su": ("gGsw", {"--group", "--supp-group", "--shell", "--whitelist-environment"}),
    "runuser": ("ugGsw", {"--user", "--group", "--supp-group", "--shell", "--whitelist-environment"}),
}


def operands_at(args, letters, longs):
    """Onde acabam as opções do começo de `args`, com os argumentos delas; o `--` fica para trás."""
    i = 0
    while i < len(args) and args[i].startswith("-") and len(args[i]) > 1:
        option = args[i]
        i += 1
        if option == "--":
            break
        if option in longs:
            i += 1
        elif not option.startswith("--"):
            for at, letter in enumerate(option[1:], 1):
                if letter in letters:
                    i += at == len(option) - 1
                    break
    return i


def scripts(args):
    """O texto de cada `-c` e `--command` entre `args`."""
    found = []
    for i, word in enumerate(args):
        short = re.match(r"^-[A-Za-z]*?c(.*)$", word, re.S)
        if word.startswith(("--command=", "--session-command=")):
            found.append(word.split("=", 1)[1])
        elif short and short[1]:
            found.append(short[1])
        elif (short or word in ("--command", "--session-command")) and i + 1 < len(args):
            found.append(args[i + 1])
    return found


def launched(name, args):
    """(textos que um shell rodaria, comandos já em palavras) que `flock`, `su`, `runuser` e `trap` lançam."""
    if name == "trap":
        operands = [a for a in args if a == "-" or not a.startswith("-")]
        return (operands[:1] if len(operands) > 1 and operands[0] != "-" else []), []
    letters, longs = LAUNCHERS[name]
    i = operands_at(args, letters, longs)
    if name == "flock":
        i += 1  # o arquivo ou a pasta que se trava
        i += args[i:i + 1] == ["--"]
    elif name == "su" or not any(re.match(r"^(-[A-Za-z]*u|--user(=|$))", a) for a in args[:i]):
        return scripts(args), []
    rest = args[i:]
    if not rest:
        return [], []
    # `flock <arquivo> -c <texto>`; o `-c` de depois do comando é dele (`grep -c`).
    return (scripts(rest[:2]), []) if rest[0].startswith("-") else ([], [rest])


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
    prefixes, words = comando.strip_keywords(prefixes, words)
    raw = [p for p in prefixes if not ASSIGNMENT.match(p)] + words
    yield {"words": words, "raw": raw, "cwd": cwd, "redirects": redirects,
           "globs": expansions(words + redirects, cwd)}
    # `nohup env`, `time env`: cada prefixo também é um comando.
    for at, word in enumerate(raw[1:len(raw) - len(words) + 1], 1):
        if os.path.basename(word) in comando.PREFIXES:
            yield {"words": [], "raw": raw[at:], "cwd": cwd, "redirects": [], "globs": {}}
    rest = unprefixed(raw)
    if depth >= MAX_DEPTH and (words or rest):
        raise comando.Unreadable("comando dentro de comando além do que se lê")
    if rest and rest != words:
        yield from records([], rest, cwd, redirects, depth + 1)
    if not words:
        return
    name = os.path.basename(words[0])
    if name in SHELLS:
        # O script do `-c`, ou o que um `<<<` entrega.
        script = shell_script(words[1:])
        for text in [script] if script else redirects:
            yield from commands(text, cwd, depth + 1)
    elif name in ("sudo", "doas"):
        # Sem comando, `-s` e `-i` abrem um shell, que lê o here-string.
        if any(re.match(comando.SHELL_FLAG + "$", w) for w in words[1:]):
            for text in redirects:
                yield from commands(text, cwd, depth + 1)
    elif name == "eval":
        yield from commands(" ".join(words[1:]), cwd, depth + 1)
    elif name in ("flock", "su", "runuser", "trap"):
        texts, lists = launched(name, words[1:])
        # Sem `-c`, `su` e `runuser` abrem um shell, que lê o here-string.
        if not texts and not lists and name in ("su", "runuser"):
            texts = redirects
        for text in texts:
            yield from commands(text, cwd, depth + 1)
        for listed in lists:
            yield from records([], listed, cwd, [], depth + 1)
    elif name in WRAPPERS:
        yield from records([], wrapped(name, words[1:]), cwd, [], depth + 1)
    elif name == "find":
        for i, word in enumerate(words):
            if word in ("-exec", "-execdir", "-ok", "-okdir"):
                yield from records([], words[i + 1:], cwd, [], depth + 1)


def erased(tokens):
    """As palavras que o comando pode ter quando uma substituição não devolve nada: colada, ela some de dentro da
    palavra (`env$(true)`); solta, some com a palavra, cada uma ou não (`timeout $(echo 5) $(x) git push`)."""
    bare = [i for i, w in enumerate(tokens) if comando.BARE.fullmatch(w)]
    if len(bare) <= 6:
        drops = [set(c) for n in range(len(bare) + 1) for c in itertools.combinations(bare, n)]
    else:  # muitas: todas, e todas menos uma
        drops = [set(bare)] + [set(bare) - {i} for i in bare]
    for drop in drops:
        yield ["$()" if i in bare or ALONE.fullmatch(w) else comando.PLACE.sub("", w)
               for i, w in enumerate(tokens) if i not in drop]


def commands(text, cwd, depth=0):
    inners = []
    clean = comando.clean(text, inners)
    place = comando.PLACE
    seen = set()

    def read(source, where, depth):
        for cmd in comando.split(source, where):
            parts = [[comando.restore(w) for w in part] for part in (cmd.prefixes, cmd.words, cmd.redirects)]
            inside = [int(n) for part in parts for word in part for n in place.findall(word)]
            prefixes, words, redirects = [[place.sub("$()", w) for w in part] for part in parts]
            yield from records(prefixes, words, cmd.cwd, redirects, depth)
            if inside:
                targets = [place.sub("", w) for w in parts[2]]
                for variant in erased(parts[0] + parts[1]):
                    more, rest = comando.strip_prefixes(variant)
                    yield from records(more, rest, cmd.cwd, [t for t in targets if t], depth)
            for n in inside:
                seen.add(n)
                if depth >= MAX_DEPTH:
                    raise comando.Unreadable("comando dentro de comando além do que se lê")
                yield from read(inners[n], cmd.cwd, depth + 1)

        # A pasta também muda sem o que as substituições poriam: `cd $(true)` vai para a home.
        if place.search(source):
            for cmd in comando.split(place.sub("", source), where):
                parts = [[comando.restore(w) for w in part] for part in (cmd.prefixes, cmd.words, cmd.redirects)]
                yield from records(parts[0], parts[1], cmd.cwd, parts[2], depth)

    yield from read(clean, cwd, depth)
    for n, inner in enumerate(inners):
        if n not in seen:
            yield from read(inner, cwd, depth + 1)


# Ferramenta do pi → nome que as travas e os hooks conhecem; as outras vão com o nome do pi (MCP).
TOOL_NAMES = {"bash": "Bash", "edit": "Edit", "write": "Write", "read": "Read", "grep": "Grep",
              "find": "Glob", "ls": "LS", "web_fetch": "WebFetch"}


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
    if isinstance(request.get("agente_pid"), int):
        extra = {"agente_pid": request["agente_pid"]}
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
