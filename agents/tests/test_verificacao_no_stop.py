"""Testes da trava `agents/travas/verificacao-no-stop`: o `pendente`, que diz só
lendo o que o Stop cobraria. Roda o script num repo git temporário."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "travas" / "verificacao-no-stop"
SESSION = "sessao-teste"


def git(root, *args):
    subprocess.run(["git", "-C", root, *args], check=True, capture_output=True)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.realpath(os.path.join(self.tmp.name, "repo"))
        self.env = {**os.environ, "XDG_RUNTIME_DIR": os.path.join(self.tmp.name, "run"),
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        adapter = Path(self.root, "docs", "agents", "verificacao.md")
        adapter.parent.mkdir(parents=True)
        adapter.write_text("# Verificação\n")
        Path(self.root, "a.txt").write_text("um\n")
        git(self.root, "init", "-q")
        git(self.root, "-c", "user.name=t", "-c", "user.email=t@t", "add", ".")
        git(self.root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")

    def run_script(self, *args, event=None):
        return subprocess.run([sys.executable, "-I", str(SCRIPT), *args],
                              input=json.dumps(event) if event else "", capture_output=True,
                              text=True, env=self.env, check=True).stdout

    def edit(self, rel, text):
        path = os.path.join(self.root, rel)
        self.run_script("marca", event={"session_id": SESSION, "tool_name": "Write",
                                        "tool_input": {"file_path": path}})
        Path(path).write_text(text)

    def pendente(self):
        return self.run_script("pendente", SESSION)

    def bash(self, *args, **extra):
        return self.run_script(*args, event=dict({"session_id": SESSION, "tool_use_id": "c1", "cwd": self.root,
                                                  "tool_name": "Bash", "tool_input": {"command": "x"}}, **extra))

    def stop(self):
        return self.run_script(event={"session_id": SESSION})


class Pendente(Base):
    def test_sem_toque_nada_pendente(self):
        self.assertEqual(self.pendente(), "")

    def test_arquivo_mudado_sem_carimbo_e_cobrado(self):
        self.edit("a.txt", "dois\n")
        self.edit("b.txt", "novo\n")
        self.assertEqual(self.pendente(), "2\t%s\n" % self.root)

    def test_carimbo_limpa_e_nova_mudanca_volta_a_cobrar(self):
        self.edit("a.txt", "dois\n")
        self.run_script("carimba", self.root)
        self.assertEqual(self.pendente(), "")
        self.edit("a.txt", "três\n")
        self.assertEqual(self.pendente(), "1\t%s\n" % self.root)

    def test_so_le_a_lista(self):
        self.edit("a.txt", "dois\n")
        git(self.root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "x")
        lists = sorted(Path(self.env["XDG_RUNTIME_DIR"], "claude-travas").glob("verif-*"))
        self.assertTrue(lists)
        before = [p.read_text() for p in lists]
        self.assertEqual(self.pendente(), "")
        self.assertEqual([p.read_text() for p in lists], before)

    def test_o_stop_no_meio_do_bash_de_um_subagente_vivo_nao_perde_o_que_ele_suja_depois(self):
        self.bash("marca", agente_pid=os.getpid())
        self.assertEqual(self.stop(), "")
        Path(self.root, "a.txt").write_text("dois\n")
        self.bash("pos-bash")
        self.assertIn('"decision": "block"', self.stop())

    def test_a_foto_de_um_subagente_morto_o_stop_assenta_e_apaga(self):
        proc = subprocess.Popen([sys.executable, "-c", "pass"])
        proc.wait()
        self.bash("marca", agente_pid=proc.pid)
        self.stop()
        self.assertEqual(list(Path(self.env["XDG_RUNTIME_DIR"], "claude-travas").glob("prebash-*")), [])


# Roda o comando num processo que acaba logo: para a trava, a conversa que o chamou morreu.
NUM_PROCESSO_QUE_MORRE = "import subprocess, sys; subprocess.run(sys.argv[1:], check=True)"


class ComOutraConversa(Base):
    """A outra declara `a.txt` durante um Bash desta. O arquivo só fica com ela enquanto ela ainda terá um Stop."""

    OUTRA = "outra-conversa"

    def outra_edita(self, text, rel="a.txt", prefixo=()):
        path = os.path.join(self.root, rel)
        event = {"session_id": self.OUTRA, "tool_name": "Edit", "tool_input": {"file_path": path}}
        subprocess.run([*prefixo, sys.executable, "-I", str(SCRIPT), "marca"], input=json.dumps(event), text=True,
                       env=self.env, check=True, capture_output=True)
        Path(path).write_text(text)

    def outra_para(self, **event):
        return self.run_script(event={"session_id": self.OUTRA, **event})

    def assertCobrada(self):
        self.assertEqual(self.pendente(), "1\t%s\n" % self.root)
        self.assertIn('"decision": "block"', self.stop())

    def assertLivre(self):
        self.assertEqual(self.pendente(), "")
        self.assertEqual(self.stop(), "")


class AOutraAcabou(ComOutraConversa):
    def test_encerrou_sem_verificar_durante_o_bash(self):
        self.bash("marca")
        self.outra_edita("da outra\n")
        self.assertIn('"decision": "block"', self.outra_para())
        self.assertEqual(self.outra_para(stop_hook_active=True), "")
        self.bash("pos-bash")
        self.assertCobrada()

    def test_encerrou_sem_verificar_depois_do_bash(self):
        self.bash("marca")
        self.outra_edita("da outra\n")
        self.bash("pos-bash")
        self.assertLivre()
        self.outra_para()
        self.outra_para(stop_hook_active=True)
        self.assertCobrada()

    def test_morreu_sem_stop(self):
        self.bash("marca")
        self.outra_edita("da outra\n", prefixo=(sys.executable, "-c", NUM_PROCESSO_QUE_MORRE))
        self.bash("pos-bash")
        self.assertCobrada()

    def test_verificou_e_encerrou_e_o_bash_gravou_depois(self):
        self.bash("marca")
        self.outra_edita("da outra\n")
        self.run_script("carimba", self.root)
        self.assertEqual(self.outra_para(), "")
        Path(self.root, "a.txt").write_text("desta, sem verificar\n")
        self.bash("pos-bash")
        self.assertCobrada()

    def test_verificou_e_encerrou_e_o_commit_tirou_o_arquivo_do_carimbo(self):
        self.bash("marca")
        self.outra_edita("da outra\n")
        self.run_script("carimba", self.root)
        self.outra_para()
        git(self.root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "x")
        self.run_script("carimba", self.root)
        Path(self.root, "a.txt").write_text("desta, sem verificar\n")
        self.bash("pos-bash")
        self.assertCobrada()

    def test_verificou_e_encerrou_e_ninguem_mexeu_mais(self):
        self.bash("marca")
        self.outra_edita("da outra\n")
        self.run_script("carimba", self.root)
        self.outra_para()
        self.bash("pos-bash")
        self.assertLivre()
        # Um turno novo dela é dela.
        self.outra_edita("da outra, de novo\n")
        self.assertLivre()

    def test_a_fechar_ve_o_arquivo_como_desta(self):
        self.bash("marca")
        self.outra_edita("da outra\n")
        self.bash("pos-bash")
        ver = ("import importlib.util as u, sys; s = u.spec_from_file_location('t', sys.argv[1]); "
               "t = u.module_from_spec(s); s.loader.exec_module(t); print(sorted(t.touched_files(*sys.argv[2:])))")
        def touched():
            return subprocess.run([sys.executable, "-B", "-c", ver, str(SCRIPT.with_name("toques.py")), SESSION, self.root],
                                  capture_output=True, text=True, env=self.env, check=True).stdout.strip()
        self.assertEqual(touched(), "[]")
        self.outra_para(stop_hook_active=True)
        self.assertEqual(touched(), "['a.txt']")


class AOutraSegueNoTurno(ComOutraConversa):
    def test_bloqueada_e_ainda_verificando(self):
        self.bash("marca")
        self.outra_edita("da outra\n")
        self.assertIn('"decision": "block"', self.outra_para())
        self.bash("pos-bash")
        self.assertLivre()

    def test_adiada_por_um_subagente_vivo(self):
        self.bash("marca")
        self.outra_edita("da outra\n")
        self.outra_para(background_tasks=[{"id": "B", "type": "subagent", "status": "running"}])
        self.bash("pos-bash")
        self.assertLivre()

    def test_verificou_e_reformatou_por_bash(self):
        self.bash("marca")
        self.outra_edita("da outra\n")
        self.run_script("carimba", self.root)
        Path(self.root, "a.txt").write_text("da outra, formatado\n")
        self.bash("pos-bash")
        self.assertLivre()
        self.assertIn('"decision": "block"', self.outra_para())

    def test_carimbo_de_antes_da_declaracao(self):
        self.outra_edita("da outra\n")
        self.run_script("carimba", self.root)
        self.bash("marca")
        self.outra_edita("da outra, de novo\n")
        self.bash("pos-bash")
        self.assertLivre()
        self.assertEqual(self.run_script("pendente", self.OUTRA), "1\t%s\n" % self.root)

    def test_hook_chamado_por_um_shell(self):
        self.bash("marca")
        self.outra_edita("da outra\n", prefixo=("sh", "-c", '"$@"; true', "sh"))
        self.bash("pos-bash")
        self.assertLivre()


class SubagenteVivo(Base):
    def test_o_stop_adiado_nao_apara_a_lista(self):
        self.edit("a.txt", "dois\n")
        lista = next(Path(self.env["XDG_RUNTIME_DIR"], "claude-travas").glob("verif-*"))
        antes = lista.read_text()
        Path(self.root, "a.txt").write_text("um\n")
        self.run_script(event={"session_id": SESSION,
                               "background_tasks": [{"id": "B", "type": "subagent", "status": "running"}]})
        self.assertEqual(lista.read_text(), antes)
        self.stop()
        self.assertNotEqual(lista.read_text(), antes)


class WorktreeQueOBashCria(Base):
    def setUp(self):
        super().setUp()
        self.fora = os.path.join(os.path.realpath(self.tmp.name), "fora")
        os.mkdir(self.fora)

    def roda(self, command):
        event = {"cwd": self.fora, "tool_input": {"command": command}}
        self.bash("marca", **event)
        subprocess.run(["bash", "-c", command], cwd=self.fora, env=self.env, capture_output=True)
        self.bash("pos-bash", **event)

    def test_na_pasta_que_ja_e_worktree(self):
        git(self.root, "worktree", "add", "-q", "../wt")
        wt = os.path.join(os.path.dirname(self.root), "wt")
        self.roda("git -C ../repo worktree add ../wt; echo x >> ../wt/a.txt")
        self.assertEqual(self.pendente(), "1\t%s\n" % wt)

    def test_limpa_dentro_do_repo_nao_cobra_o_repo(self):
        self.roda("cd ../repo && git worktree add -q arvores/nova")
        self.assertTrue(Path(self.root, "arvores", "nova", "a.txt").exists())
        self.assertEqual(self.pendente(), "")

    def test_em_repo_que_nao_optou_nao_abre_lista(self):
        git(self.root, "rm", "-q", "-r", "docs")
        git(self.root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x")
        self.roda("git -C ../repo worktree add -q ../wt && echo x >> ../wt/a.txt")
        self.assertEqual(list(Path(self.env["XDG_RUNTIME_DIR"], "claude-travas").glob("verif-*")), [])


if __name__ == "__main__":
    unittest.main()
