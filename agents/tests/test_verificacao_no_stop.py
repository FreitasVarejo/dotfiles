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


class OutraConversaVerificouEEncerrou(Base):
    """A outra declara o arquivo durante o Bash desta, verifica e encerra: não terá outro Stop."""

    OUTRA = "outra-conversa"

    def outra_edita(self, text):
        path = os.path.join(self.root, "a.txt")
        self.run_script("marca", event={"session_id": self.OUTRA, "tool_name": "Edit",
                                        "tool_input": {"file_path": path}})
        Path(path).write_text(text)

    def test_o_que_o_bash_grava_depois_do_carimbo_e_cobrado_de_quem_o_rodou(self):
        self.bash("marca")
        self.outra_edita("da outra\n")
        self.run_script("carimba", self.root)
        self.assertEqual(self.run_script(event={"session_id": self.OUTRA}), "")
        Path(self.root, "a.txt").write_text("desta, sem verificar\n")
        self.bash("pos-bash")
        self.assertEqual(self.pendente(), "1\t%s\n" % self.root)
        self.assertIn('"decision": "block"', self.stop())

    def test_carimbo_de_antes_da_declaracao_nao_traz_o_arquivo_de_volta(self):
        self.outra_edita("da outra\n")
        self.run_script("carimba", self.root)
        self.bash("marca")
        self.outra_edita("da outra, de novo\n")
        self.bash("pos-bash")
        self.assertEqual(self.pendente(), "")
        self.assertEqual(self.run_script("pendente", self.OUTRA), "1\t%s\n" % self.root)


if __name__ == "__main__":
    unittest.main()
