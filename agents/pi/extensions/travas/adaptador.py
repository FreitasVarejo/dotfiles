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
`xargs`, `find -exec`, `flock`, `su -c`, `trap`, `$(...)`, uma conta `$((...))` e um heredoc que um shell lê. É
o que `regras.ts` compara com as regras de permissão; aqui a falha sai com código diferente de 0, porque sem a
leitura não há como conferir o `deny.json`. Na dúvida entre conta e comando, o texto é lido como comando.

Antes do `comando.py`, o texto perde o que ele leria errado: o comentário (ele corta a linha em qualquer `#`,
e junta as linhas antes), a continuação de linha, o `$'...'` e o corpo dos heredocs, que é dado.

Não se lê: o que só a execução sabe (o nome ou o argumento que vem de uma variável ou da saída de um comando,
`$(echo git) push`), o texto que chega a um shell por um `|`, o que um `ssh`, `watch`, `parallel`,
`systemd-run`, `script -c`, `strace` ou outro programa que não está acima lança, a crase dentro de crase, e um
script em arquivo.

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
# Palavra do shell que vem colada no comando de um `for`, `if`, `while`, `coproc` ou grupo.
KEYWORDS = {"!", "{", "if", "then", "else", "elif", "while", "until", "do", "coproc"}
HEREDOC = re.compile(r"""<<(-?)[ \t]*(?:'([^'\n]*)'|"([^"\n]*)"|(\\?)([^\s;&|<>()'"`]+))""")
ANSI_QUOTE = re.compile(r"\$'((?:\\.|[^'\\])*)'", re.S)
# Guardam, no texto limpo, um `#` que não abre comentário e o lugar de um `$(...)`: `\x02` o que estava entre
# aspas, `\x03` o solto, que pode não deixar palavra nenhuma.
HASH = "\x01"
PLACE = re.compile("[\x02\x03](\\d+)[\x02\x03]")
BARE = re.compile("\x03\\d+\x03")
ALONE = re.compile("\x02\\d+\x02")
# `case` e `esac` em posição de comando; o `)` e o `(` de um padrão vêm depois de `in`, `;;` ou `;&`.
CASE = re.compile(r"(?:^|[;&|(){\n]|\b(?:then|do|else)\s)\s*case\s")
ESAC = re.compile(r"(?:^|[;&|)\n]|\bin\s)\s*esac\b")
PATTERN = re.compile(r"(?:\bin|;;|;&)\s*$")
# Dois operandos seguidos: o texto dentro de `((` não é uma conta.
ADJACENT = re.compile(r"""[\w)\]}\x02\x03]\s+[\w({$\x02\x03"']""")
QUOTED = re.compile(r"""'[^']*'|"(?:\\.|[^"\\])*\"""")
# As opções do `sudo` e do `doas` (com o argumento, quando levam um) e as que abrem um shell (`-s`, `-iu x`).
OPTION = r"(?:\s+-[A-Za-z]*[ugCDhprtUR]\s+[^-\s<>]\S*|\s+-\S+)"
SHELL_FLAG = r"(?:-[A-Za-z]*[si][A-Za-z]*|--shell|--login)"
# A linha dona de um heredoc que um shell lê: um shell nela; `su` e `runuser` como comando e sem um `-c` ou `--`
# (aí quem lê é o comando deles); ou `sudo -s`/`-i` sem comando depois.
SHELL_LINE = re.compile(
    r"(?:^|[\s;&|(/])(?:(?:ba|z|da|k)?sh|ssh|source|eval)(?=[\s;&|<)]|$)"
    r"|(?:^|[;&|(])\s*(?:(?:sudo|doas|nohup|exec|env)\s+(?:-\S+\s+)*)?(?:su|runuser)(?=[\s;&|<)]|$)"
    r"(?![^;&|\n]*\s(?:-[A-Za-z]*c|--command|--)(?=[\s='\"]|$))"
    r"|(?:^|[\s;&|(/])(?:sudo|doas)" + OPTION + r"*?\s+" + SHELL_FLAG + r"(?:(?<=[ugCDhprtUR])\s+[^-\s<>]\S*)?"
    r"(?=" + OPTION + r"*\s*(?:[<>;&|)]|$))")


class Unreadable(ValueError):
    """O shell também recusaria o comando, ou a leitura não o alcança."""


def arithmetic_end(text, at):
    """Onde acaba a conta que o `((` de `at` abre, ou None quando o segundo `(` não fecha colado no primeiro: aí
    são dois comandos, como em `((a); (b))`."""
    depth, quote, i = 0, None, at
    while i < len(text):
        ch = text[i]
        if ch == "\\" and quote != "'":
            i += 2
            continue
        if quote:
            quote = None if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 1:
                return i + 2 if text[i + 1:i + 2] == ")" else None
        i += 1
    return None


def open_cases(out):
    """Quantos `case` estão sem `esac` no texto já lido."""
    bare = QUOTED.sub("''", "".join(out))
    return max(0, len(CASE.findall(bare)) - len(ESAC.findall(bare)))


def scan(text, inners, i=0, close=None, arithmetic=False):
    """Lê `text` a partir de `i` até `close` fora de aspas (`)` ou crase) ou até o fim: (texto limpo, onde parou).

    O `$(...)` e a crase vão para `inners` e deixam no lugar um marcador, para serem lidos com a pasta do comando
    que os contém sem o partir em dois. O corpo de uma conta vai junto, lido como comando: o que o shell executa
    lá dentro aparece, e nele `<<` é deslocamento e `#` não é comentário.
    """
    out, pending, quote, depth, line = [], [], None, 0, 0
    cases = []  # a profundidade de parênteses em que cada `case` aberto começou

    def place(body, quoted):
        inners.append(body)
        mark = "\x02" if quoted else "\x03"
        return "%s%d%s" % (mark, len(inners) - 1, mark)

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
        elif (text.startswith("$((", i) or (quote is None and text.startswith("((", i))) and arithmetic_end(
                text, text.index("((", i)):
            start, end = text.index("((", i) + 2, arithmetic_end(text, text.index("((", i))
            body = text[start:end - 2]
            clean = scan(body, inners, arithmetic=True)[0]
            # De uma conta só as substituições rodam; na dúvida de ser conta, o texto todo se lê como comando.
            read = [clean] if ADJACENT.search(clean) else [m[0] for m in PLACE.finditer(clean)]
            # Na conta, aspas não seguram o `$(...)`.
            if "'" in body or '"' in body:
                read += expanded(body, inners)
            out.append(place(" ; ".join(read), quote))
            i = end
            continue
        elif text.startswith("$(", i):
            body, i = scan(text, inners, i + 2, ")")
            out.append(place(body, quote))
            continue
        elif ch == "`" and close != "`":
            body, i = scan(text, inners, i + 1, "`")
            out.append(place(body, quote))
            continue
        elif ch == '"':
            quote = None if quote else '"'
            out.append(ch)
        elif quote:
            out.append(ch.replace("#", HASH))
        elif close == ")" and ch in "()":
            count = open_cases(out) if "case" in text else 0
            del cases[count:]
            cases += [depth] * (count - len(cases))
            pattern = count and depth == cases[-1] and (ch == ")" or PATTERN.search("".join(out)))
            if not pattern:
                if ch == ")" and not depth:
                    return "".join(out), i + 1
                depth += 1 if ch == "(" else -1
            out.append(ch)
        elif ch == close:
            return "".join(out), i + 1
        elif text.startswith("$'", i) and ANSI_QUOTE.match(text, i):
            found = ANSI_QUOTE.match(text, i)
            out.append("'%s'" % found[1].replace("\\'", "").replace("#", HASH))
            i = found.end()
            continue
        elif ch == "'":
            quote = "'"
            out.append(ch)
        elif ch == "#" and not arithmetic and (not out or out[-1][-1] in " \t\n;&|()<>"):
            end = text.find("\n", i)
            end = len(text) if end < 0 else end
            # Dentro da crase, o comentário acaba nela.
            tick = text.find("`", i, end) if close == "`" else -1
            i = end if tick < 0 else tick
            continue
        elif text.startswith("<<<", i):
            out.append("<<<")
            i += 3
            continue
        elif text.startswith("<<", i) and not arithmetic and HEREDOC.match(text, i):
            found = HEREDOC.match(text, i)
            quoted = found[2] is not None or found[3] is not None or bool(found[4])
            pending.append((next(g for g in (found[2], found[3], found[5]) if g is not None), bool(found[1]), quoted))
            out.append(" ")
            i = found.end()
            continue
        elif ch == "\n":
            owner = "".join(out[line:])
            for delimiter, tabs, quoted in pending:
                found = heredoc_body(text, i + 1, delimiter, tabs, close == ")")
                # Sem a linha que o fecha, pode nem ser um heredoc (`$[1<<2]`): o resto se lê como comando.
                if found is None:
                    break
                body, i = found[0], found[1] - 1
                if SHELL_LINE.search(owner):
                    out.append("\n" + scan(body, inners)[0])
                elif not quoted:
                    out.extend(" " + place(inner, False) for inner in expanded(body, inners))
            pending = []
            out.append("\n")
            line = len(out)
        else:
            out.append(ch.replace("#", HASH))
        i += 1
    if quote or close:
        raise Unreadable("aspas ou parêntese sem fechar")
    return "".join(out), i


def heredoc_body(text, start, delimiter, tabs, substitution):
    """(corpo, onde começa o que vem depois da linha do delimitador), ou None se ela não vem. Dentro de um `$(`,
    o `)` pode vir colado no delimitador."""
    at = start
    while at < len(text):
        end = text.find("\n", at)
        end = len(text) if end < 0 else end
        current = text[at:end]
        bare = current.lstrip("\t") if tabs else current
        if bare.rstrip("\r") == delimiter:
            return text[start:at], end + 1
        if substitution and bare.startswith(delimiter + ")"):
            return text[start:at], end - len(bare) + len(delimiter)
        at = end + 1
    return None


def expanded(body, inners):
    """Os comandos que o shell roda ao expandir `body`, o de um heredoc sem aspas ou o de uma conta."""
    found, i = [], 0
    while i < len(body):
        if body[i] == "\\":
            i += 2
        elif body.startswith("$(", i) and not (body.startswith("$((", i) and arithmetic_end(body, i + 1)):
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
    while words and words[0] in KEYWORDS | {"function"}:
        # `function f {` e `coproc nome {` trazem um nome antes do grupo.
        named = words[0] == "function" or (words[0] == "coproc" and words[2:3] == ["{"])
        more, words = comando.strip_prefixes(words[2 if named else 1:])
        prefixes = prefixes + more
    raw = [p for p in prefixes if not ASSIGNMENT.match(p)] + words
    yield {"words": words, "raw": raw, "cwd": cwd, "redirects": redirects,
           "globs": expansions(words + redirects, cwd)}
    # `nohup env`, `time env`: cada prefixo também é um comando.
    for at, word in enumerate(raw[1:len(raw) - len(words) + 1], 1):
        if os.path.basename(word) in comando.PREFIXES:
            yield {"words": [], "raw": raw[at:], "cwd": cwd, "redirects": [], "globs": {}}
    rest = unprefixed(raw)
    if depth >= MAX_DEPTH and (words or rest):
        raise Unreadable("comando dentro de comando além do que se lê")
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
        if any(re.match(SHELL_FLAG + "$", w) for w in words[1:]):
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
    bare = [i for i, w in enumerate(tokens) if BARE.fullmatch(w)]
    if len(bare) <= 6:
        drops = [set(c) for n in range(len(bare) + 1) for c in itertools.combinations(bare, n)]
    else:  # muitas: todas, e todas menos uma
        drops = [set(bare)] + [set(bare) - {i} for i in bare]
    for drop in drops:
        yield ["$()" if i in bare or ALONE.fullmatch(w) else PLACE.sub("", w)
               for i, w in enumerate(tokens) if i not in drop]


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
            if inside:
                targets = [PLACE.sub("", w) for w in parts[2]]
                for variant in erased(parts[0] + parts[1]):
                    more, rest = comando.strip_prefixes(variant)
                    yield from records(more, rest, cmd.cwd, [t for t in targets if t], depth)
            for n in inside:
                seen.add(n)
                if depth >= MAX_DEPTH:
                    raise Unreadable("comando dentro de comando além do que se lê")
                yield from read(inners[n], cmd.cwd, depth + 1)

        # A pasta também muda sem o que as substituições poriam: `cd $(true)` vai para a home.
        if PLACE.search(source):
            for cmd in comando.simple_commands(PLACE.sub("", source), where):
                parts = [[w.replace(HASH, "#") for w in part] for part in (cmd.prefixes, cmd.words, cmd.redirects)]
                yield from records(parts[0], parts[1], cmd.cwd, parts[2], depth)

    yield from read(clean, cwd, depth)
    for n, inner in enumerate(inners):
        if n not in seen:
            yield from read(inner, cwd, depth + 1)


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
