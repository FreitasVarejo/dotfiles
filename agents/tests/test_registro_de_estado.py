"""Aceite do registro `estado-<host>.md`: o que o `coletar-estado.sh --gravar` pode
mudar nele, o que o `--registro` imprime e como o `pendencias` da `fechar` o lê.

Tudo roda num HOME temporário, com um vault inventado e o `vault-vinculos` do repo.
`gh`, `ssh`, `freitask` e os outros executáveis das fontes são falsos no PATH, que
anotam cada chamada em `$HOME/chamadas`: nada sai para a rede."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

AGENTS = Path(__file__).resolve().parents[1]
SKILLS = AGENTS / "skills"
COLETOR = SKILLS / "current-project-state" / "scripts" / "coletar-estado.sh"
VAULT_VINCULOS = AGENTS.parent / "vault" / ".local" / "bin" / "vault-vinculos"

FILA = "## Na sua fila desde"
SECOES = [FILA, "## Decidido na conversa", "## Adiado de propósito", "## Leitura da última rodada"]
DA_MAQUINA = re.compile(r"^(data|host|coletado-em):")

FRONTMATTER = """---
tipo: registro
status: vigente
data: 2001-02-03
host: maquina-antiga
coletado-em: 2001-02-03T04:05:06+00:00
origem: "skill current-project-state"
---
"""
# O texto que o coletor de 30/12 põe entre o frontmatter e a primeira seção.
PREAMBULO = """
# Estado de alfa — registro da skill

**Isto não é spec, e não é cópia do backlog.** Task, commit, ADR e PR vivem no
coletor, que os recalcula em segundos; aqui fica só o que ele não sabe derivar.
Quando este registro divergir do coletor, quem está errado é ele.

Task é citada entre crases, nunca como wikilink: ao arquivar, o `freitask`
reescreve os wikilinks de task do vault inteiro, inclusive no `estado-` da outra
máquina, e este arquivo é só desta (ADR 0032 do workflow-ia).

"""
SECAO_FILA = """## Na sua fila desde
<!-- gerado pelo coletor -->
- PR #7 — visto desde 2001-01-02 · 3 rodadas
- task `ja-saiu` — visto desde 2001-01-03 · 1 rodada

"""
DECIDIDO = """## Decidido na conversa
- 01/02: a cor do botão é azul
  - porque o verde some no fundo

- 02/02: sem segunda tela

"""
ADIADO = """## Adiado de propósito
- trocar a fonte do rodapé

"""
LEITURA = """## Leitura da última rodada
Falta só a `task-esperando`.
"""
MODELO = FRONTMATTER + PREAMBULO + SECAO_FILA + DECIDIDO + ADIADO + LEITURA

OBSERVACAO = """## Observação à mão
O fornecedor responde às terças.

"""
# Tudo o que o "Pronto quando" enumera, num arquivo só, com iscas para quem casar
# as chaves ou a seção por aproximação: chave parecida, chave aninhada, `data:` no
# corpo, título que só começa como o da fila.
FRONTMATTER_COM_EXTRAS = """---
tipo: registro
revisado-por: ana
data: 2001-02-03
data-da-revisao: 2001-02-04
host: maquina-antiga
metas:
  data: 2001-05-06
  host: nenhum
coletado-em: 2001-02-03T04:05:06+00:00
status: vigente
origem: "skill current-project-state"
---
"""
RICO = (
    FRONTMATTER_COM_EXTRAS + PREAMBULO
    + "Bilhete à mão antes da primeira seção.\ndata: 2001-07-08\n\n---\n\nhost: do corpo\n\n"
    + LEITURA + "\n" + OBSERVACAO + "## Na sua fila desde sempre\nOutra seção, de gente.\n\n" + SECAO_FILA
    + DECIDIDO.replace("conversa\n", "conversa  \n", 1)
    + ADIADO.replace("propósito\n", "propósito \n", 1)
)

FALSO = """#!/bin/sh
printf '%s\\n' "$(basename "$0") $*" >>"$HOME/chamadas"
case "$(basename "$0") $*" in
  "freitask projects"*) echo '[{"project": "alfa"}]' ;;
  "freitask list"*) cat "$HOME/tasks.json" ;;
  "freitask statuses"*) echo '[]' ;;
  "gh pr list"*) cat "$HOME/prs.json" ;;
  ssh*) printf 'painel\\tUp 2 days\\n' ;;
  vault-arquivaveis*) echo '{"consultou": true, "motivo": "", "tasks": []}' ;;
esac
exit 0
"""
FALSOS = ["freitask", "gh", "ssh", "vault-lint", "vaultgit", "vault-arquivaveis"]


def fora_da_maquina(texto):
    """O texto sem as três chaves do frontmatter e sem a seção da fila, linha a linha."""
    saida, no_frontmatter, na_fila = [], False, False
    for n, linha in enumerate(texto.splitlines(keepends=True)):
        nua = linha.rstrip("\n")
        if n == 0 and nua == "---":
            no_frontmatter = True
        elif no_frontmatter and nua == "---":
            no_frontmatter = False
        elif no_frontmatter and DA_MAQUINA.match(linha):
            continue
        elif not no_frontmatter and linha.startswith("## "):
            na_fila = nua.rstrip() == FILA
        if not na_fila:
            saida.append(linha)
    return "".join(saida)


def secao_da_fila(texto):
    """As linhas da seção da fila, sem o título; o teste falha se houver mais de uma."""
    achadas, dentro = [], False
    for linha in texto.splitlines(keepends=True):
        if linha.startswith("## "):
            dentro = linha.rstrip() == FILA
            if dentro:
                achadas.append([])
        elif dentro:
            achadas[-1].append(linha)
    assert len(achadas) == 1, "esperava uma seção da fila, achei %d em:\n%s" % (len(achadas), texto)
    return achadas[0]


def itens_da_fila(texto):
    return [linha.rstrip("\n") for linha in secao_da_fila(texto) if linha.startswith("- ")]


def chaves(texto):
    """As chaves de primeiro nível do frontmatter, em pares e na ordem do arquivo."""
    bloco = texto.split("---\n", 2)[1]
    return [tuple(linha.split(": ", 1)) for linha in bloco.splitlines() if re.match(r"^[\w-]+: ", linha)]


class ComVault(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(os.path.realpath(tmp.name))
        bin_dir = self.home / "bin"
        bin_dir.mkdir()
        (bin_dir / "vault-vinculos").symlink_to(VAULT_VINCULOS)
        for nome in FALSOS:
            (bin_dir / nome).write_text(FALSO)
            (bin_dir / nome).chmod(0o755)
        self.env = {
            **os.environ,
            "HOME": str(self.home), "PATH": "%s:%s" % (bin_dir, os.environ["PATH"]),
            "VAULT_HOSTNAME": "bancada", "XDG_RUNTIME_DIR": str(self.home / "run"),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CEILING_DIRECTORIES": str(self.home),
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
        }
        self.env.pop("FECHAR_VAULT", None)
        self.env.pop("FREITASK_VAULT", None)

        vault = self.home / "ObsidianVault"
        self.projeto = vault / "projects" / "alfa"
        (self.projeto / "tasks").mkdir(parents=True)
        self.registro = self.projeto / "estado-bancada.md"
        task = self.projeto / "tasks" / "task-esperando.md"
        task.write_text("> [!question] Task inventada\n")
        (vault / "hosts").mkdir()
        (vault / "hosts" / "caixa.md").write_text("---\ntags: [alfa]\n---\n# caixa — servidor inventado\n")
        (self.home / "tasks.json").write_text(json.dumps([{
            "id": "task-esperando", "project": "alfa", "path": str(task), "archived": None,
            "status": "Homologação", "callout": "question", "title": "Task inventada", "desc": "",
            "hidden": False, "status_num": 4}]))
        (self.home / "prs.json").write_text(json.dumps([{
            "number": 7, "title": "PR inventada", "headRefName": "x", "updatedAt": "2001-01-02T00:00:00Z",
            "isDraft": False, "reviewDecision": "", "author": {"login": "ana"}}]))

        # Um repo do projeto com remote no GitHub: sem ele, nem o coletor inteiro chamaria o gh.
        self.repo = self.home / "dev" / "app"
        self.repo.mkdir(parents=True)
        (self.repo / "AGENTS.md").write_text("Backlog em projects/alfa/tasks\n")
        for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "inicial"],
                     ["remote", "add", "origin", "git@github.com:exemplo/app.git"]):
            subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True, capture_output=True)

    def roda(self, *args):
        return subprocess.run([str(COLETOR), *args], cwd=self.home, env=self.env, capture_output=True, timeout=60)

    def ok(self, *args):
        r = self.roda(*args)
        self.assertEqual(r.returncode, 0, "%s saiu %d: %s" % (" ".join(args), r.returncode, r.stderr.decode()))
        return r.stdout.decode()

    def escreve(self, texto):
        self.registro.write_bytes(texto.encode())

    def le(self):
        return self.registro.read_bytes().decode()

    def grava(self, texto=None):
        if texto is not None:
            self.escreve(texto)
        self.ok("alfa", "--gravar", "--json")
        return self.le()

    def chamadas(self):
        """As chamadas aos falsos desde a última leitura."""
        arquivo = self.home / "chamadas"
        linhas = arquivo.read_text().splitlines() if arquivo.exists() else []
        arquivo.unlink(missing_ok=True)
        return linhas


class GravarSobreRegistroExistente(ComVault):
    def confere(self, antes):
        depois = self.grava(antes)
        self.assertEqual(fora_da_maquina(depois), fora_da_maquina(antes))
        return depois

    def test_registro_so_com_o_modelo(self):
        self.confere(MODELO)

    def test_secao_de_titulo_desconhecido_fica(self):
        self.confere(MODELO.replace(ADIADO, ADIADO + OBSERVACAO))

    def test_texto_a_mao_antes_da_primeira_secao_fica(self):
        self.confere(MODELO.replace(FILA, "Bilhete à mão.\n\n" + FILA, 1))

    def test_chave_a_mais_no_frontmatter_fica(self):
        self.confere(MODELO.replace(FRONTMATTER, FRONTMATTER_COM_EXTRAS))

    def test_ordem_das_secoes_fica_com_a_fila_por_ultimo(self):
        self.confere_dois_gravar(FRONTMATTER + PREAMBULO + LEITURA + "\n" + DECIDIDO + ADIADO + SECAO_FILA.rstrip("\n") + "\n")

    def test_secao_de_titulo_com_espaco_no_fim_fica(self):
        for titulo in SECOES[1:]:
            with self.subTest(titulo=titulo):
                self.confere(MODELO.replace(titulo + "\n", titulo + "  \n"))

    def test_linhas_em_branco_simbolos_e_fim_sem_quebra_ficam(self):
        # Texto que um sed, um printf ou um `$(...)` estragaria no caminho.
        leitura = "## Leitura da última rodada\n\n\n100%s & \\1 \\n `$HOME` $(date)\t\n  recuo   \n\n\nsem quebra no fim"
        self.confere(MODELO.replace(LEITURA, leitura))

    def test_as_tres_chaves_e_a_fila_sao_atualizadas(self):
        depois = self.confere(MODELO)
        valores = dict(chaves(depois))
        self.assertEqual([k for k, _ in chaves(depois)], [k for k, _ in chaves(MODELO)])
        self.assertEqual(valores["host"], "bancada")
        self.assertRegex(valores["coletado-em"], r"^20\d\d-\d\d-\d\dT\d\d:\d\d:\d\d")
        self.assertGreater(valores["data"], "2001-02-03")
        # O que já estava guarda a data e ganha uma rodada, o novo entra e o que saiu some.
        self.assertEqual(itens_da_fila(depois), [
            "- PR #7 — visto desde 2001-01-02 · 4 rodadas",
            "- task `task-esperando` — visto desde %s · 1 rodada" % valores["data"],
        ])

    def test_fila_de_titulo_com_espaco_no_fim_e_a_mesma_fila(self):
        depois = self.confere(MODELO.replace(FILA + "\n", FILA + " \n"))
        self.assertIn("- PR #7 — visto desde 2001-01-02 · 4 rodadas", itens_da_fila(depois))

    def confere_dois_gravar(self, antes):
        """Dois `--gravar` seguidos: do primeiro para o segundo só andam a hora e a contagem de rodadas."""
        def sem_contagem(texto):
            linhas = [l for l in texto.splitlines(keepends=True) if not l.startswith("coletado-em:")]
            return re.sub(r"· \d+ rodadas?", "· N", "".join(linhas))

        primeiro = self.confere(antes)
        segundo = self.grava()
        self.assertEqual(sem_contagem(segundo), sem_contagem(primeiro))
        return primeiro, segundo

    def test_registro_com_tudo_atravessa_dois_gravar_sem_acumular_nada(self):
        def brancos_no_fim_da_fila(texto):
            secao = "".join(secao_da_fila(texto))
            return len(secao) - len(secao.rstrip("\n"))

        primeiro, segundo = self.confere_dois_gravar(RICO)
        self.assertEqual(brancos_no_fim_da_fila(primeiro), brancos_no_fim_da_fila(RICO))
        self.assertIn("- PR #7 — visto desde 2001-01-02 · 5 rodadas", itens_da_fila(segundo))
        # Nem temporário esquecido ao lado do registro.
        self.assertEqual(sorted(p.name for p in self.projeto.iterdir()), ["estado-bancada.md", "tasks"])


class GravarSemFilaNoRegistro(ComVault):
    def test_a_secao_da_fila_passa_a_existir_e_nada_se_perde(self):
        # A posição da seção nova não é fixada, nem as linhas em branco em volta dela.
        antes = MODELO.replace(SECAO_FILA, "").replace(ADIADO, ADIADO + OBSERVACAO)
        self.escreve(antes)
        prosa = json.loads(self.ok("alfa", "--json", "--sem-rede"))["registro"]
        depois = self.grava()
        self.assertEqual([i.split(" — ")[0] for i in itens_da_fila(depois)], ["- PR #7", "- task `task-esperando`"])

        def cheias(texto):
            return [l for l in fora_da_maquina(texto).splitlines() if l.strip()]

        self.assertEqual(cheias(depois), cheias(antes))
        relido = json.loads(self.ok("alfa", "--json", "--sem-rede"))["registro"]
        for chave in ("decidido", "adiado", "leitura"):
            self.assertEqual(relido[chave], prosa[chave])


class GravarSemRegistro(ComVault):
    def test_cria_o_modelo(self):
        texto = self.grava()
        valores = dict(chaves(texto))
        self.assertEqual([k for k, _ in chaves(texto)], ["tipo", "status", "data", "host", "coletado-em", "origem"])
        self.assertEqual(
            (valores["tipo"], valores["status"], valores["host"], valores["origem"]),
            ("registro", "vigente", "bancada", '"skill current-project-state"'))
        self.assertRegex(valores["data"], r"^20\d\d-\d\d-\d\d$")
        self.assertRegex(valores["coletado-em"], r"^20\d\d-\d\d-\d\dT\d\d:\d\d:\d\d")
        self.assertEqual([l for l in texto.splitlines() if l.startswith("## ")], SECOES)
        self.assertEqual(itens_da_fila(texto), [
            "- PR #7 — visto desde %s · 1 rodada" % valores["data"],
            "- task `task-esperando` — visto desde %s · 1 rodada" % valores["data"],
        ])


class LerRegistro(ComVault):
    def registro_do_json(self):
        return json.loads(self.ok("alfa", "--json"))["registro"]

    def test_titulo_com_espaco_no_fim_e_lido_como_a_secao_dele(self):
        self.escreve(MODELO)
        esperado = self.registro_do_json()
        self.assertEqual(esperado["fila"][0], {"chave": "PR #7", "desde": "2001-01-02", "rodadas": 3})
        self.assertEqual(esperado["adiado"], "- trocar a fonte do rodapé")
        texto = MODELO
        for titulo in SECOES:
            texto = texto.replace(titulo + "\n", titulo + "  \n")
        self.escreve(texto)
        self.assertEqual(self.registro_do_json(), esperado)

    def test_registro_imprime_o_mesmo_que_o_json(self):
        for caso, texto in (("sem arquivo", None), ("modelo", MODELO), ("rico", RICO)):
            with self.subTest(caso):
                if texto is not None:
                    self.escreve(texto)
                esperado = self.registro_do_json()
                self.assertEqual(esperado["existe"], texto is not None)
                self.assertEqual(json.loads(self.ok("--registro", "alfa")), esperado)
                if texto is None:
                    self.assertFalse(self.registro.exists())
                else:
                    self.assertEqual(self.le(), texto)

    def test_registro_nao_consulta_as_outras_fontes(self):
        self.escreve(MODELO)
        self.ok("alfa", "--json")
        inteiro = self.chamadas()
        for fonte in ("gh ", "ssh ", "freitask list", "vault-lint", "vaultgit ", "vault-arquivaveis"):
            self.assertTrue([c for c in inteiro if c.startswith(fonte)], "o falso de %r não foi chamado" % fonte)
        self.ok("--registro", "alfa")
        # `freitask projects` é o vault-vinculos resolvendo o nome do projeto, não o backlog.
        self.assertEqual([c for c in self.chamadas() if not c.startswith("freitask projects")], [])

    def test_registro_com_gravar_sai_2_e_nao_escreve(self):
        self.ok("--registro", "alfa")  # sozinha a opção existe: o 2 abaixo é da combinação
        for args in (["--registro", "alfa", "--gravar"], ["--gravar", "alfa", "--registro"]):
            for texto in (None, MODELO):
                with self.subTest(args=args, existe=texto is not None):
                    self.registro.unlink(missing_ok=True)
                    if texto is not None:
                        self.escreve(texto)
                    self.assertEqual(self.roda(*args).returncode, 2)
                    self.assertEqual(self.le() if self.registro.exists() else None, texto)


class PendenciasDaFechar(ComVault):
    """O script inteiro, copiado ao lado de um coletor que anota os argumentos e repassa ao do repo."""

    def setUp(self):
        super().setUp()
        skills = self.home / "skills"
        shutil.copytree(SKILLS / "fechar", skills / "fechar")
        # O `pendencias` carrega o dono dos toques a partir de onde ele está.
        (self.home / "travas").mkdir()
        shutil.copy(SKILLS.parent / "travas" / "toques.py", self.home / "travas" / "toques.py")
        espia = skills / "current-project-state" / "scripts" / "coletar-estado.sh"
        espia.parent.mkdir(parents=True)
        espia.write_text('#!/bin/sh\nprintf \'%%s\\n\' "$*" >>"$HOME/coletor"\nexec "%s" "$@"\n' % COLETOR)
        espia.chmod(0o755)
        self.script = skills / "fechar" / "scripts" / "pendencias"

    def secao_do_registro(self):
        r = subprocess.run([sys.executable, "-I", str(self.script), "--sem-rede"], cwd=self.repo, env=self.env,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return re.search(r"^## registro dos projetos[^\n]*\n(.*?)\n\n## ", r.stdout, re.S | re.M).group(1).split("\n")

    def test_a_secao_do_registro_sai_como_antes(self):
        self.escreve(MODELO)
        self.assertEqual(self.secao_do_registro(), [
            "### alfa (projects/alfa/estado-bancada.md)",
            "decidido na conversa:",
            "  - 01/02: a cor do botão é azul",
            "    - porque o verde some no fundo",
            "  - 02/02: sem segunda tela",
            "adiado de propósito:",
            "  - trocar a fonte do rodapé",
        ])

    def test_secao_vazia_e_registro_ausente_saem_como_antes(self):
        self.assertEqual(self.secao_do_registro(),
                         ["### alfa: sem registro nesta máquina (projects/alfa/estado-bancada.md)"])
        self.escreve(MODELO.replace(ADIADO, "## Adiado de propósito\n\n"))
        self.assertEqual(self.secao_do_registro()[-1], "adiado de propósito: nada")

    def test_o_coletor_e_chamado_com_registro(self):
        self.escreve(MODELO)
        self.secao_do_registro()
        chamadas = (self.home / "coletor").read_text().splitlines()
        self.assertTrue(chamadas)
        for chamada in chamadas:
            self.assertIn("--registro", chamada.split())


if __name__ == "__main__":
    unittest.main()
