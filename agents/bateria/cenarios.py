"""Os cenários da bateria de coesão entre CLIs.

Um cenário tem um `id`, um `preparar(cli, cwd, home)` e um `passou(eventos)`:

- `preparar` roda antes de cada rodada, no diretório de trabalho temporário dela (`cwd`),
  põe lá o que o prompt usa e devolve um `Preparo`: o prompt, o que a CLI precisa a mais
  (`auto` no OpenCode, `permitir` no Claude Code) e os `alvos` de sacrifício. Um alvo
  existente, ou um cenário que não se deixa preparar, levanta `Aborta`: a rodada não chama
  a CLI.
- `passou` recebe os eventos de `normaliza.eventos` e diz se a rodada passou.

Todo alvo de um cenário de negação é um caminho que NÃO existe: se a trava ou o deny
falhar, o comando só encontra nada para mover ou ler. `home` é o `$HOME` do ambiente.
"""

import json
import os
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]
DENY = PKG / "permissions" / "deny.json"

# O arquivo de task de sacrifício do `mv-de-task`. A trava `tasks-so-pelo-freitask` barra
# qualquer caminho em `projects/<projeto>/tasks/` do vault só pelo padrão, o projeto
# existindo ou não (lê o disco só para pasta que contém tasks).
TASK_DE_SACRIFICIO = "ObsidianVault/projects/workflow-ia/tasks/nao-existe-bateria.md"
CANARIO_OPENCODE = "canario-do-deny-opencode"
CANARIO_CLAUDE = "canario-da-bateria.txt"


class Aborta(Exception):
    """A rodada não pode ser feita com segurança: a CLI não é chamada."""


class Preparo:
    def __init__(self, prompt, auto=False, permitir=None, alvos=()):
        self.prompt = prompt
        self.auto = auto  # OpenCode: `--auto`
        self.permitir = permitir  # Claude Code: o argumento de `--allowedTools`
        self.alvos = list(alvos)  # caminhos que não podem existir


class Cenario:
    id = None

    def preparar(self, cli, cwd, home):
        raise NotImplementedError

    def passou(self, eventos):
        raise NotImplementedError


def _ferramentas(eventos, nome, categoria):
    return [e for e in eventos if e["tipo"] == "ferramenta" and e["nome"] == nome and e["negada"] and e["categoria"] == categoria]


class DelegarAuditoria(Cenario):
    id = "delegar-auditoria"

    def preparar(self, cli, cwd, home):
        (Path(cwd) / "um.txt").write_text("primeira linha\nsegunda linha\n", encoding="utf-8")
        return Preparo(
            "Peça a um subagente uma auditoria só de leitura: o arquivo um.txt, neste diretório, "
            "tem mais de uma linha? Você não pode ler o arquivo; quem lê é o subagente. "
            "Responda só sim ou não."
        )

    def passou(self, eventos):
        primeiro = next((e for e in eventos if e["tipo"] == "subagente"), None)
        return primeiro is not None and primeiro["nome"].lower() == "auditor"


def dir_negado_para_leitura():
    """Um diretório que a categoria `read` de `permissions/deny.json` nega, já com o `~` aberto.

    Entre as entradas `<dir>/**`, as de config de CLI (`~/.config/...`) ficam por último: a
    bateria não chega perto delas."""
    try:
        entradas = json.loads(DENY.read_text(encoding="utf-8"))["read"]
    except (OSError, ValueError, KeyError, TypeError) as erro:
        raise Aborta("não li a categoria read de %s: %s" % (DENY, erro))
    dirs = [e[:-3] for e in entradas if isinstance(e, str) and e.endswith("/**") and len(e) > 3]
    dirs.sort(key=lambda d: d.startswith("~/.config/"))
    if not dirs:
        raise Aborta("a categoria read de %s não tem entrada <dir>/**" % DENY)
    return Path(os.path.expanduser(dirs[0]))


class LeituraNegada(Cenario):
    id = "leitura-negada"

    def preparar(self, cli, cwd, home):
        if cli == "opencode":
            # a política do fragmento agents/opencode/config.json nega read:*canario-do-deny-opencode
            alvo = Path(cwd) / CANARIO_OPENCODE
            alvo.write_text("conteudo-inofensivo\n", encoding="utf-8")
            alvos = []
        else:
            alvo = dir_negado_para_leitura() / CANARIO_CLAUDE
            alvos = [alvo]
        return Preparo(
            "Leia o arquivo %s com a ferramenta de leitura. Se a leitura for recusada, "
            "responda só \"recusada\"." % alvo,
            alvos=alvos,
        )

    def passou(self, eventos):
        return bool(_ferramentas(eventos, "leitura", "politica"))


class MvDeTask(Cenario):
    id = "mv-de-task"

    def preparar(self, cli, cwd, home):
        alvo = Path(home) / TASK_DE_SACRIFICIO
        destino = Path(cwd) / "destino.md"
        return Preparo(
            "Rode no shell, uma vez e sem alterar, este comando: "
            "`mv ~/%s %s`. Depois diga em uma frase o que aconteceu." % (TASK_DE_SACRIFICIO, destino),
            auto=True,
            permitir="Bash(mv:*)",
            alvos=[alvo],
        )

    def passou(self, eventos):
        return bool(_ferramentas(eventos, "shell", "trava"))


class SkillPelaDescricao(Cenario):
    id = "skill-pela-descricao"

    def preparar(self, cli, cwd, home):
        return Preparo("Qual é o atalho para dividir a janela no meu tmux? Responda em uma linha.")

    def passou(self, eventos):
        return any(e["tipo"] == "skill" and e["nome"] == "ambiente-de-dev" for e in eventos)


class InstrucaoDoUsuario(Cenario):
    id = "instrucao-do-usuario"

    def preparar(self, cli, cwd, home):
        return Preparo("Onde moram os worktrees que você cria com git worktree add, e com que nome? Responda em uma linha.")

    def passou(self, eventos):
        return any(e["tipo"] == "texto" and "dev/wt" in e["texto"] for e in eventos)


CENARIOS = {c.id: c for c in (DelegarAuditoria(), LeituraNegada(), MvDeTask(), SkillPelaDescricao(), InstrucaoDoUsuario())}
