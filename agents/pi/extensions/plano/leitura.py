#!/usr/bin/env python3
"""O shell no modo plano: só passa o comando que se sabe que apenas lê.

O pedido {"command": <texto>, "cwd": <pasta>} entra pelo stdin e a resposta sai no stdout: {} quando o texto só lê, e
{"recusa": <motivo>} quando algum pedaço escreve ou não se sabe o que faz. A lista é do que passa, e não do que
barra: programa, opção ou subcomando que não está aqui é recusado.

Quem parte o texto em comandos é o leitor das travas, `agents/travas/comando.py` (o docstring dele diz o que ele não
lê); a descida em `$(...)` e crases é dele. Daqui é o julgamento: cada comando simples, os prefixos, o alvo de cada
redirecionamento e as opções que escrevem ou executam. O que roda outro shell (`bash -c`, `eval`, `ssh`) é recusado
sem abrir.

Isto evita o engano de um modelo, e não é uma caixa de areia: a configuração que o repositório já tem (um pager ou
um diff externo do git) continua a valer.
"""

import glob
import importlib.machinery
import importlib.util
import json
import os
import re
import shlex
import sys


def load(name, *parts):
    """Um módulo por caminho, a partir da pasta deste arquivo: o `python3 -I` a tira do `sys.path`."""
    sys.dont_write_bytecode = True
    path = os.path.join(os.path.dirname(os.path.realpath(__file__)), *parts)
    loader = importlib.machinery.SourceFileLoader(name, path)
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


comando = load("comando", "..", "..", "..", "travas", "comando.py")

# Para onde um redirecionamento pode escrever.
NADA = {"/dev/null", "/dev/stdout", "/dev/stderr"}
ESCREVE = {">", ">>", ">|", "&>", "&>>", "<>", ">&"}
ATRIBUICAO = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\+?=(.*)$", re.S)
CHAVES = re.compile(r"\{[^\s{}]*(,|\.\.)[^\s{}]*\}")
# As opções depois das quais um `--` é mesmo o fim das opções, e não o valor delas.
SEM_VALOR = re.compile(r"--[a-z-]+=.*|-[a-zA-Z]?\d+|--(oneline|stat|name-only|name-status|follow)", re.S)

# Leem e imprimem, sejam quais forem os argumentos.
LIVRES = set(
    "cat head tail wc grep egrep fgrep zgrep zcat bzcat xzcat ls stat du df pwd echo true false : test [ [[ basename "
    "dirname realpath readlink which type whoami id groups uname cut tr paste join comm cmp diff md5sum sha1sum "
    "sha224sum sha256sum sha384sum sha512sum b2sum cksum sum nl tac rev fold fmt expand unexpand column od hexdump "
    "strings seq sleep ps pgrep free uptime nproc lscpu lsblk lsof jq tty arch getent wait cd pushd popd dirs "
    "return exit break continue shift unset set".split()
)
# Destas, as que o `xargs` e o `find -exec` podem rodar: não escrevem nem com argumento vindo de fora.
COM_ENTRADA = set(
    "cat head tail wc grep egrep fgrep ls stat du basename dirname realpath readlink md5sum sha1sum sha256sum "
    "sha512sum cksum echo nl cut test [".split()
)


class Recusa(Exception):
    pass


class Contexto:
    """O que vale para o texto inteiro, e a pasta do comando que se julga."""

    def __init__(self, command):
        self.expande, self.chaves, self.ansi = vivos(command)
        self.texto = command
        self.cwd = None


def vivos(command):
    """(há expansão fora de aspas simples, há chaves fora de aspas, há `$'...'`): o que só a execução sabe. Do
    `$'\\x2d...'` o leitor não decodifica os escapes: a palavra que ele vê não é a que o programa recebe."""
    expande, chaves, ansi = "<<" in command.replace("<<<", ""), False, False
    quote, i = None, 0
    while i < len(command):
        ch = command[i]
        if quote == "'":
            quote = None if ch == "'" else quote
        elif ch == "\\":
            i += 2
            continue
        elif ch == '"':
            quote = None if quote else '"'
        elif ch == "'" and not quote:
            quote = "'"
        elif ch == "`":
            expande = True
        elif ch == "$" and re.match(r"""[A-Za-z0-9_{(@*#?!$'"-]""", command[i + 1:i + 2] or " "):
            expande = True
            ansi = ansi or (not quote and command[i + 1] == "'")
        elif not quote and ch == "#" and (i == 0 or command[i - 1] in " \t\n;&|()"):
            end = command.find("\n", i)
            i = len(command) if end < 0 else end
            continue
        elif not quote and ch == "{" and CHAVES.match(command, i):
            chaves = True
        i += 1
    return expande, chaves, ansi


def incerto(args, ctx, fim_das_opcoes=True):
    """Recusa o argumento que pode virar uma opção na hora de rodar. Depois do `--`, nenhum vira; o que vem logo
    depois de outra opção pode ser o valor dela, e aí não encerra nada."""
    if args and ctx.ansi:
        raise Recusa("com `$'...'` no comando, os argumentos não se sabem ler")
    antes = ""
    for arg in args:
        if arg == "--" and fim_das_opcoes and (not antes.startswith("-") or SEM_VALOR.fullmatch(antes)):
            return
        antes = arg
        if ctx.expande and "$" in arg:
            raise Recusa("o argumento `%s` só se sabe na execução" % arg)
        if ctx.chaves and CHAVES.search(arg):
            raise Recusa("o argumento `%s` se abre em vários na execução" % arg)
        if arg[:1] in ("*", "?", "["):
            root = ctx.cwd if os.path.isdir(ctx.cwd) else None
            if any(found.startswith("-") for found in glob.glob(arg, root_dir=root)):
                raise Recusa("o curinga `%s` pega um arquivo que se lê como opção" % arg)


def opcoes(args, longas=(), curtas=""):
    """A primeira opção proibida entre `args`: longa (também abreviada) ou curta (também num grupo, `-uo`). Olha
    também o que vem depois de um `--`, que pode ser só o valor de outra opção."""
    for arg in args:
        if arg.startswith("--"):
            nome = arg.split("=", 1)[0]
            if len(nome) > 2 and any(longa.startswith(nome) for longa in longas):
                return arg
        elif arg.startswith("-") and any(letra in arg[1:] for letra in curtas):
            return arg
    return None


def sem(args, ctx, nome, longas=(), curtas=""):
    incerto(args, ctx)
    achada = opcoes(args, longas, curtas)
    if achada:
        raise Recusa("`%s %s` escreve ou executa" % (nome, achada))


def operandos(args, com_valor=()):
    """Os argumentos que não são opção nem o valor de uma."""
    found, i, fim = [], 0, False
    while i < len(args):
        arg = args[i]
        if fim or arg == "-" or not arg.startswith("-"):
            found.append(arg)
        elif arg == "--":
            fim = True
        elif arg in com_valor:
            i += 1
        i += 1
    return found


# --- um comando por vez -------------------------------------------------------


def _sort(args, ctx):
    sem(args, ctx, "sort", ("--output", "--compress-program"), "o")


def _uniq(args, ctx):
    incerto(args, ctx)
    if len(operandos(args, ("-f", "-s", "-w"))) > 1:
        raise Recusa("`uniq` com dois arquivos escreve no segundo")


def _xxd(args, ctx):
    incerto(args, ctx)
    if any(a.startswith("-r") or a.startswith("-revert") for a in args):
        raise Recusa("`xxd -r` escreve um arquivo")
    if len(operandos(args, ("-c", "-g", "-l", "-s", "-o", "-n"))) > 1:
        raise Recusa("`xxd` com dois arquivos escreve no segundo")


def _base64(args, ctx):
    sem(args, ctx, "base64", ("--output",), "o")


def _file(args, ctx):
    sem(args, ctx, "file", ("--compile",), "C")


def _tree(args, ctx):
    sem(args, ctx, "tree", (), "oR")


def _date(args, ctx):
    sem(args, ctx, "date", ("--set",), "s")
    anteriores = [""] + args
    for antes, arg in zip(anteriores, args):
        if not arg.startswith(("-", "+")) and antes not in ("-d", "-r", "--date", "--reference"):
            raise Recusa("`date %s` mudaria o relógio" % arg)


def _hostname(args, ctx):
    incerto(args, ctx)
    if any(not a.startswith("-") for a in args) or opcoes(args, ("--file",), "Fb"):
        raise Recusa("`hostname` com argumento muda o nome da máquina")


def _printf(args, ctx):
    incerto(args[:1], ctx)
    if any(a.startswith("-v") for a in args[:1]):
        raise Recusa("`printf -v` muda uma variável do shell")


def _read(args, ctx):
    incerto(args, ctx)
    # O `-a` leva o nome de um array, que pode vir grudado nele.
    coladas = [found[1] for found in (re.match(r"^-[ers]*a(.+)$", a) for a in args) if found]
    for nome in coladas + operandos(args, ("-d", "-n", "-N", "-p", "-t", "-u", "-i")):
        if not variavel_solta(nome, None):
            raise Recusa("`read %s` muda uma variável que os outros programas leem" % nome)


def _export(args, ctx):
    for arg in args:
        found = ATRIBUICAO.match(arg)
        nome, valor = (found[1], found[2]) if found else (arg, "")
        if not variavel_solta(nome, valor):
            raise Recusa("`export %s` muda o que os outros programas fazem" % arg)


def _rg(args, ctx):
    sem(args, ctx, "rg", ("--pre", "--hostname-bin"))


def _fd(args, ctx):
    sem(args, ctx, "fd", ("--exec", "--exec-batch"), "xX")


def _find(args, ctx):
    incerto(args, ctx, fim_das_opcoes=False)
    for at, arg in enumerate(args):
        if arg in ("-delete", "-fls", "-fprint", "-fprint0", "-fprintf", "-ok", "-okdir"):
            raise Recusa("`find %s` escreve ou executa" % arg)
        if arg in ("-exec", "-execdir"):
            programa = args[at + 1] if at + 1 < len(args) else ""
            if programa_de(programa) not in COM_ENTRADA:
                raise Recusa("`find %s %s` não se sabe que só lê" % (arg, programa))


def _xargs(args, ctx):
    i = 0
    while i < len(args) and args[i].startswith("-") and args[i] != "-":
        arg = args[i]
        if arg == "--":
            i += 1
            break
        if arg in ("-n", "-L", "-P", "-I", "-d", "-E", "-s", "-a", "--max-args", "--max-procs", "--delimiter",
                   "--arg-file", "--max-chars"):
            i += 2
            continue
        valor = re.match(r"^(-[nLPIdEsa].+|-i.*|-[0rtx]+|--(null|no-run-if-empty|verbose|exit|max-lines|replace|eof)"
                         r"|--(max-args|max-lines|max-procs|delimiter|replace|arg-file|max-chars|eof)=.*)$", arg, re.S)
        if not valor:
            raise Recusa("a opção `%s` do `xargs` não se sabe ler" % arg)
        i += 1
    incerto(args[:i], ctx, fim_das_opcoes=False)
    if i < len(args) and programa_de(args[i]) not in COM_ENTRADA:
        raise Recusa("`xargs %s` não se sabe que só lê" % args[i])


ENDERECO = r"(?:\d+(?:~\d+)?|\$|/(?:\\.|[^/\\\n])*/I?)"
SED = re.compile(
    r"[\s;{}]*"
    r"(?:(?:" + ENDERECO + r"(?:\s*,\s*(?:" + ENDERECO + r"|[+~]\d+))?)\s*!?\s*)?"
    r"(?:"
    r"[pdPNnDGgHhx=l]"
    r"|[qQ]\s*\d*"
    r"|s(?P<s>[^A-Za-z0-9\s\\])(?:\\.|(?!(?P=s))[^\\\n])*(?P=s)(?:\\.|(?!(?P=s))[^\\\n])*(?P=s)[gpiImM0-9]*"
    r"|y(?P<y>[^A-Za-z0-9\s\\])(?:\\.|(?!(?P=y))[^\\\n])*(?P=y)(?:\\.|(?!(?P=y))[^\\\n])*(?P=y)"
    r")?"
    r"(?=\s*(?:[;\n}]|$))")


def sed_le(script):
    """O script só imprime e troca texto: sem `w`, `W`, `e`, `r`, nem os indicadores `w` e `e` do `s`."""
    at = 0
    while at < len(script):
        found = SED.match(script, at)
        if not found or found.end() == at:
            return script[at:].strip(" \t\n;{}") == ""
        at = found.end()
    return True


def _sed(args, ctx):
    scripts, resto, i, fim = [], [], 0, False
    while i < len(args):
        arg = args[i]
        if not fim and arg == "--":
            fim = True
        elif fim or arg == "-" or not arg.startswith("-"):
            resto.append((arg, fim))
        elif arg.startswith("--"):
            if arg.startswith("--expression="):
                scripts.append(arg.split("=", 1)[1])
            elif arg not in ("--quiet", "--silent", "--regexp-extended", "--separate", "--null-data", "--unbuffered",
                             "--posix"):
                raise Recusa("a opção `%s` do `sed` escreve ou não se sabe ler" % arg)
        else:
            grupo = re.match(r"^-([nErszu]*)(e(.*))?$", arg, re.S)
            if not grupo:
                raise Recusa("a opção `%s` do `sed` escreve ou não se sabe ler" % arg)
            if grupo[2] is not None:
                if grupo[3]:
                    scripts.append(grupo[3])
                else:
                    i += 1
                    scripts.append(args[i] if i < len(args) else "")
        i += 1
    if not scripts and resto:
        scripts.append(resto.pop(0)[0])
    for script in scripts:
        literal(script, ctx)
        if not sed_le(script):
            raise Recusa("o script `%s` do `sed` escreve, executa ou não se sabe ler" % script)
    # O `sed` aceita opção depois do arquivo: um `$f` que valha `-i` reescreveria os outros.
    incerto([arg for arg, depois in resto if not depois], ctx)


def literal(programa, ctx):
    """O programa de um `sed` ou `awk` tem de estar escrito no comando: `$` só entre aspas simples."""
    if "$" not in programa:
        return
    if re.fullmatch(r"\$\{?\w+\}?", programa) or (ctx.expande and "'" + programa + "'" not in ctx.texto):
        raise Recusa("o programa `%s` só se sabe na execução" % programa)


def _awk(args, ctx):
    i = 0
    while i < len(args) and args[i].startswith("-") and len(args[i]) > 1:
        arg = args[i]
        i += 1
        if arg == "--":
            break
        if arg in ("-F", "-v"):
            incerto(args[i:i + 1], ctx)
            i += 1
        elif not arg.startswith(("-F", "-v")):
            raise Recusa("a opção `%s` do `awk` não se sabe ler" % arg)
        else:
            incerto([arg], ctx)
    programa = args[i] if i < len(args) else ""
    literal(programa, ctx)
    escreve = re.search(r"system|getline|@", programa) or ("print" in programa and re.search(r"[>|]", programa))
    if escreve:
        raise Recusa("o programa do `awk` escreve, executa ou não se sabe ler")


GIT_LE = set(
    "status log show diff blame annotate shortlog describe rev-parse rev-list ls-files ls-tree cat-file for-each-ref "
    "show-ref name-rev merge-base count-objects check-ignore check-attr check-mailmap whatchanged range-diff "
    "diff-tree diff-files diff-index grep version var cherry verify-commit verify-tag ls-remote".split()
)
GIT_PROIBIDAS = ("--output", "--ext-diff", "--textconv", "--open-files-in-pager", "--upload-pack", "--exec")


def so_lista(args, nome):
    """`git branch` e `git tag` só listam: um nome solto criaria um, a não ser como filtro da lista."""
    # No `tag`, `-v` confere a assinatura; no `branch`, só detalha, e um nome solto junto cria.
    listando = any(a in ("-l", "--list") or (nome == "tag" and a in ("-v", "--verify")) for a in args)
    soltas = "-a --all -r --remotes -v -vv --verbose --show-current -i --ignore-case --column --no-column " \
             "--color --no-color --merged --no-merged --contains --no-contains --points-at --omit-empty"
    com_valor = ("--contains", "--no-contains", "--merged", "--no-merged", "--points-at", "--sort", "--format")
    antes = ""
    for arg in args:
        if arg.startswith("-"):
            conhecida = arg in soltas.split() or arg in ("-l", "--list") or arg.split("=")[0] in com_valor + (
                "--color", "--column", "--abbrev") or (nome == "tag" and re.fullmatch(r"-n\d*|--verify", arg))
            if not conhecida:
                raise Recusa("`git %s %s` não se sabe que só lê" % (nome, arg))
        elif not listando and antes not in com_valor:
            raise Recusa("`git %s %s` criaria ou mudaria um" % (nome, arg))
        antes = arg


def _git(args, ctx):
    i = 0
    while i < len(args) and args[i].startswith("-"):
        arg = args[i]
        if arg in ("-C", "--git-dir", "--work-tree"):
            incerto(args[i + 1:i + 2], ctx)
            i += 2
            continue
        if arg in ("--version", "--no-pager", "--no-optional-locks", "--literal-pathspecs", "--no-replace-objects"):
            i += 1
        elif arg.startswith(("--git-dir=", "--work-tree=")):
            incerto([arg], ctx)
            i += 1
        else:
            raise Recusa("a opção `git %s` pode executar outro programa ou não se sabe ler" % arg)
    if i == len(args):
        return
    sub, resto = args[i], args[i + 1:]
    incerto([sub], ctx)
    incerto(resto, ctx)
    # `--text` é opção própria, e não a abreviação de `--textconv`.
    achada = opcoes([a for a in resto if a != "--text"], GIT_PROIBIDAS, "O" if sub == "grep" else "")
    if achada:
        raise Recusa("`git %s %s` escreve ou executa" % (sub, achada))
    soltos = [a for a in resto if not a.startswith("-")]
    primeiro = soltos[0] if soltos else None
    if sub in GIT_LE:
        return
    if sub in ("branch", "tag"):
        return so_lista(resto, sub)
    if sub == "remote" and primeiro in (None, "show", "get-url"):
        return
    if sub == "stash" and resto[:1] in (["list"], ["show"]):
        return
    if sub == "worktree" and resto[:1] == ["list"]:
        return
    if sub == "reflog" and primeiro not in ("expire", "delete", "drop", "write"):
        return
    if sub == "submodule" and primeiro in (None, "status", "summary"):
        return
    if sub == "notes" and primeiro in (None, "list", "show"):
        return
    if sub == "symbolic-ref" and len(soltos) == 1 and not opcoes(resto, ("--delete",), "dm"):
        return
    if sub == "config":
        leitura = {"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--list", "-l"}
        muda = opcoes(resto, ("--unset", "--unset-all", "--add", "--replace-all", "--edit", "--rename-section",
                              "--remove-section"), "e")
        if not muda and (leitura & set(resto) or resto[:1] in (["get"], ["list"])):
            return
    raise Recusa("`git %s` escreve ou não se sabe que só lê" % sub)


GH_LE = {
    "pr": {"view", "list", "diff", "checks", "status"},
    "issue": {"view", "list", "status"},
    "run": {"view", "list", "watch"},
    "repo": {"view", "list"},
    "release": {"view", "list"},
    "workflow": {"view", "list"},
    "label": {"list"},
    "auth": {"status"},
    "search": {"code", "commits", "issues", "prs", "repos"},
}


def _gh(args, ctx):
    incerto(args, ctx, fim_das_opcoes=False)
    palavras, i = [], 0
    while i < len(args):
        if args[i] in ("-R", "--repo"):
            i += 2
            continue
        if not args[i].startswith("-"):
            palavras.append(args[i])
        i += 1
    if not palavras:
        return
    if palavras[0] == "api":
        muda = opcoes(args, ("--method", "--field", "--raw-field", "--input", "--header"), "XfFH")
        if muda:
            raise Recusa("`gh api %s` pode escrever no GitHub" % muda)
        return
    if palavras[0] == "status" or (len(palavras) > 1 and palavras[1] in GH_LE.get(palavras[0], ())):
        if palavras[0] == "auth" and opcoes(args, ("--show-token",), "t"):
            raise Recusa("`gh auth status` com o token na tela não se usa")
        return
    raise Recusa("`gh %s` escreve ou não se sabe que só lê" % " ".join(palavras[:2]))


def _agy_busca(args, ctx):
    """A busca na web: escreve só na pasta temporária dela."""
    if opcoes(args, ("--valida-hook",)):
        raise Recusa("`agy-busca --valida-hook` não é uma busca")


def _timeout(args, ctx):
    i = 0
    while i < len(args) and args[i].startswith("-"):
        if args[i] in ("-s", "--signal", "-k", "--kill-after"):
            i += 2
        elif re.match(r"^(-[sk].+|--(signal|kill-after)=.+|--preserve-status|--foreground|--verbose|-v)$", args[i]):
            i += 1
        else:
            raise Recusa("a opção `%s` do `timeout` não se sabe ler" % args[i])
    incerto(args[:i + 1], ctx, fim_das_opcoes=False)
    julga(args[i + 1:], ctx)


def _stdbuf(args, ctx):
    i = 0
    while i < len(args) and args[i].startswith("-"):
        if args[i] in ("-i", "-o", "-e"):
            i += 2
        elif re.match(r"^(-[ioe].+|--(input|output|error)=.+)$", args[i]):
            i += 1
        else:
            raise Recusa("a opção `%s` do `stdbuf` não se sabe ler" % args[i])
    incerto(args[:i], ctx, fim_das_opcoes=False)
    julga(args[i:], ctx)


POR_NOME = {
    "sort": _sort, "uniq": _uniq, "xxd": _xxd, "base64": _base64, "file": _file, "tree": _tree, "date": _date,
    "hostname": _hostname, "printf": _printf, "read": _read, "export": _export, "rg": _rg, "fd": _fd,
    "fdfind": _fd, "find": _find, "xargs": _xargs, "sed": _sed, "awk": _awk, "gawk": _awk, "mawk": _awk,
    "nawk": _awk, "git": _git, "gh": _gh, "agy-busca": _agy_busca, "timeout": _timeout, "stdbuf": _stdbuf,
}


def programa_de(word):
    """O nome do programa: com caminho, só o do sistema (um `./ls` do repositório não é o `ls`)."""
    pasta, nome = os.path.split(word)
    return nome if pasta in ("", "/bin", "/usr/bin") else word


def julga(words, ctx):
    """Um comando simples, sem prefixo; lança `Recusa`."""
    if not words:
        return
    nome = programa_de(words[0])
    if len(words) == 1 and nome in ("fi", "done", "esac", "}"):
        return
    if nome == "for":
        if len(words) < 2 or not variavel_solta(words[1], None) or words[2:3] not in ([], ["in"]):
            raise Recusa("este `for` não se sabe ler")
        return
    if nome in LIVRES:
        return
    if nome in POR_NOME:
        return POR_NOME[nome](words[1:], ctx)
    raise Recusa("`%s` não é um comando que se sabe que só lê" % words[0])


# --- prefixos e redirecionamentos ---------------------------------------------


def variavel_solta(nome, valor):
    """Mudar esta variável não muda o que os outros programas executam. `valor` None: o que vier de fora."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", nome):
        return False
    if nome in ("PAGER", "GIT_PAGER", "GH_PAGER"):
        return valor in ("", "cat")
    if re.fullmatch(r"[a-z_][a-z0-9_]*", nome):
        return True
    fixas = "IFS LANG LANGUAGE TZ NO_COLOR FORCE_COLOR CLICOLOR COLUMNS LINES TERM".split()
    return nome in fixas or nome.startswith("LC_")


def prefixos(words, ctx):
    """Confere o que vem antes do programa. Devolve False quando o comando não chega a rodar (`command -v`)."""
    incerto([w for w in words if not ATRIBUICAO.match(w)], ctx, fim_das_opcoes=False)
    i, atual = 0, None
    while i < len(words):
        word = words[i]
        found = ATRIBUICAO.match(word)
        if found:
            if not variavel_solta(found[1], found[2]):
                raise Recusa("`%s=...` muda o que os programas executam" % found[1])
        elif atual and word.startswith("-"):
            if atual == "command" and re.fullmatch(r"-p*[vV]p*", word):
                return False
            if atual == "nice" and (word in ("-n", "--adjustment") or re.fullmatch(r"-n?\d+|--adjustment=\d+", word)):
                i += word in ("-n", "--adjustment")
            elif atual == "env" and word in ("-u", "--unset"):
                i += 1
            elif not (word == "--" or (atual == "env" and word in ("-i", "--ignore-environment"))
                      or (atual in ("command", "time") and word == "-p")):
                raise Recusa("`%s %s` não se sabe ler" % (atual, word))
        else:
            atual = programa_de(word)
            if atual not in ("command", "builtin", "time", "nice", "env"):
                raise Recusa("`%s` antes do comando não se sabe que só lê" % word)
        i += 1
    return True


def limpa(word):
    """A palavra como o programa a receberia; a substituição vira `$()`."""
    return comando.restore(comando.PLACE.sub("$()", word))


def redirecionamentos(text):
    """Recusa o redirecionamento que escreve num arquivo, num texto já limpo pelo leitor."""
    lexer = shlex.shlex(text.replace("\n", " ; ").replace("`", " ; "), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    pendente = None
    for token in lexer:
        if token and set(token) <= set(";&|()<>"):
            for op in comando.OPERATOR.finditer(token):
                if pendente:
                    raise Recusa("o redirecionamento `%s` não se sabe ler" % pendente)
                if op.lastgroup == "redirect" and op[0] in ESCREVE:
                    pendente = op[0]
            continue
        if pendente:
            alvo = limpa(token)
            if not (pendente == ">&" and re.fullmatch(r"\d+|-", token)) and alvo not in NADA:
                raise Recusa("o redirecionamento `%s %s` escreve num arquivo" % (pendente, alvo))
            pendente = None
    if pendente:
        raise Recusa("o redirecionamento `%s` não se sabe ler" % pendente)


def confere(command, cwd):
    """Lança `Recusa` se algum comando do texto escreve ou não se sabe o que faz."""
    # O leitor tomaria o `#` de dentro de `${...}` por comentário, e esconderia o que vem depois.
    if re.search(r"\$\{[^}]*\s#", command):
        raise Recusa("o comando tem `#` dentro de `${...}`")
    # O bash executa o `$(...)` que está no índice de um nome quando o avalia como conta (`[[ x -eq 0 ]]`, `-v`), e o
    # de um valor expandido com `@P`, mesmo que ele tenha vindo entre aspas.
    if re.search(r"[A-Za-z0-9_]\[[^\]\n]*(\$\(|`)", command) or re.search(r"\$\{[^}]*@P\}", command):
        raise Recusa("o comando guarda outro que só roda na avaliação")
    # `${PATH:=.}` atribui a variável que está vazia.
    for found in re.finditer(r"\$\{([A-Za-z_]\w*):?=", command):
        if not variavel_solta(found[1], None):
            raise Recusa("`${%s=...}` muda o que os programas executam" % found[1])
    inners = []
    text = comando.clean(command, inners)
    ctx = Contexto(command)
    for source in [text] + inners:
        redirecionamentos(source)
        for cmd in comando.split(source, cwd):
            pre = [comando.restore(comando.PLACE.sub(lambda m: m[0], w)) for w in cmd.prefixes]
            # Um `$(` que sobra escrito no valor estava entre aspas simples, e uma conta o executaria depois.
            for word in pre:
                found = ATRIBUICAO.match(word)
                if found and ("$(" in found[2] or "`" in found[2]):
                    raise Recusa("`%s=...` guarda um comando" % found[1])
            if not prefixos([limpa(w) for w in pre], ctx):
                continue
            ctx.cwd = cmd.cwd
            julga([limpa(w) for w in cmd.words], ctx)


def recusa(command, cwd=None):
    """O motivo da recusa, ou None quando o comando só lê."""
    try:
        confere(command, cwd or os.getcwd())
    except Recusa as error:
        return str(error)
    except ValueError as error:  # aspas ou `$(` sem fechar
        return "o comando não se lê: %s" % error
    return None


def main():
    request = json.load(sys.stdin)
    found = recusa(request["command"], request.get("cwd"))
    json.dump({"recusa": found} if found else {}, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
