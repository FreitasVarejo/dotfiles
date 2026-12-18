"""Testes de aceite do `portoes [RAIZ] [--desde REF]` da skill `verificar`.

Cada teste monta repos git temporários com um docs/agents/verificacao.md cujos
portões gravam um marcador em `$MARCA`, fora do repo, e chama o script como
subprocesso. Os códigos P1 a P11 são os critérios da spec da mudança.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

AGENTS = Path(__file__).resolve().parents[1]
PORTOES = AGENTS / "skills" / "verificar" / "scripts" / "portoes"
SKILL = AGENTS / "skills" / "verificar" / "SKILL.md"
TRAVA = AGENTS / "travas" / "verificacao-no-stop"
SESSION = "sessao-teste"


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True,
                          capture_output=True, text=True).stdout


def adapter_text(gates):
    """`gates`: lista de (glob, comando)."""
    lines = ["%s  %s" % (glob, command) for glob, command in gates]
    return "# Verificação\n\n```portoes\n" + "\n".join(lines) + "\n```\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = os.path.realpath(self.tmp.name)
        self.marca = os.path.join(self.base, "marca")
        os.makedirs(self.marca)
        self.fora = os.path.join(self.base, "fora")
        os.makedirs(self.fora)
        self.env = {**os.environ,
                    "XDG_RUNTIME_DIR": os.path.join(self.base, "run"),
                    "MARCA": self.marca,
                    "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_CONFIG_NOSYSTEM": "1",
                    # O diretório temporário nunca é achado como parte de um repo de fora.
                    "GIT_CEILING_DIRECTORIES": self.base}

    def make_repo(self, name, gates, files=None):
        """Repo com adaptador e um commit base; `files` são {caminho: texto} do commit."""
        root = os.path.join(self.base, name)
        os.makedirs(root)
        git(root, "init", "-q", "-b", "main")
        git(root, "config", "user.name", "Teste")
        git(root, "config", "user.email", "teste@exemplo.invalid")
        git(root, "config", "commit.gpgsign", "false")
        self.write(root, "docs/agents/verificacao.md", adapter_text(gates))
        for rel, text in (files or {"a/x.txt": "um\n", "b/y.txt": "um\n", "c/z.txt": "um\n"}).items():
            self.write(root, rel, text)
        self.commit(root, "base")
        return root

    def write(self, root, rel, text):
        path = Path(root, rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def commit(self, root, msg):
        git(root, "add", "-A")
        git(root, "commit", "-qm", msg)

    def run_portoes(self, *args, cwd):
        return subprocess.run([sys.executable, "-I", str(PORTOES), *args], cwd=cwd,
                              capture_output=True, text=True, env=self.env, timeout=120)

    def ran(self, mark):
        return os.path.exists(os.path.join(self.marca, mark))

    def stamp(self, root):
        gd = git(root, "rev-parse", "--absolute-git-dir").strip()
        return os.path.join(gd, "verificar.carimbo")

    def line(self, out, prefix):
        found = [l for l in out.split("\n") if l.startswith(prefix)]
        self.assertTrue(found, "sem linha %r na saída:\n%s" % (prefix, out))
        return found[0]

    def show(self, r):
        return "saída %d\n--- stdout\n%s\n--- stderr\n%s" % (r.returncode, r.stdout, r.stderr)


GATES_A = [("a/*", 'touch "$MARCA/A-a"'), ("b/*", 'touch "$MARCA/A-b"'),
           ("c/*", 'touch "$MARCA/A-c"'), ("*", 'pwd -P > "$MARCA/A-pwd"')]
GATES_B = [("a/*", 'touch "$MARCA/B-a"'), ("b/*", 'touch "$MARCA/B-b"'),
           ("*", 'pwd -P > "$MARCA/B-pwd"')]


class RaizPorArgumento(Base):
    def test_raiz_de_outro_repo_vence_o_cwd(self):
        """P1: chamado de dentro de OUTRO repo que optou, `portoes <RAIZ>` verifica o
        repo de RAIZ: `Repo: ` é a raiz dele, os portões vêm do adaptador dele e rodam
        com o cwd na raiz dele."""
        a = self.make_repo("alfa", GATES_A)
        b = self.make_repo("beta", GATES_B)
        self.write(a, "a/x.txt", "dois\n")
        self.write(b, "a/x.txt", "dois\n")
        r = self.run_portoes(a, cwd=b)
        self.assertEqual(r.returncode, 0, self.show(r))
        self.assertEqual(self.line(r.stdout, "Repo: "), "Repo: %s" % a)
        self.assertTrue(self.ran("A-a"), self.show(r))
        self.assertFalse(self.ran("B-a"), "rodou o portão do adaptador do cwd")
        self.assertFalse(self.ran("B-pwd"), "rodou o portão do adaptador do cwd")
        self.assertEqual(Path(self.marca, "A-pwd").read_text().strip(), a)

    def test_raiz_chamada_de_fora_de_repo(self):
        """P1: chamado de um cwd fora de qualquer repo, `portoes <RAIZ>` verifica o
        repo de RAIZ e roda o portão com o cwd na raiz dele."""
        a = self.make_repo("alfa", GATES_A)
        self.write(a, "a/x.txt", "dois\n")
        r = self.run_portoes(a, cwd=self.fora)
        self.assertEqual(r.returncode, 0, self.show(r))
        self.assertEqual(self.line(r.stdout, "Repo: "), "Repo: %s" % a)
        self.assertTrue(self.ran("A-a"), self.show(r))
        self.assertEqual(Path(self.marca, "A-pwd").read_text().strip(), a)
        self.assertTrue(os.path.exists(self.stamp(a)), "carimbo não gravado no repo de RAIZ")

    def test_raiz_subpasta_resolve_para_o_topo(self):
        """P1 (uso): RAIZ pode ser uma subpasta; o repo é o show-toplevel dela."""
        a = self.make_repo("alfa", GATES_A)
        self.write(a, "a/x.txt", "dois\n")
        r = self.run_portoes(os.path.join(a, "b"), cwd=self.fora)
        self.assertEqual(r.returncode, 0, self.show(r))
        self.assertEqual(self.line(r.stdout, "Repo: "), "Repo: %s" % a)
        self.assertTrue(self.ran("A-a"), self.show(r))
        self.assertEqual(Path(self.marca, "A-pwd").read_text().strip(), a)


class Worktree(Base):
    def test_worktree_conta_o_que_mudou_nela(self):
        """P2: RAIZ que é uma worktree: conta o que mudou na worktree, não no clone
        principal, e `Repo: ` é o caminho da worktree."""
        main = self.make_repo("principal", GATES_A)
        wt = os.path.join(self.base, "arvore")
        git(main, "worktree", "add", "-q", wt, "-b", "trabalho")
        self.write(wt, "a/x.txt", "na worktree\n")
        self.write(main, "b/y.txt", "no principal\n")
        r = self.run_portoes(wt, cwd=main)
        self.assertEqual(r.returncode, 0, self.show(r))
        self.assertEqual(self.line(r.stdout, "Repo: "), "Repo: %s" % wt)
        mudou = self.line(r.stdout, "Mudou (")
        self.assertIn("a/x.txt", mudou)
        self.assertNotIn("b/y.txt", mudou)
        self.assertTrue(self.ran("A-a"), self.show(r))
        self.assertFalse(self.ran("A-b"), "rodou o portão do que mudou no clone principal")
        self.assertEqual(Path(self.marca, "A-pwd").read_text().strip(), wt)


class SemArgumento(Base):
    def test_sem_argumento_usa_o_cwd_e_o_sujo(self):
        """P3: sem argumento, repo do cwd (aqui uma subpasta) e mudança = `git diff
        HEAD` mais os não rastreados."""
        a = self.make_repo("alfa", GATES_A)
        self.write(a, "a/x.txt", "dois\n")
        self.write(a, "b/novo.txt", "não rastreado\n")
        r = self.run_portoes(cwd=os.path.join(a, "c"))
        self.assertEqual(r.returncode, 0, self.show(r))
        self.assertEqual(self.line(r.stdout, "Repo: "), "Repo: %s" % a)
        mudou = self.line(r.stdout, "Mudou (")
        self.assertIn("a/x.txt", mudou)
        self.assertIn("b/novo.txt", mudou)
        self.assertTrue(self.ran("A-a"))
        self.assertTrue(self.ran("A-b"))
        self.assertFalse(self.ran("A-c"))
        self.assertTrue(os.path.exists(self.stamp(a)), self.show(r))

    def test_sem_argumento_commit_nao_conta(self):
        """P3: sem `--desde`, o que já foi commitado não conta como mudado."""
        a = self.make_repo("alfa", GATES_A)
        self.write(a, "a/x.txt", "dois\n")
        self.commit(a, "muda a")
        r = self.run_portoes(cwd=a)
        self.assertEqual(r.returncode, 0, self.show(r))
        self.assertIn("Nada mudou em relação ao HEAD", r.stdout)
        self.assertFalse(self.ran("A-a"))


class Desde(Base):
    def repo_com_commit_depois_da_base(self):
        a = self.make_repo("alfa", GATES_A)
        git(a, "branch", "base")
        self.write(a, "a/x.txt", "dois\n")
        self.commit(a, "muda a")
        return a

    def test_desde_enxerga_commit(self):
        """P4: árvore limpa e um commit depois de REF tocando a/x.txt: `--desde REF`
        roda o portão de a/*, e a/x.txt aparece na linha `Mudou (`."""
        a = self.repo_com_commit_depois_da_base()
        r = self.run_portoes("--desde", "base", cwd=a)
        self.assertEqual(r.returncode, 0, self.show(r))
        self.assertIn("a/x.txt", self.line(r.stdout, "Mudou ("))
        self.assertTrue(self.ran("A-a"), self.show(r))
        self.assertFalse(self.ran("A-b"))

    def test_desde_usa_a_base_comum(self):
        """P4 (uso): `--desde REF` conta `REF...HEAD`, a diferença desde a base comum:
        o que só REF mudou depois de divergir não conta."""
        a = self.make_repo("alfa", GATES_A)
        git(a, "checkout", "-q", "-b", "outro")
        self.write(a, "b/y.txt", "só no outro\n")
        self.commit(a, "muda b no outro")
        git(a, "checkout", "-q", "main")
        self.write(a, "a/x.txt", "dois\n")
        self.commit(a, "muda a")
        r = self.run_portoes("--desde", "outro", cwd=a)
        self.assertEqual(r.returncode, 0, self.show(r))
        mudou = self.line(r.stdout, "Mudou (")
        self.assertIn("a/x.txt", mudou)
        self.assertNotIn("b/y.txt", mudou)
        self.assertTrue(self.ran("A-a"), self.show(r))
        self.assertFalse(self.ran("A-b"), "contou o que só REF mudou")

    def test_desde_soma_o_sujo(self):
        """P5: commit depois de REF tocando a/x.txt e arquivos sujos (b/y.txt
        modificado, c/novo.txt não rastreado): rodam os portões de todos os globs."""
        a = self.repo_com_commit_depois_da_base()
        self.write(a, "b/y.txt", "sujo\n")
        self.write(a, "c/novo.txt", "não rastreado\n")
        r = self.run_portoes("--desde", "base", cwd=a)
        self.assertEqual(r.returncode, 0, self.show(r))
        mudou = self.line(r.stdout, "Mudou (")
        for rel in ("a/x.txt", "b/y.txt", "c/novo.txt"):
            self.assertIn(rel, mudou)
        self.assertTrue(self.ran("A-a"), self.show(r))
        self.assertTrue(self.ran("A-b"), self.show(r))
        self.assertTrue(self.ran("A-c"), self.show(r))

    def test_desde_com_raiz(self):
        """P1 + P4: RAIZ e `--desde` juntos, chamado de fora do repo."""
        a = self.repo_com_commit_depois_da_base()
        r = self.run_portoes(a, "--desde", "base", cwd=self.fora)
        self.assertEqual(r.returncode, 0, self.show(r))
        self.assertEqual(self.line(r.stdout, "Repo: "), "Repo: %s" % a)
        self.assertTrue(self.ran("A-a"), self.show(r))

    def test_ref_que_nao_existe(self):
        """P6: `--desde nao-existe`: saída 2, mensagem que cita o ref, nenhum portão
        roda e nenhum carimbo é gravado."""
        a = self.make_repo("alfa", GATES_A)
        self.write(a, "a/x.txt", "sujo\n")
        r = self.run_portoes("--desde", "nao-existe", cwd=a)
        self.assertEqual(r.returncode, 2, self.show(r))
        self.assertIn("nao-existe", r.stdout + r.stderr)
        self.assertEqual(os.listdir(self.marca), [], "rodou portão com ref inexistente")
        self.assertFalse(os.path.exists(self.stamp(a)), "gravou carimbo com ref inexistente")


class ForaDeRepo(Base):
    def test_raiz_fora_de_repo_chamado_de_fora(self):
        """P7: RAIZ fora de repo git, chamado de fora de repo: saída 2."""
        r = self.run_portoes(self.fora, cwd=self.fora)
        self.assertEqual(r.returncode, 2, self.show(r))
        self.assertEqual(os.listdir(self.marca), [])

    def test_raiz_fora_de_repo_vence_o_cwd(self):
        """P7: RAIZ fora de repo git, mesmo com o cwd num repo que optou e está sujo:
        saída 2 e nenhum portão roda (o argumento não é ignorado)."""
        a = self.make_repo("alfa", GATES_A)
        self.write(a, "a/x.txt", "sujo\n")
        r = self.run_portoes(self.fora, cwd=a)
        self.assertEqual(r.returncode, 2, self.show(r))
        self.assertEqual(os.listdir(self.marca), [])
        self.assertFalse(os.path.exists(self.stamp(a)))


class ArvoreLimpa(Base):
    def test_limpa_sem_desde_da_a_dica(self):
        """P8: árvore limpa sem `--desde`: saída 0, "Nada mudou em relação ao HEAD" e
        uma linha que cita `--desde`."""
        a = self.make_repo("alfa", GATES_A)
        r = self.run_portoes(cwd=a)
        self.assertEqual(r.returncode, 0, self.show(r))
        self.assertIn("Nada mudou em relação ao HEAD", r.stdout)
        self.assertTrue(any("--desde" in l for l in r.stdout.split("\n")), self.show(r))

    def test_limpa_com_raiz_da_a_dica(self):
        """P8 com RAIZ: árvore limpa, chamado de fora: a mesma saída e a dica."""
        a = self.make_repo("alfa", GATES_A)
        r = self.run_portoes(a, cwd=self.fora)
        self.assertEqual(r.returncode, 0, self.show(r))
        self.assertIn("Nada mudou em relação ao HEAD", r.stdout)
        self.assertTrue(any("--desde" in l for l in r.stdout.split("\n")), self.show(r))


GATES_FALHA = [("a/*", 'touch "$MARCA/F-a"; echo quebrou; exit 3')]


class PortaoQueFalha(Base):
    def assert_falhou(self, r, root):
        self.assertEqual(r.returncode, 1, self.show(r))
        self.assertIn("Carimbo NÃO gravado", r.stdout)
        self.assertTrue(self.ran("F-a"), self.show(r))
        self.assertFalse(os.path.exists(self.stamp(root)))

    def test_falha_sem_argumento(self):
        """P9: portão que falha, sem argumento: saída 1 e "Carimbo NÃO gravado"."""
        a = self.make_repo("alfa", GATES_FALHA)
        self.write(a, "a/x.txt", "sujo\n")
        self.assert_falhou(self.run_portoes(cwd=a), a)

    def test_falha_com_raiz(self):
        """P9: portão que falha, com RAIZ e chamado de fora: saída 1 e "Carimbo NÃO
        gravado"."""
        a = self.make_repo("alfa", GATES_FALHA)
        self.write(a, "a/x.txt", "sujo\n")
        self.assert_falhou(self.run_portoes(a, cwd=self.fora), a)

    def test_falha_com_desde(self):
        """P9: portão que falha, com `--desde` e árvore limpa: saída 1 e "Carimbo NÃO
        gravado"."""
        a = self.make_repo("alfa", GATES_FALHA)
        git(a, "branch", "base")
        self.write(a, "a/x.txt", "dois\n")
        self.commit(a, "muda a")
        self.assert_falhou(self.run_portoes("--desde", "base", cwd=a), a)


class Ajuda(Base):
    def test_help_nao_roda_nem_carimba(self):
        """Uso: `--help` e `-h` imprimem o uso, que cita RAIZ e `--desde`, e saem 0
        sem rodar portão nem gravar carimbo."""
        a = self.make_repo("alfa", GATES_A)
        self.write(a, "a/x.txt", "sujo\n")
        for flag in ("--help", "-h"):
            with self.subTest(flag=flag):
                r = self.run_portoes(flag, cwd=a)
                self.assertEqual(r.returncode, 0, self.show(r))
                self.assertIn("RAIZ", r.stdout)
                self.assertIn("--desde", r.stdout)
                self.assertEqual(os.listdir(self.marca), [], "rodou portão no --help")
                self.assertFalse(os.path.exists(self.stamp(a)), "gravou carimbo no --help")


class Skill(unittest.TestCase):
    def frontmatter_and_body(self):
        text = SKILL.read_text(encoding="utf-8")
        m = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
        self.assertIsNotNone(m, "SKILL.md sem frontmatter")
        return m.group(1), m.group(2)

    def allowed_tools(self, front):
        tools, inside = [], False
        for line in front.split("\n"):
            if re.match(r"allowed-tools\s*:", line):
                inside = True
                continue
            if inside:
                item = re.match(r"\s+-\s+(.*\S)\s*$", line)
                if item:
                    tools.append(item.group(1).strip("'\""))
                elif line.strip() and not line.startswith(" "):
                    break
        return tools

    def test_allowed_tools_libera_portoes_com_argumentos(self):
        """P10: `allowed-tools` tem uma entrada que libera o `portoes` com argumentos
        (termina em `portoes *)` ou `portoes:*)`)."""
        front, _ = self.frontmatter_and_body()
        tools = self.allowed_tools(front)
        self.assertTrue(tools, "allowed-tools vazio ou ilegível")
        self.assertTrue(any(re.search(r"portoes( \*|:\*)\)$", t) for t in tools), tools)

    def test_corpo_cita_desde(self):
        """P10: o corpo do SKILL.md cita `--desde`."""
        _, body = self.frontmatter_and_body()
        self.assertIn("--desde", body)


class TravaDizARaiz(Base):
    def run_trava(self, *args, event=None):
        return subprocess.run([sys.executable, "-I", str(TRAVA), *args],
                              input=json.dumps(event) if event else "", capture_output=True,
                              text=True, env=self.env, check=True).stdout

    def edit(self, root, rel, text):
        path = os.path.join(root, rel)
        self.run_trava("marca", event={"session_id": SESSION, "tool_name": "Write",
                                       "tool_input": {"file_path": path}})
        Path(path).write_text(text)

    def test_motivo_cita_raizes_e_o_argumento(self):
        """P11: o motivo do bloqueio do Stop cita cada raiz pendente e diz que a raiz
        vai como argumento da skill quando não é o cwd da sessão (`/verificar <raiz>`,
        ou "raiz" junto de "argumento")."""
        a = self.make_repo("alfa", GATES_A)
        b = self.make_repo("beta", GATES_B)
        self.edit(a, "a/x.txt", "dois\n")
        self.edit(b, "b/y.txt", "dois\n")
        out = self.run_trava(event={"session_id": SESSION, "cwd": self.fora,
                                    "hook_event_name": "Stop", "stop_hook_active": False})
        self.assertTrue(out.strip(), "o Stop não bloqueou")
        data = json.loads(out)
        self.assertEqual(data.get("decision"), "block")
        reason = data["reason"]
        self.assertIn(a, reason)
        self.assertIn(b, reason)
        cita_comando = ("/verificar <raiz>" in reason
                        or "/verificar %s" % a in reason
                        or "/verificar %s" % b in reason)
        sem_caminhos = reason.replace(a, "").replace(b, "").lower()
        cita_palavras = "raiz" in sem_caminhos and "argumento" in sem_caminhos
        self.assertTrue(cita_comando or cita_palavras, reason)


if __name__ == "__main__":
    unittest.main()
