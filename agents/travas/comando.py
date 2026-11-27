"""O leitor de comando de Bash que as travas dividem (não é uma trava: não entra no travas.json).

Uma trava que lê o texto de um Bash precisa saber quais comandos simples ele roda,
com que palavras e de que pasta. Este arquivo é o dono dessa leitura, para as
travas não terem cada uma a sua cópia (ADR 0028): `tasks-so-pelo-freitask`,
`doctor-no-stop` e `chave-com-aprovacao`. Cada uma o carrega por caminho
(SourceFileLoader, como o `sibling()` da `chave-com-aprovacao`) e nunca por
`import`: o `python3 -I` com que o hook roda tira a pasta do script do `sys.path`.

`simple_commands(texto, cwd)` devolve cada comando simples como um `Command`:

- `words`: o programa e os argumentos, já sem aspas, sem redirecionamento e sem
  os prefixos (`sudo`, `env`, `X=1`…);
- `cwd`: a pasta em que ele roda, acompanhando o `cd …` dos comandos de antes;
- `prefixes` e `redirects`: o que saiu de `words`, para quem procura um texto
  em tudo o que o comando escreve (`all_words`).

Separam comandos `;`, `&`, `&&`, `|`, `||`, `(`, `)`, a quebra de linha, a crase e o
`$(`. A descida no que roda em outro shell (`bash -c`, `ssh`) não é daqui.

Limites aceitos, porque o `shlex` entrega a palavra sem dizer se tinha aspas: um
argumento que seja só `;`, `>` ou `<` entre aspas é lido como operador, e um
argumento que seja só um dígito, logo antes de um redirecionamento, é lido como o fd
dele (`2>&1`). Aspas sem fechar: o shell recusaria o comando, então o trecho
quebrado não rende comando (os de antes já saíram). Outros limites, só documentados:

- o corpo de um heredoc é lido como comandos, uma linha cada;
- `\\` seguido de quebra de linha é lido como separador, e não como continuação;
- `$(…)` e a crase dentro de aspas duplas não viram comandos separados: ficam na
  palavra em que estão.
"""

import os
import re
import shlex
from typing import NamedTuple

# Palavras que só prefixam o comando de verdade (`sudo rm …`, `nice -n 5 mv …`).
PREFIXES = {"sudo", "doas", "command", "builtin", "exec", "nice", "nohup", "time", "env"}

# O `shlex` entrega uma sequência de pontuação como um token só (`2>&1` vira `2`, `>&`, `1`;
# `)>` e `&&>` vêm juntos): aqui ela se parte em operadores.
OPERATOR = re.compile(r"(?P<redirect>&>>?|<<<|<<-?|<>|>>|[<>][&|]?)|(?P<separator>&&|\|\||\|&|;;&|;;|;&|[;&|()])")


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


def strip_prefixes(words):
    """`(prefixos, resto)`: `sudo`, `nice -n 5`, `env`, `X=1`… ficam nos prefixos."""
    i = 0
    while i < len(words):
        name, eq, _ = words[i].partition("=")
        if eq and name.isidentifier():
            i += 1
        elif os.path.basename(words[i]) in PREFIXES:
            i += 1
            while i < len(words) and (words[i].startswith("-") or words[i].isdigit()):
                i += 1
        else:
            break
    return words[:i], words[i:]


def segments(command):
    """`(palavras, alvos de redirecionamento)` de cada comando simples, sem prefixos tirados."""
    # O `$(` e a crase abrem um comando: viram separador para a palavra de comando aparecer.
    lexer = shlex.shlex(command.replace("\n", " ; ").replace("`", " ; "), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    words, redirects = [], []
    target = False  # a próxima palavra é o alvo de um redirecionamento
    try:
        for tok in lexer:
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
                if op.group() == "(" and words and words[-1].endswith("$"):
                    words[-1] = words[-1][:-1]
                    if not words[-1]:
                        words.pop()
                if words or redirects:
                    yield words, redirects
                words, redirects = [], []
    except ValueError:
        # Aspas sem fechar: o shell também recusaria o comando.
        return
    if words or redirects:
        yield words, redirects


def simple_commands(command, cwd=None):
    """Cada comando simples de `command` como `Command`; `cwd` é a pasta de onde o texto roda."""
    if not cwd:
        try:
            cwd = os.getcwd()
        except OSError:  # a pasta do processo foi apagada
            cwd = os.sep
    for words, redirects in segments(command):
        prefixes, words = strip_prefixes(words)
        yield Command(words, cwd, prefixes, redirects)
        if words and words[0] == "cd":
            cwd = resolve(words[1] if len(words) > 1 else "~", cwd)
