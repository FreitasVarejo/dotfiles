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

    def roda(self, command, cwd=None):
        cwd = cwd or self.fora
        event = {"cwd": cwd, "tool_input": {"command": command}}
        self.bash("marca", **event)
        subprocess.run(["bash", "-c", command], cwd=cwd, env=self.env, capture_output=True)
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

    def test_o_bash_seguinte_que_mexe_nela_cobra_a_worktree_e_nao_o_repo(self):
        self.roda("git worktree add -q arvores/nova", cwd=self.root)
        self.roda("cd arvores/nova && echo x > novo.txt", cwd=self.root)
        self.assertEqual(self.pendente(), "1\t%s\n" % os.path.join(self.root, "arvores", "nova"))

    def test_o_bash_seguinte_que_nao_nomeia_a_worktree_tambem_cobra_so_ela(self):
        self.roda("git worktree add -q arvores/nova", cwd=self.root)
        self.roda("echo x > arvores/nova/novo.txt", cwd=self.root)
        self.assertEqual(self.pendente(), "1\t%s\n" % os.path.join(self.root, "arvores", "nova"))

    def test_o_bash_seguinte_que_a_deixa_limpa_nao_cobra_ninguem(self):
        self.roda("git worktree add -q arvores/nova", cwd=self.root)
        self.roda("echo x > arvores/nova/novo.txt && rm arvores/nova/novo.txt", cwd=self.root)
        self.assertEqual(self.pendente(), "")

    def test_em_repo_que_nao_optou_nao_abre_lista(self):
        git(self.root, "rm", "-q", "-r", "docs")
        git(self.root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x")
        self.roda("git -C ../repo worktree add -q ../wt && echo x >> ../wt/a.txt")
        self.assertEqual(list(Path(self.env["XDG_RUNTIME_DIR"], "claude-travas").glob("verif-*")), [])


if __name__ == "__main__":
    unittest.main()
