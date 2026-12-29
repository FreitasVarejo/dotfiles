"""Caracterização da saída do `vault/.local/bin/vault-lint`, byte a byte.

Cada cenário monta um HOME sintético (um vault e, quando precisa, repos git) e
compara stdout, stderr e código inteiros com o que está em
`fixtures/vault_lint/<cenário>.txt` e `.json`. Esses arquivos são a saída do
lint em bash do commit b730abe, conferida contra a leitura do código: não se
regravam para um teste passar. Onde o comportamento é esquisito, o comentário
do cenário diz "esquisito".

O caminho do HOME temporário vira `@HOME@` antes de comparar. O ambiente é
montado do zero, com o locale fixo, porque a ordem dos achados segue o
`sort`. Nenhum cenário tem duas notas de mesmo nome como alvo de supersede:
qual delas vence dependia do disco."""

import json
import locale
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

BIN = Path(__file__).resolve().parents[1] / ".local" / "bin"
ESPERADO = Path(__file__).resolve().parent / "fixtures" / "vault_lint"
LINT = BIN / "vault-lint"

AJUDA = """\
vault-lint — vigia de contrato do vault do Obsidian.

A ADR 0009 (projects/workflow-ia/decisoes/supersedidas/) decidiu que contrato
só carrega ponteiro e regra, nunca cópia de estado. Corrigir um contrato
desatualizado à mão resolve hoje e não impede o próximo; este check é quem
impede o próximo.

Deliberadamente SEPARADO do `freitask doctor`: aquele cuida do domínio das
tasks (formato do bloco, path x status, links entre tasks) e falha quando o
domínio está quebrado. Este olha o vault inteiro — contrato, ADR, wikilink —
e é sempre AVISO: um ponteiro morto não impede ninguém de trabalhar, então
não tem por que deixar o healthcheck vermelho. Ver `vault/hooks/check.sh`.

Uso:
  vault-lint            # relatório legível
  vault-lint --json     # para a rodada noturna consumir
  vault-lint --quiet    # só o código de saída

Saída: 0 = limpo, 1 = achados, 2 = erro de ambiente/uso.
"""


class Casa:
    """Um HOME temporário com um ~/ObsidianVault vazio e o PATH do teste."""

    def __init__(self, tmp, com_vault=True):
        self.fix = Path(os.path.realpath(tmp))
        self.home = self.fix / "home"
        self.vault = self.home / "ObsidianVault"
        self.dev = self.home / "dev"
        self.home.mkdir()
        if com_vault:
            self.vault.mkdir()
        self.bin = self.fix / "bin"
        self.bin.mkdir()
        (self.bin / "vault-vinculos").symlink_to(BIN / "vault-vinculos")
        self.env = {
            "HOME": str(self.home),
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "LC_ALL": "C.UTF-8",
            "GIT_CEILING_DIRECTORIES": str(self.fix),
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@t",
        }

    def escreve(self, caminho, conteudo=""):
        caminho.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(conteudo, str):
            conteudo = conteudo.encode()
        caminho.write_bytes(conteudo)

    def notas(self, arquivos):
        for rel, conteudo in arquivos.items():
            self.escreve(self.vault / rel, conteudo)

    def git(self, cwd, *args):
        subprocess.run(["git", *args], cwd=cwd, env=self.env, check=True, capture_output=True)

    def repo(self, raiz, arquivos):
        self.git(self.fix, "init", "-q", "-b", "main", str(raiz))
        for rel, conteudo in arquivos.items():
            self.escreve(raiz / rel, conteudo)
        self.git(raiz, "add", "-A")
        self.git(raiz, "commit", "-q", "--allow-empty", "-m", "inicial")
        return raiz

    def stub_vinculos(self, corpo):
        alvo = self.bin / "vault-vinculos"
        alvo.unlink()
        alvo.write_text("#!/bin/bash\n" + corpo)
        alvo.chmod(0o755)

    def lint(self, *args, **env):
        """(código, stdout, stderr), em bytes, com o HOME trocado pelo marcador."""
        p = subprocess.run(
            [str(LINT), *args], env={**self.env, **env}, cwd=self.fix, capture_output=True
        )
        home = os.fsencode(self.home)
        return p.returncode, p.stdout.replace(home, b"@HOME@"), p.stderr.replace(home, b"@HOME@")


# --- Cenários ----------------------------------------------------------------


def monta_caminhos(c):
    """Check 1: que token entre crases é um caminho, e em que linha ele está."""
    c.escreve(c.home / "vivo" / "arquivo.md")
    c.escreve(c.home / "vivo" / "ação.md")
    (c.home / "vivo" / "partido").symlink_to(c.home / "nao-ha")
    c.notas(
        {
            "AGENTS.md": (
                # vivos: nada a dizer
                "`~/vivo` `~/vivo/` `~/vivo/arquivo.md` `~/vivo/ação.md` `~/` `~/.`\n"
                "`~/vivo/arquivo.md.` `~/vivo/arquivo.md,;:` `~/vivo/arquivo.md/`\n"
                # mortos, com a pontuação do fim aparada
                "`~/morto/simples.md` e `~/morto/ponto.md.` e `~/morto/varios.md.,;:`\n"
                "`~/morto/barra/` `~/morto/exclama!` `~/morto/interroga?` `~/morto/ponto./`\n"
                "`~/morto/ação-è-ñ.md` `~/morto/[a]` `~/morto/a'b` `~/morto/\"c\"` `~/morto/d\\e`\n"
                "`~/vivo/partido` `~/vivo/arquivo.md:12` `~/Vivo`\n"
                # moldes e comandos: pulados
                "`~/m/<nome>` `~/m/$X` `~/m/*.md` `~/m/a|b` `~/m/{a,b}` `~/m/f(x)` `~/m/>x`\n"
                "`~/m/a b` `~/m/a\tb` `~/m/…` `~/m/...` `~/m/../x` `~/m/x..` `~/…`\n"
                # não começam em ~/
                "`/m/abs` `m/rel` `~` `~outro/x` ` ~/m/espaco-antes` ~/m/sem-crase\n"
                # crases dobradas acham o caminho; crase solta desemparelha a linha
                "``~/morto/crase-dupla``\n"
                "solta ` e depois `~/m/desemparelhado`\n"
                # NBSP não é espaço para o awk; o espaço largo (U+2003) é
                "`~/morto/nb\u00a0sp` `~/m/em\u2003sp`\n"
                # nada disto abre linha nova
                "x\u2028y\x0cz\x0bw\u0085v\x1cu\rt `~/morto/linha-treze`\n"
                # esquisito: repetido na mesma linha, conta como outra worktree
                "`~/morto/duas-vezes` `~/morto/duas-vezes`\n"
                "`~/morto/duas-vezes`\n"
            ),
        }
    )


def monta_cercas(c):
    """Cercas de código, nos checks 1 e 3. O arquivo seguinte recomeça fora delas."""
    c.notas(
        {
            "AGENTS.md": (
                "```\n`~/m/cerca` [[m-cerca]]\n```\n"
                "`~/morto/depois-da-crase` [[morto-depois-da-crase]]\n"
                "~~~\n`~/m/til` [[m-til]]\n~~~\n"
                "`~/morto/depois-do-til` [[morto-depois-do-til]]\n"
                "  \t```bash\n`~/m/recuada` [[m-recuada]]\n  ```\n"
                "`~/morto/depois-da-recuada` [[morto-depois-da-recuada]]\n"
                "> ```\n> `~/morto/em-citacao` [[morto-em-citacao]]\n> ```\n"
                "texto ``` no meio `~/m/desemparelha` [[morto-no-meio]]\n"
                "``\n`~/morto/duas-crases` [[morto-duas-crases]]\n``\n"
                "~~\n`~/morto/dois-tis` [[morto-dois-tis]]\n~~\n"
                # esquisito: a cerca de um tipo fecha a do outro
                "```\n`~/m/dentro` [[m-dentro]]\n~~~\n"
                "`~/morto/fechada-pelo-til` [[morto-fechada-pelo-til]]\n"
                "```\n`~/m/reaberta`\n```\n"
                # esquisito: a cerca de quatro crases fecha com três
                "````\n```\n`~/morto/quatro-crases` [[morto-quatro-crases]]\n```\n````\n"
                # sem fechar, até o fim do arquivo
                "~~~\n`~/m/aberta` [[m-aberta]]\n"
            ),
            "CLAUDE.md": "`~/morto/arquivo-seguinte` [[morto-arquivo-seguinte]]\n",
            "vazia.md": "",
        }
    )


def monta_contratos(c):
    """Check 1: que arquivos são contrato, e em que ordem saem."""

    def m(nome):
        return f"`~/morto/{nome}`\n"

    c.notas(
        {
            "AGENTS.md": m("v-agents"),
            "CLAUDE.md": m("v-claude"),
            "nota.md": m("nao-e-contrato"),
            "docs/agents/b.md": m("v-docs-b"),
            "docs/agents/a.md": m("v-docs-a"),
            "docs/agents/fundo/c.md": m("nao-docs-fundo"),
            "docs/outra.md": m("nao-docs-outra"),
            # esquisito: o check 1 lê contrato que os outros três excluem
            "docs/agents/a.sync-conflict-20200101-000000-ABCDEFG.md": m("v-docs-conflito"),
            "daily/AGENTS.md": m("v-daily"),
            ".trash/CLAUDE.md": m("v-lixo"),
            "projects/horta/AGENTS.md": m("v-aninhado"),
            "projects/horta/a/b/c/d/CLAUDE.md": m("v-aninhado-fundo"),
        }
    )
    podados = ("node_modules", "target", ".venv", "dist", "build", ".claude/worktrees/x")
    c.repo(
        c.home / "dotfiles",
        {
            "AGENTS.md": m("d-agents"),
            "agents/instructions/b.md": m("d-instr-b"),
            "agents/instructions/a.md": m("d-instr-a"),
            "agents/instructions/rules/r.md": m("d-instr-regra"),
            "agents/instructions/rules/fundo/f.md": m("nao-instr-fundo"),
            "agents/instructions/a.txt": m("nao-instr-txt"),
            # esquisito: listado por instructions/ e como aninhado, conta dobrado
            "agents/instructions/CLAUDE.md": m("d-instr-claude"),
            ".claude/rules/z.md": m("d-regra-z"),
            ".claude/rules/sub/funda/y.md": m("d-regra-funda"),
            ".claude/agents/ajudante.md": m("d-agente"),
            ".claude/agents/sub/outro.md": m("nao-agente-sub"),
            ".claude/worktrees-antigas/AGENTS.md": m("d-quase-worktrees"),
            "pacote/AGENTS.md": m("d-aninhado"),
            "pacote/AGENTS.mdx": m("nao-mdx"),
            "pacote/agents.md": m("nao-minusculo"),
            **{f"{p}/AGENTS.md": m("nao-podado") for p in podados},
            **{f"pacote/{p}/CLAUDE.md": m("nao-podado") for p in podados if "/" not in p},
        },
    )
    # O contrato aninhado só faz a raiz até o terceiro nível; feita, lê todos.
    c.repo(c.dev / "mono", {"apps/web/AGENTS.md": m("mono-web"), "a/b/c/CLAUDE.md": m("mono-fundo")})
    c.repo(c.dev / "mono-fundo", {"a/b/c/AGENTS.md": m("nao-raiz")})
    c.repo(c.dev / "so-regras", {".claude/rules/r.md": m("so-regras")})
    c.repo(c.dev / "so-agentes", {".claude/agents/a.md": m("nao-so-agentes")})
    c.repo(c.dev / "sem-contrato", {"README.md": m("nao-readme")})
    c.repo(c.dev / "local", {"README.md": "x\n"})
    c.escreve(c.dev / "local" / "CLAUDE.local.md", m("local"))
    # esquisito: raiz com nome de pasta podada perde o contrato aninhado
    c.repo(c.dev / "build", {"AGENTS.md": m("build-raiz"), "sub/AGENTS.md": m("nao-build-sub")})
    # fora de git, e a outra pasta onde moram repos
    c.escreve(c.dev / "fora-de-git" / "AGENTS.md", m("fora-de-git"))
    c.escreve(c.dev / "fora-de-git" / "CLAUDE.local.md", m("fora-de-git-local"))
    c.escreve(c.dev / "solto.md", m("nao-solto"))
    c.repo(c.home / "projects" / "antigo", {"AGENTS.md": m("projects")})
    c.escreve(c.home / "outro" / "AGENTS.md", m("nao-outro"))


def monta_symlinks(c):
    """Symlink de arquivo, de pasta, de nota e do repo inteiro."""
    farol = c.repo(
        c.dev / "farol", {"AGENTS.md": "`~/morto/raiz`\n", "sub/AGENTS.md": "`~/morto/sub`\n"}
    )
    # na raiz, o CLAUDE.md que aponta para o AGENTS.md é lido de novo
    (farol / "CLAUDE.md").symlink_to("AGENTS.md")
    # aninhado, não
    (farol / "sub" / "CLAUDE.md").symlink_to("AGENTS.md")
    # esquisito: regras atrás de symlink não são lidas
    c.escreve(farol / "regras" / "r.md", "`~/m/regra-atras-de-symlink`\n")
    (farol / ".claude").mkdir()
    (farol / ".claude" / "rules").symlink_to("../regras")
    # e arquivo de regra que é symlink também não
    moinho = c.repo(c.dev / "moinho", {".claude/rules/viva.md": "`~/morto/regra-viva`\n"})
    (moinho / ".claude" / "rules" / "ligada.md").symlink_to("viva.md")
    # esquisito: o atalho para o repo conta como mais uma worktree dele, e só
    # a raiz do atalho é lida, não o que está aninhado
    (c.dev / "farol-atalho").symlink_to("farol")
    # um repo que só tem o `.claude/rules` em symlink é raiz, sem contrato
    c.repo(c.dev / "ponte", {"regras/r.md": "`~/m/ponte`\n"})
    (c.dev / "ponte" / ".claude").mkdir()
    (c.dev / "ponte" / ".claude" / "rules").symlink_to("../regras")
    c.notas(
        {
            "pasta/real.md": "[[morto-na-real]] [[atalho]] [[pasta/atalho]]\n",
            "outra/x.md": "[[atalho]]\n",
        }
    )
    # nota em symlink não é lida; só resolve por caminho relativo a quem linka
    (c.vault / "pasta" / "atalho.md").symlink_to("real.md")


def monta_worktrees(c):
    """Check 1: um achado por repo, com a contagem de worktrees."""
    horta = c.repo(
        c.dev / "horta",
        {
            "AGENTS.md": "`~/morto/em-todas`\n`~/morto/so-no-principal`\n",
            "sub/CLAUDE.md": "`~/morto/aninhado`\n",
        },
    )
    # `a-horta` vem antes do principal: a ordem é a dela, o caminho é o dele
    for branch, destino in (
        ("um", c.dev / "a-horta"),
        ("dois", c.dev / "horta-dois"),
        ("tres", c.home / "projects" / "horta-tres"),
        # estas duas não são raiz: nada do que têm é contado
        ("quatro", horta / ".claude" / "worktrees" / "quatro"),
        ("longe", c.home / "longe" / "horta-longe"),
    ):
        c.git(horta, "worktree", "add", "-q", "-b", branch, str(destino))
    c.escreve(c.dev / "a-horta" / "AGENTS.md", "`~/morto/em-todas`\n`~/morto/so-na-um`\n")
    # o mesmo caminho noutra linha é outro achado
    c.escreve(
        c.dev / "horta-dois" / "AGENTS.md", "\n`~/morto/em-todas`\n`~/morto/so-na-dois`\n"
    )
    c.escreve(c.dev / "horta-dois" / "CLAUDE.local.md", "`~/m/local-de-worktree`\n")
    c.escreve(horta / "CLAUDE.local.md", "`~/morto/local-do-principal`\n")
    # dois clones, sem parentesco, não se agrupam
    for nome in ("moinho", "moinho-copia"):
        c.repo(c.dev / nome, {"AGENTS.md": "`~/morto/moinho`\n"})
    # repo bare: nenhuma worktree é a principal, vale a primeira
    bare = c.dev / "rio.git"
    c.git(c.fix, "clone", "-q", "--bare", str(c.dev / "moinho"), str(bare))
    c.git(bare, "worktree", "add", "-q", "-b", "w1", str(c.dev / "rio-1"))
    c.git(bare, "worktree", "add", "-q", "-b", "w2", str(c.dev / "rio-2"))


def monta_wikilinks(c):
    """Check 3: que link resolve, qual é pulado e como o morto é escrito."""
    c.notas(
        {
            "raiz.md": "",
            "Acentuação.md": "",
            "areas/horta/canteiro.md": "",
            "areas/horta/com espaço.md": "",
            "areas/horta/v1.2.md": "",
            "anexos/planta.png": "",
            "anexos/sem-extensao": "",
            "daily/2020-01-01.md": "[[m-no-daily]]\n",
            "areas/daily/x.md": "[[m-no-daily-aninhado]]\n",
            ".trash/apagada.md": "[[m-no-lixo]]\n",
            ".obsidian/config.md": "[[m-no-obsidian]]\n",
            ".git/descricao.md": "[[m-no-git]]\n",
            "areas/horta/canteiro.sync-conflict-20200101-000000-ABCDEFG.md": "[[m-no-conflito]]\n",
            "research/solo/bruto-1.md": "[[m-no-bruto]]\n",
            "areas/research/solo/bruto-2.md": "[[m-no-bruto-aninhado]]\n",
            # parecidos com os excluídos, e lidos
            "research/bruto-3.md": "[[morto-bruto-sem-pasta]]\n",
            "research/solo/fundo/bruto-4.md": "[[morto-bruto-fundo]]\n",
            "research/solo/bruto.md": "[[morto-bruto-sem-hifen]]\n",
            "daily.md": "[[morto-nota-daily]]\n",
            "dailys/x1.md": "[[morto-dailys]]\n",
            "node_modules/x2.md": "[[morto-node-modules]]\n",
            # não são .md
            "texto.txt": "[[m-no-txt]]\n",
            "maiuscula.MD": "[[m-no-md-maiusculo]]\n",
            "areas/horta/links.md": (
                # vivos
                "[[raiz]] [[raiz|apelido]] [[raiz#seção]] [[raiz^bloco]] [[raiz#^bloco|a|b]]\n"
                "[[areas/horta/canteiro]] [[areas/horta/canteiro.md]] [[canteiro.md]] [[Acentuação]]\n"
                "| [[raiz\\|apelido]] | [[raiz\\]] | [[raiz#seção\\|x]] |\n"
                "[[raiz ]] [[raiz \t]] [[raiz |x]] [[raiz\u2003]] [[com espaço]] [[v1.2]]\n"
                "![[planta.png]] [[anexos/planta.png]] [[sem-extensao]] [[maiuscula.MD]]\n"
                # relativos à pasta; pasta existente também vale
                "[[../horta/canteiro]] [[./canteiro.md]] [[../../raiz]] [[../horta]] [[.]] [[../horta/]]\n"
                # excluídos do que se lê, mas não do índice
                "[[2020-01-01]] [[daily/2020-01-01]] [[bruto-1]] [[research/solo/bruto-1]]\n"
                # fora do índice, vivos só pelo caminho relativo
                "[[canteiro.sync-conflict-20200101-000000-ABCDEFG]] [[../../.trash/apagada]]\n"
                # pulados
                "[[#seção]] [[^bloco]] [[|x]] [[]] [[ ]] [[:digit:]] [[<nome>]] [[a<b]] [[::]]\n"
                "`[[m-inline]]` `a [[m-inline]] b` [m-simples] [[m-aberto] [[m-que\n"
                "bra]] [[m-a]m-b]]\n"
                # mortos
                "[[morto-simples]] [[morto-alias|apelido]] [[morto-secao#s]] [[morto-bloco^b]]\n"
                "| [[morto-tabela\\|apelido]] | [[morto-barra\\]] | [[morto-duas\\\\|x]] |\n"
                "[[morto-espaco ]] [[ raiz]] [[raiz\u00a0]] [[morto-nbsp\u00a0]] [[ morto-antes]]\n"
                "[[Raiz]] [[areas/horta/Canteiro]] [[horta/canteiro]] [[planta]] [[areas/morto/x]]\n"
                "[[apagada]] [[.trash/apagada]] [[config]] ![[morto.png]] [[/raiz]] [[:morto]]\n"
                "[[morto-repetido]] [[morto-repetido]]\n"
                "[[*]] [[@]] [[$HOME]] [[a'b]] [[a\"b]] [[a\\b]] [[morto>x]] [[morto;y]] [[[x]]]\n"
                # o acento decomposto não é o mesmo nome
                "[[Acentuac\u0327a\u0303o]]\n"
                # esquisitos: crase dupla não esconde o link, e tirar o inline cola o resto
                "``[[morto-crase-dupla]]`` [[morto-`x`colado]] [`x`[morto-formado]]\n"
                "crase solta ` [[morto-crase-solta]]\n"
            ),
            # o frontmatter também é lido
            "zz.md": '---\nrelacionado: "[[morto-no-frontmatter]]"\n---\n',
        }
    )


def nota(*campos, corpo="texto\n"):
    return "---\n" + "".join(f"{campo}\n" for campo in campos) + "---\n" + corpo


def monta_supersede(c):
    """Check 2: a nota supersedida inteira que segue vigente."""
    alvos = {
        # os quatro que os casos da nota nova usam
        "alvo-a": nota("title: x", "status: vigente"),
        "alvo-b": nota("title: x", "status: vigente"),
        "alvo-c": nota("title: x", "status: vigente"),
        "alvo-d": nota("title: x", "status: vigente"),
        "caida": nota("status: supersedida"),
    }
    # Cada forma de escrever o status; quais contam como vigente está na saída.
    formas = {
        "aspas": nota('status: "vigente"'),
        "apostrofo": nota("status: 'vigente'"),
        "colado": nota("status:vigente"),
        "tabulado": nota("status:\t vigente"),
        "sobra": nota("status: vigente "),
        "comentada": nota("status: vigente # ainda"),
        "sem-status": nota("title: x"),
        "sem-frontmatter": "status: vigente\n",
        "no-corpo": nota("title: x", corpo="status: vigente\n"),
        "linha-antes": "\n---\nstatus: vigente\n---\n",
        "com-bom": "\ufeff---\nstatus: vigente\n---\n",
        "recuada": nota(" status: vigente"),
        "outra-caixa": nota("Status: vigente"),
        "nao-fecha": "---\nstatus: vigente\n",
        # repetido: vale o último
        "muda-para-vigente": nota("status: rascunho", "status: vigente"),
        "deixa-de-ser": nota("status: vigente", "status: arquivada"),
    }
    todas = "; ".join(f"[[{n}]] inteira" for n in (*formas, "do-daily"))
    novas = {
        "01-uma": nota("status: vigente", 'supersede: "[[alvo-a]] — inteira"'),
        "02-varias": nota(
            'supersede: "[[alvo-a]] — inteira; [[alvo-b]] — a seção 2; '
            '[[caida]] — inteira; [[alvo-c]] — inteira"'
        ),
        "03-parcial": nota('supersede: "[[alvo-a]] — a cláusula X"'),
        "04-sem-aspas": nota("supersede: [[areas/alvo-d]] inteiramente"),
        "05-apelido": nota('supersede: "[[areas/alvo-b.md|b]] — inteira"'),
        # só o primeiro link de cada item conta
        "06-sem-ponto-e-virgula": nota('supersede: "[[alvo-a]], [[alvo-b]] — inteira"'),
        "07-campo-repetido": nota(
            'supersede: "inteira: [[alvo-a]]"', 'supersede: "[[alvo-b]] — inteira"'
        ),
        # não acusam
        "08-escopo-separado": nota('supersede: "[[alvo-a]]; inteira"'),
        "09-outra-caixa": nota('supersede: "[[alvo-a]] — Inteira"'),
        # esquisito: com seção ou `\|` o alvo não resolve e o supersede se perde
        "10-secao": nota('supersede: "[[alvo-a#s]] — inteira"'),
        "11-escape": nota('supersede: "[[alvo-a\\|a]] — inteira"'),
        # esquisito: a lista em bloco do YAML não é lida
        "12-bloco": nota("supersede:", '  - "[[alvo-a]] — inteira"'),
        "13-corpo": nota("title: x", corpo='supersede: "[[alvo-a]] — inteira"\n'),
        "14-sem-frontmatter": 'supersede: "[[alvo-a]] — inteira"\n',
        # o alvo inexistente é achado do check 3, não deste
        "15-inexistente": nota('supersede: "[[morto-alvo]] — inteira; [[alvo-a]] — inteira"'),
        "16-formas-do-status": nota(f'supersede: "{todas}"'),
    }
    velhas = {
        "1-vigente": nota('supersedida-por: "[[01-uma]] — inteira"', "status: vigente"),
        "2-caida": nota("status: supersedida", 'supersedida-por: "[[01-uma]] — inteira"'),
        "3-parcial": nota("status: vigente", 'supersedida-por: "[[01-uma]] — o item 3"'),
        "4-duas": nota(
            "status: vigente",
            'supersedida-por: "[[01-uma|uma]] — inteira; [[morto-novo]] — inteira"',
        ),
        "5-sem-status": nota('supersedida-por: "[[01-uma]] — inteira"'),
        "6-sem-link": nota("status: vigente", "supersedida-por: 01-uma — inteira"),
    }
    for pasta, notas in (("areas", {**alvos, **formas}), ("novas", novas), ("velhas", velhas)):
        c.notas({f"{pasta}/{n}.md": texto for n, texto in notas.items()})
    # o daily não é lido: nem o status dele conta, nem o supersede
    c.notas(
        {
            "daily/do-daily.md": nota("status: vigente"),
            "daily/nova.md": nota('supersede: "[[alvo-a]] — inteira"'),
        }
    )


def monta_adr(c):
    """Check 4: número repetido e o próximo livre."""
    arquivos = (
        # entre as duas pastas: o achado cai na que está fora de supersedidas/
        "projects/horta/decisoes/0001-canteiro.md",
        "projects/horta/decisoes/0002-adubo.md",
        "projects/horta/decisoes/supersedidas/0002-rega.md",
        # três com o mesmo número pedem dois livres; 0008 não é octal
        "projects/horta/decisoes/0008-sol.md",
        "projects/horta/decisoes/0008-lua.md",
        "projects/horta/decisoes/0008-maré alta.md",
        # as duas em supersedidas/, que sai antes de tudo
        "projects/moinho/decisoes/supersedidas/0003-pedra.md",
        "projects/moinho/decisoes/supersedidas/0003-vento.md",
        "projects/moinho/decisoes/0012-roda.md",
        # o maior número pode estar em supersedidas/
        "projects/rio/decisoes/0004-ponte.md",
        "projects/rio/decisoes/0004-balsa.md",
        "projects/rio/decisoes/supersedidas/0020-vau.md",
        # na raiz do vault, e passando de quatro dígitos
        "decisoes/9999-fim.md",
        "decisoes/9999-comeco.md",
        # o mesmo número noutro projeto não repete
        "projects/farol/decisoes/0001-luz.md",
        "projects/farol/decisoes/0002-torre.md",
        # fora da numeração
        "projects/farol/decisoes/00001-cinco-digitos.md",
        "projects/farol/decisoes/001-tres-digitos.md",
        "projects/farol/decisoes/0001.md",
        "projects/farol/decisoes/0001_sublinhado.md",
        "projects/farol/decisoes/0001-texto.txt",
        "projects/farol/decisoes/rascunhos/0001-rascunho.md",
        "projects/farol/decisoes/supersedidas/velhas/0001-funda.md",
        "projects/farol/outras-decisoes/0001-a.md",
        "projects/farol/outras-decisoes/0001-b.md",
        "projects/farol/0001-solta.md",
        "projects/farol/decisoes/0002-torre.sync-conflict-20200101-000000-ABCDEFG.md",
        "daily/decisoes/0001-c.md",
        "daily/decisoes/0001-d.md",
    )
    c.notas({rel: "" for rel in arquivos})


def monta_bytes(c):
    """CRLF, CR solto e arquivo sem quebra de linha no fim."""
    c.notas(
        {
            "AGENTS.md": (
                "`~/morto/crlf-um`\r\n```\r\n`~/m/crlf-cerca`\r\n```\r\n`~/morto/crlf-dois`\r\n"
            ),
            "CLAUDE.md": "um\n`~/morto/sem-quebra-final`",
            "docs/agents/x.md": "`~/morto/arquivo-seguinte`\n",
            # esquisito: em CRLF o frontmatter não é reconhecido
            "crlf.md": (
                '---\r\nstatus: vigente\r\nsupersedida-por: "[[lf]] — inteira"\r\n---\r\n'
                "[[lf]] [[morto-crlf]]\r\n"
            ),
            "lf.md": '---\nstatus: vigente\nsupersedida-por: "[[crlf]] — inteira"',
            "link-final.md": "[[morto-sem-quebra-final]]",
            "so-cr.md": "um\rdois [[morto-na-linha-um]]\r",
        }
    )


def monta_bytes_invalidos(c):
    """Byte que não é UTF-8, no contrato e na nota."""
    c.notas(
        {
            "AGENTS.md": (
                b"\xff\xfe solto `~/morto/na-linha-do-byte`\n"
                # esquisito: o token com o byte inválido some do relatório
                b"`~/m/byte-\xe7-dentro`\n"
                b"`~/morto/depois-do-byte`\n"
            ),
            "latin1.md": (
                b"a\xe7\xe3o [[morto-na-linha-do-byte]]\n"
                b"[[m-byte-\xe7-dentro]]\n"
                b"[[morto-depois-do-byte]] [[latin1]]\n"
            ),
        }
    )


NOTAS_DE_ORDEM = (
    "Zebra", "abelha", "Abelha-b", "ábaco", "Árvore", "arvore", "arvore-2", "arvore 2", "arvore10",
    "arvore2", "arvore_2", "_solta", "10", "9", "a", "a-b", "a.b", "a/x", "a b/x", "A/y", "ç", "d",
)  # fmt: skip
NOMES_DE_ORDEM = ("b", "B", "á", "a-1", "a1", "Z")


def monta_ordem(c):
    """Nomes que cada locale põe numa ordem: notas, contratos, repos e ADRs."""
    c.notas({f"{n}.md": f"[[morto {n}]]\n" for n in NOTAS_DE_ORDEM})
    c.notas({f"{n}/AGENTS.md": "`~/morto/aninhado`\n" for n in ("mb", "MB", "má", "m-a", "m")})
    cheio = c.dev / "b"
    for n in NOMES_DE_ORDEM:
        c.escreve(c.vault / "docs" / "agents" / f"{n}.md", "`~/morto/doc`\n")
        c.escreve(c.vault / "decisoes" / f"0001-{n}.md")
        c.escreve(c.dev / n / ".claude" / "rules" / "r.md", "`~/morto/regra`\n")
        c.escreve(cheio / ".claude" / "rules" / f"{n}.md", "`~/morto/regra`\n")
        c.escreve(cheio / ".claude" / "agents" / f"{n}.md", "`~/morto/agente`\n")
        c.escreve(cheio / "agents" / "instructions" / f"{n}.md", "`~/morto/instrucao`\n")


def monta_limpo(c):
    """Os quatro checks têm o que ler, e nada a dizer."""
    c.notas(
        {
            "AGENTS.md": "o vault: `~/ObsidianVault`, a nota: [[nova]]\n",
            "nova.md": nota("status: vigente", 'supersede: "[[velha]] — inteira"'),
            "velha.md": nota("status: supersedida", 'supersedida-por: "[[nova]] — inteira"'),
            "decisoes/0001-a.md": "",
            "decisoes/supersedidas/0002-b.md": "",
        }
    )
    c.repo(c.dev / "horta", {"AGENTS.md": "`~/dev/horta/AGENTS.md`\n"})


# --- Os testes ---------------------------------------------------------------


class SaidaInteira:
    """Um cenário nas três formas: sem argumento, --json e --quiet."""

    maxDiff = None
    codigo = 1
    env = {}

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.casa = Casa(tmp.name)
        cls.monta(cls.casa)

    def stderr_do_lint(self, erro):
        return erro

    def confere(self, args, esperado, **env):
        codigo, saida, erro = self.casa.lint(*args, **{**self.env, **env})
        # Em texto só para o diff ser legível; surrogateescape não perde byte.
        self.assertEqual(
            saida.decode("utf-8", "surrogateescape"), esperado.decode("utf-8", "surrogateescape")
        )
        self.assertEqual((codigo, self.stderr_do_lint(erro)), (self.codigo, b""))

    def arquivo(self, ext):
        return (ESPERADO / f"{self.esperado}.{ext}").read_bytes()

    def test_texto(self):
        self.confere([], self.arquivo("txt"))

    def test_json(self):
        esperado = self.arquivo("json")
        json.loads(esperado)
        self.confere(["--json"], esperado)

    def test_quiet(self):
        self.confere(["--quiet"], b"")


class Caminhos(SaidaInteira, unittest.TestCase):
    monta = staticmethod(monta_caminhos)
    esperado = "caminhos"


class Cercas(SaidaInteira, unittest.TestCase):
    monta = staticmethod(monta_cercas)
    esperado = "cercas"


class Contratos(SaidaInteira, unittest.TestCase):
    monta = staticmethod(monta_contratos)
    esperado = "contratos"


class Symlinks(SaidaInteira, unittest.TestCase):
    monta = staticmethod(monta_symlinks)
    esperado = "symlinks"


class Worktrees(SaidaInteira, unittest.TestCase):
    monta = staticmethod(monta_worktrees)
    esperado = "worktrees"


class Wikilinks(SaidaInteira, unittest.TestCase):
    monta = staticmethod(monta_wikilinks)
    esperado = "wikilinks"


class Supersede(SaidaInteira, unittest.TestCase):
    monta = staticmethod(monta_supersede)
    esperado = "supersede"


class Adr(SaidaInteira, unittest.TestCase):
    monta = staticmethod(monta_adr)
    esperado = "adr"


class Bytes(SaidaInteira, unittest.TestCase):
    monta = staticmethod(monta_bytes)
    esperado = "bytes"


class BytesInvalidos(SaidaInteira, unittest.TestCase):
    monta = staticmethod(monta_bytes_invalidos)
    esperado = "bytes_invalidos"

    def stderr_do_lint(self, erro):
        # O gawk avisa do byte inválido citando a linha do próprio programa. O
        # aviso é do interpretador, não do lint: é o único stderr descontado.
        return b"".join(li for li in erro.splitlines(True) if not li.startswith(b"awk: "))


def tem_locale(nome):
    atual = locale.setlocale(locale.LC_COLLATE)
    try:
        locale.setlocale(locale.LC_COLLATE, nome)
    except locale.Error:
        return False
    locale.setlocale(locale.LC_COLLATE, atual)
    return True


COM_PT_BR = unittest.skipUnless(
    tem_locale("pt_BR.UTF-8"), "a máquina não tem o locale pt_BR.UTF-8"
)


class OrdemC(SaidaInteira, unittest.TestCase):
    monta = staticmethod(monta_ordem)
    esperado = "ordem_c"

    @COM_PT_BR
    def test_lc_collate_vale_sobre_lang(self):
        self.confere([], self.arquivo("txt"), LC_ALL="", LANG="pt_BR.UTF-8", LC_COLLATE="C.UTF-8")


@COM_PT_BR
class OrdemPtBr(SaidaInteira, unittest.TestCase):
    monta = staticmethod(monta_ordem)
    esperado = "ordem_pt_br"
    env = {"LC_ALL": "pt_BR.UTF-8"}

    def test_so_com_lang(self):
        self.confere([], self.arquivo("txt"), LC_ALL="", LANG="pt_BR.UTF-8")


class Limpo(SaidaInteira, unittest.TestCase):
    monta = staticmethod(monta_limpo)
    esperado = "limpo"
    codigo = 0


class VaultVazio(SaidaInteira, unittest.TestCase):
    monta = staticmethod(lambda c: None)
    esperado = "limpo"
    codigo = 0


class ArgumentosEAmbiente(unittest.TestCase):
    maxDiff = None
    FORMAS = ([], ["--quiet"], ["--json"])
    NAO_RESPONDEU = (
        "vault-lint: o vault-vinculos não respondeu (o ~/dotfiles/setup.sh o põe no PATH)\n"
    )

    def casa(self, com_vault=True):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Casa(tmp.name, com_vault)

    def confere(self, casa, args, codigo, saida="", erro=""):
        self.assertEqual(casa.lint(*args), (codigo, saida.encode(), erro.encode()), args)

    def test_ajuda(self):
        # Responde antes de olhar o vault, e no meio de outros argumentos.
        casa = self.casa(com_vault=False)
        for args in (["--help"], ["-h"], ["--json", "--help"], ["--help", "--nada"]):
            self.confere(casa, args, 0, AJUDA)

    def test_argumento_invalido(self):
        casa = self.casa(com_vault=False)
        for args, qual in (
            (["--nada"], "--nada"),
            (["--json", "sobra"], "sobra"),
            (["--nada", "--help"], "--nada"),
            (["--js"], "--js"),
            (["--json=1"], "--json=1"),
            (["-q"], "-q"),
            (["--"], "--"),
            ([""], ""),
            (["ação"], "ação"),
        ):
            self.confere(casa, args, 2, erro=f"vault-lint: opção desconhecida: {qual}\n")

    def test_vale_o_ultimo_formato(self):
        casa = self.casa()
        self.confere(casa, ["--json", "--quiet"], 0)
        vazio = '{"vault":"@HOME@/ObsidianVault","findings":[]}\n'
        self.confere(casa, ["--quiet", "--json"], 0, vazio)

    def test_vault_inexistente(self):
        casa = self.casa(com_vault=False)
        erro = "vault-lint: vault não encontrado em @HOME@/ObsidianVault\n"
        for args in self.FORMAS:
            self.confere(casa, args, 2, erro=erro)
        casa.vault.write_text("arquivo, não pasta\n")
        self.confere(casa, [], 2, erro=erro)

    def test_vinculos_falha(self):
        casa = self.casa()
        casa.stub_vinculos('echo "dado parcial"; echo "do vinculos" >&2; exit 1\n')
        for args in self.FORMAS:
            self.confere(casa, args, 2, erro="do vinculos\n" + self.NAO_RESPONDEU)

    def test_vinculos_fora_do_path(self):
        casa = self.casa()
        (casa.bin / "vault-vinculos").unlink()
        codigo, saida, erro = casa.lint()
        self.assertEqual((codigo, saida), (2, b""))
        # Antes dela vem a do shell ("command not found", com o número da linha
        # do script), que não é do lint.
        self.assertEqual(erro.decode().splitlines(True)[-1], self.NAO_RESPONDEU)

    def test_vinculos_sem_o_contrato(self):
        casa = self.casa()
        casa.stub_vinculos('[[ "$1" == repos ]] && exit 0\necho ruido; echo ruido >&2; exit 2\n')
        erro = (
            "vault-lint: o vault-vinculos não conhece o subcomando contrato "
            "(atualize o ~/dotfiles)\n"
        )
        for args in self.FORMAS:
            self.confere(casa, args, 2, erro=erro)


if __name__ == "__main__":
    unittest.main()
