"""O leitor de comando de Bash que as travas dividem (não é uma trava: não entra no travas.json).

Uma trava que lê o texto de um Bash precisa saber quais comandos simples ele roda,
com que palavras e de que pasta. Este arquivo é o dono dessa leitura, para as
travas não terem cada uma a sua cópia (ADR 0028): `tasks-so-pelo-freitask`, `doctor-no-stop`,
`verificacao-no-stop`, `chave-com-aprovacao`, `push-com-aprovacao` e `merge-so-na-lista`, e o `adaptador.py` das
travas do pi. Cada um o carrega por caminho (SourceFileLoader, como o `sibling()` da `chave-com-aprovacao`) e
nunca por `import`: o `python3 -I` com que o hook roda tira a pasta do script do `sys.path`.

`simple_commands(texto, cwd)`, a entrada das travas, devolve cada comando simples como um
`Command`:

- `words`: o programa e os argumentos, já sem aspas, sem redirecionamento, sem os
  prefixos (`sudo`, `env`, `X=1`…) e sem as palavras do shell (`then`, `do`, `{`, `!`…);
- `cwd`: a pasta em que ele roda, acompanhando o `cd …` dos comandos de antes;
- `prefixes` e `redirects`: o que saiu de `words`, para quem procura um texto
  em tudo o que o comando escreve (`all_words`).

Separam comandos `;`, `&`, `&&`, `|`, `||`, `(`, `)`, a quebra de linha fora de aspas e a
crase. Antes disso o texto é lido como o shell o lê (`scan`): o comentário sai, a
continuação de linha se junta, o corpo de um heredoc é dado (o de um heredoc que um shell
lê, como `bash <<E` e `ssh host <<E`, são comandos), e o que está num `$(…)` ou numa crase,
também entre aspas duplas, num heredoc sem aspas no delimitador ou numa conta `$((…))`, sai
como comando, na pasta do comando que o contém (na dúvida entre conta e comando, o texto
é lido como comando). No lugar dele, a palavra fica com `$()` se ele estava entre aspas, e
sem nada se estava solto. A descida no que roda em outro shell (`bash -c`, `ssh host '…'`)
é de quem chama: `inner_script(words)` dá o texto a ler de novo.

Aspas, `$(` ou crase sem fechar, e substituição aninhada além de `MAX_NEST`: os comandos de
antes saem e o trecho torto não rende comando. A leitura não levanta por isso.

Não se lê: o que só a execução sabe (o nome ou o argumento que vem de uma variável ou da
saída de um comando), o texto que chega a um shell por um `|`, um script em arquivo, e a
crase dentro de crase.

Outros limites aceitos:

- o `shlex` entrega a palavra sem dizer se tinha aspas: um argumento que seja só `;`, `>`
  ou `<` entre aspas é lido como operador, e um que seja só um dígito, logo antes de um
  redirecionamento, é lido como o fd dele (`2>&1`);
- uma crase escapada ou entre aspas simples vira ` ; `: dentro de aspas, fica assim na palavra;
- o `cd` de dentro de um `( … )`, de um `if`, de um laço ou de uma função vale para os
  comandos de depois;
- quem lê um heredoc se decide pela linha que o abre (`SHELL_LINE`);
- um `<<` sem a linha que o fecha não é tratado como heredoc: o resto se lê como comando;
- um delimitador de heredoc com aspas no meio (`<<E'O'F`) não é reconhecido, e um apóstrofo
  no corpo esconde o que vem depois;
- um `#` depois de um espaço dentro de `${…}` é lido como comentário.
"""

import os
import re
import shlex
from typing import NamedTuple

SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
# Opções do ssh que levam argumento: o host é a primeira palavra que não é opção nem argumento de opção.
SSH_WITH_ARG = set("bcDEeFIiJLlmOopQRSWw")

# Palavras que só prefixam o comando de verdade (`sudo rm …`, `nice -n 5 mv …`).
PREFIXES = {"sudo", "doas", "command", "builtin", "exec", "nice", "nohup", "time", "env"}
# Por prefixo, as opções que levam o valor na palavra seguinte: as curtas (também no fim de um grupo, `-Hu x`) e
# as longas.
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

# O `shlex` entrega uma sequência de pontuação como um token só (`2>&1` vira `2`, `>&`, `1`;
# `)>` e `&&>` vêm juntos): aqui ela se parte em operadores.
OPERATOR = re.compile(r"(?P<redirect>&>>?|<<<|<<-?|<>|>>|[<>][&|]?)|(?P<separator>&&|\|\||\|&|;;&|;;|;&|[;&|()])")


# Palavra do shell que vem colada no comando de um `for`, `if`, `while`, `coproc` ou grupo.
KEYWORDS = {"!", "{", "if", "then", "else", "elif", "while", "until", "do", "coproc"}
HEREDOC = re.compile(r"""<<(-?)[ \t]*(?:'([^'\n]*)'|"([^"\n]*)"|(\\?)([^\s;&|<>()'"`]+))""")
ANSI_QUOTE = re.compile(r"\$'((?:\\.|[^'\\])*)'", re.S)
# Guardam, no texto limpo, um `#` que não abre comentário e o lugar de um `$(...)`: `\x02` o que estava entre
# aspas, `\x03` o solto, que pode não deixar palavra nenhuma.
HASH = "\x01"
PLACE = re.compile("[\x02\x03](\\d+)[\x02\x03]")
BARE = re.compile("\x03\\d+\x03")
# Guarda a quebra de linha entre aspas, que não separa comandos.
NEWLINE = "\x04"
# Fecha um texto que se leu só até o trecho torto: o comando em que ele está não sai.
CUT = "\x05"
# Os marcadores acima, e o NUL que derruba o `realpath`: no texto de quem chama viram outro caractere.
CONTROL = re.compile("[\x00-\x05]")
# Substituições e contas umas dentro das outras: além disto a leitura para (a pilha do Python acaba perto de mil).
MAX_NEST = 100
# O que o `Unreadable` diz do sinal que ficou aberto: a aspa em que o texto parou ou o que o trecho esperava.
OPEN = {"'": "aspas simples (')", '"': 'aspas duplas (")', ")": "parêntese (()", "`": "crase (`)"}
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


class Command(NamedTuple):
    words: list
    cwd: str
    prefixes: list
    redirects: list

    @property
    def all_words(self):
        """Tudo o que o comando escreve: prefixos, programa, argumentos e alvos de redirecionamento."""
        return self.prefixes + self.words + self.redirects


def resolve(arg, base):
    """O caminho de `arg`, a partir de `base`, absoluto e com os links resolvidos."""
    arg = arg.replace("${HOME}", "~").replace("$HOME", "~")
    path = os.path.expanduser(arg)
    if not os.path.isabs(path):
        path = os.path.join(base, path)
    return os.path.realpath(path)


def prefix_end(words, i):
    """Onde acabam o prefixo `words[i]`, as opções dele e os valores delas; pode passar do fim de `words`."""
    letters, longs = PREFIX_VALUES.get(os.path.basename(words[i]), ("", set()))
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
    return i


def strip_prefixes(words):
    """`(prefixos, resto)`: `sudo -u root`, `nice -n 5`, `env`, `X=1`… ficam nos prefixos."""
    i = 0
    while i < len(words):
        name, eq, _ = words[i].partition("=")
        if eq and name.isidentifier():
            i += 1
        elif os.path.basename(words[i]) in PREFIXES:
            i = prefix_end(words, i)
        else:
            break
    return words[:i], words[i:]


class Unreadable(ValueError):
    """O shell também recusaria o comando, ou a leitura não o alcança. `partial` é o texto limpo de antes do
    trecho torto."""

    partial = ""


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


def scan(text, inners, i=0, close=None, arithmetic=False, nest=0, lenient=False):
    """Lê `text` a partir de `i` até `close` fora de aspas (`)` ou crase) ou até o fim: (texto limpo, onde parou).

    O `$(...)` e a crase vão para `inners` e deixam no lugar um marcador, para serem lidos com a pasta do comando
    que os contém sem o partir em dois. O corpo de uma conta vai junto, lido como comando: o que o shell executa
    lá dentro aparece, e nele `<<` é deslocamento e `#` não é comentário. O que não se lê levanta `Unreadable`;
    com `lenient`, um trecho torto que só o shell de dentro leria (heredoc) não interrompe o resto.
    """
    out, pending, quote, depth, line = [], [], None, 0, 0
    cases = []  # a profundidade de parênteses em que cada `case` aberto começou

    def place(body, quoted):
        inners.append(body)
        mark = "\x02" if quoted else "\x03"
        return "%s%d%s" % (mark, len(inners) - 1, mark)

    try:
        if nest > MAX_NEST:
            raise Unreadable("substituição aninhada além do que se lê")
        while i < len(text):
            ch = text[i]
            if quote == "'":
                quote = None if ch == "'" else quote
                out.append(ch.replace("#", HASH).replace("\n", NEWLINE))
            elif ch == "\\":
                if text[i + 1:i + 2] != "\n":
                    out.append(text[i:i + 2].replace("#", HASH))
                i += 2
                continue
            elif (text.startswith("$((", i) or (quote is None and text.startswith("((", i))) and arithmetic_end(
                    text, text.index("((", i)):
                start, end = text.index("((", i) + 2, arithmetic_end(text, text.index("((", i))
                body = text[start:end - 2]
                clean = scan(body, inners, arithmetic=True, nest=nest + 1, lenient=lenient)[0]
                # De uma conta só as substituições rodam; na dúvida de ser conta, o texto todo se lê como comando.
                read = [clean] if ADJACENT.search(clean) else [m[0] for m in PLACE.finditer(clean)]
                # Na conta, aspas não seguram o `$(...)`.
                if "'" in body or '"' in body:
                    read += expanded(body, inners, nest, lenient)
                out.append(place(" ; ".join(read), quote))
                i = end
                continue
            elif text.startswith("$(", i):
                body, i = scan(text, inners, i + 2, ")", nest=nest + 1, lenient=lenient)
                out.append(place(body, quote))
                continue
            elif ch == "`" and close != "`":
                body, i = scan(text, inners, i + 1, "`", nest=nest + 1, lenient=lenient)
                out.append(place(body, quote))
                continue
            elif ch == '"':
                quote = None if quote else '"'
                out.append(ch)
            elif quote:
                out.append(ch.replace("#", HASH).replace("\n", NEWLINE))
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
                out.append("'%s'" % found[1].replace("\\'", "").replace("#", HASH).replace("\n", NEWLINE))
                i = found.end()
                continue
            elif ch == "'":
                quote = "'"
                out.append(ch)
            elif ch == "#" and not arithmetic and (
                    not out or out[-1][-1] in " \t\n;&|()<>" and not out[-1].startswith("\\")):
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
                delimiter = next(g for g in (found[2], found[3], found[5]) if g is not None)
                pending.append((delimiter, bool(found[1]), quoted))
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
                        try:
                            out.append("\n" + scan(body, inners, nest=nest + 1, lenient=lenient)[0])
                        except Unreadable as error:
                            if not lenient:
                                raise
                            # O shell de dentro lê até onde der, e o de fora segue depois do heredoc.
                            out.append(" " + place(error.partial + CUT, False))
                    elif not quoted:
                        out.extend(" " + place(inner, False) for inner in expanded(body, inners, nest, lenient))
                pending = []
                out.append("\n")
                line = len(out)
            else:
                out.append(ch.replace("#", HASH))
            i += 1
        if quote or close:
            raise Unreadable(OPEN[quote or close] + " sem fechar")
    except Unreadable as error:
        error.partial = "".join(out)
        raise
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


def expanded(body, inners, nest, lenient):
    """Os comandos que o shell roda ao expandir `body`, o de um heredoc sem aspas ou o de uma conta."""
    found, i = [], 0
    while i < len(body):
        if body[i] == "\\":
            i += 2
            continue
        if body.startswith("$(", i) and not (body.startswith("$((", i) and arithmetic_end(body, i + 1)):
            start, close = i + 2, ")"
        elif body[i] == "`":
            start, close = i + 1, "`"
        else:
            i += 1
            continue
        try:
            inner, i = scan(body, inners, start, close, nest=nest + 1, lenient=lenient)
        except Unreadable:
            if not lenient:
                raise
            break
        found.append(inner)
    return found


def clean(command, inners, lenient=False):
    """O texto que sobra de `command` para partir em comandos, com cada `$(…)` e crase em `inners`. Sem `lenient`,
    o que não se lê levanta `Unreadable`; com ele, o texto vem até o trecho torto."""
    try:
        return scan(CONTROL.sub("\ufffd", command), inners, lenient=lenient)[0]
    except Unreadable as error:
        if not lenient:
            raise
        return error.partial + CUT


def restore(word):
    """A palavra de um texto limpo com o `#` e a quebra de linha que estavam entre aspas."""
    return word.replace(HASH, "#").replace(NEWLINE, "\n")


def segments(text, strict=False):
    """`(palavras, alvos de redirecionamento)` de cada comando simples de um texto limpo, sem prefixos tirados.
    Com `strict`, o que o `shlex` não parte (aspas sem fechar) levanta `ValueError`."""
    # A crase que sobrou no texto limpo (escapada ou entre aspas simples) também abre um comando.
    lexer = shlex.shlex(text.replace("\n", " ; ").replace("`", " ; "), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""  # o comentário já saiu no `scan`: o `#` que sobrou é texto
    words, redirects = [], []
    target = False  # a próxima palavra é o alvo de um redirecionamento
    try:
        for tok in lexer:
            if CUT in tok:
                return
            if not tok or not set(tok) <= set(";&|()<>"):
                (redirects if target else words).append(tok)
                target = False
                continue
            for op in OPERATOR.finditer(tok):
                if op.lastgroup == "redirect":
                    if words and words[-1].isdigit():
                        words.pop()
                    target = True
                    continue
                target = False
                if words or redirects:
                    yield words, redirects
                words, redirects = [], []
    except ValueError:
        # Aspas sem fechar: o shell também recusaria o comando.
        if strict:
            raise
        return
    if words or redirects:
        yield words, redirects


def strip_keywords(prefixes, words):
    """`(prefixos, resto)` sem as palavras do shell do começo, com os prefixos que vierem depois delas."""
    while words and words[0] in KEYWORDS | {"function"}:
        # `function f {` e `coproc nome {` trazem um nome antes do grupo.
        named = words[0] == "function" or (words[0] == "coproc" and words[2:3] == ["{"])
        more, words = strip_prefixes(words[2 if named else 1:])
        prefixes = prefixes + more
    return prefixes, words


def starting_at(cwd):
    if cwd:
        return cwd
    try:
        return os.getcwd()
    except OSError:  # a pasta do processo foi apagada
        return os.sep


def moved(words, cwd):
    """A pasta dos comandos de depois deste."""
    if words and words[0] == "cd":
        return resolve(words[1] if len(words) > 1 else "~", cwd)
    return cwd


def split(text, cwd=None):
    """Cada comando simples de um texto já limpo por `clean`, com os marcadores nas palavras. É a entrada do
    `adaptador.py` do pi; o que não se parte levanta `ValueError`."""
    cwd = starting_at(cwd)
    for words, redirects in segments(text, strict=True):
        prefixes, words = strip_keywords(*strip_prefixes(words))
        yield Command(words, cwd, prefixes, redirects)
        cwd = moved(words, cwd)


def unmarked(word):
    """A palavra como a trava a vê: a substituição entre aspas vira `$()`, a solta some."""
    return restore(PLACE.sub(lambda m: "$()" if m[0][0] == "\x02" else "", word))


def takes_value(words):
    """A palavra que vier depois de `words` é o valor de uma opção de prefixo."""
    return not strip_keywords(*strip_prefixes(words + ["x"]))[1]


def visible(words):
    """`(posição, palavra como a trava a vê)`. A substituição solta some, menos onde é o valor de uma opção de
    prefixo (`sudo -u $(id -un) rm`, `sudo -u$(id -un) rm`): sem ela, a opção levaria o programa."""
    shown = []
    for at, word in enumerate(words):
        seen = unmarked(word)
        if BARE.search(word):
            before = [w for _, w in shown]
            if BARE.fullmatch(word):
                if not takes_value(before):
                    continue
            elif seen.startswith("-") and takes_value(before + [seen]):
                seen = restore(PLACE.sub("$()", word))
        shown.append((at, seen))
    return shown


def read(text, inners, cwd):
    """Os comandos de um texto limpo e os das substituições dele, cada um com a pasta do comando que a contém:
    a que vem antes do programa (`X=$(a) b`) sai antes, a que vem depois (`echo $(a)`) sai depois."""
    for words, redirects in segments(text):
        shown = visible(words)
        targets = [unmarked(w) for w in redirects if not BARE.fullmatch(w)]
        prefixes, rest = strip_keywords(*strip_prefixes([w for _, w in shown]))
        program = shown[-len(rest)][0] if rest else len(words)
        yield from substituted(words[:program], inners, cwd)
        if shown or targets:
            yield Command(rest, cwd, prefixes, targets)
        yield from substituted(words[program:] + redirects, inners, cwd)
        cwd = moved(rest, cwd)


def substituted(words, inners, cwd):
    """Os comandos das substituições que `words` carrega."""
    for word in words:
        for n in PLACE.findall(word):
            yield from read(inners[int(n)], inners, cwd)


def simple_commands(command, cwd=None):
    """Cada comando simples que `command` roda, como `Command`; `cwd` é a pasta de onde o texto roda."""
    inners = []
    yield from read(clean(command, inners, lenient=True), inners, starting_at(cwd))


def ssh_remote(args):
    """`(host, comando remoto como um texto só)` de `ssh [opções] host comando…`, ou None sem comando remoto."""
    i = 0
    while i < len(args):
        word = args[i]
        if word == "--":
            i += 1
            break
        if not word.startswith("-") or len(word) == 1:
            break
        i += 2 if len(word) == 2 and word[1] in SSH_WITH_ARG else 1
    rest = args[i + 1:]
    return (args[i], " ".join(rest)) if rest else None


def shell_script(args):
    """O texto que `bash -c <texto>` roda, ou None."""
    for i, word in enumerate(args):
        if word.startswith("-") and not word.startswith("--"):
            if "c" in word[1:]:
                return args[i + 1] if i + 1 < len(args) else None
        elif not word.startswith("-"):
            return None
    return None


def inner_script(words):
    """O texto que o comando simples `words` roda em outro shell (`ssh host …`, `bash -c …`), ou None."""
    if not words:
        return None
    name = os.path.basename(words[0])
    if name == "ssh":
        remote = ssh_remote(words[1:])
        return remote[1] if remote else None
    if name in SHELLS:
        return shell_script(words[1:])
    return None
