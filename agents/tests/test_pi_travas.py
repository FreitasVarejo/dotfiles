"""A extensão `travas` do pi (agents/pi/extensions/travas/): as travas, o deny.json e o que pergunta.

O `adaptador.py` roda contra as travas de verdade, com HOME, vault e runtime temporários. Os ganchos (`index.ts`)
rodam no `pi` de verdade contra o provedor falso de `pi_falso.py`: o que se confere é o que a ferramenta fez e o
que o modelo leu."""

import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
from pi_falso import PiFalso, textos

PKG = Path(__file__).resolve().parents[1]
EXTENSAO = PKG / "pi" / "extensions" / "travas"
FABLE = json.dumps({"model": "claude-fable-5-2"})


def carrega_adaptador():
    loader = importlib.machinery.SourceFileLoader("adaptador_pi", str(EXTENSAO / "adaptador.py"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("adaptador_pi", loader))
    loader.exec_module(module)
    return module


adaptador = carrega_adaptador()


def git(cwd, *args):
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "init.defaultBranch=main", *args],
                   cwd=str(cwd), env=env, check=True, capture_output=True)


def repo_verificado(path):
    """Um repo que optou pela trava da verificação."""
    (path / "docs" / "agents").mkdir(parents=True, exist_ok=True)
    (path / "docs" / "agents" / "verificacao.md").write_text("```portoes\n*  true\n```\n")
    shutil.rmtree(path / ".git", ignore_errors=True)
    git(path, "init", "-q")
    git(path, "add", "-A")
    git(path, "commit", "-qm", "base")


class Adaptador(unittest.TestCase):
    """O pedido da extensão → as travas de verdade."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pi-adaptador-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home, self.vault, self.work = self.tmp / "home", self.tmp / "home" / "ObsidianVault", self.tmp / "work"
        (self.vault / "projects" / "p" / "tasks").mkdir(parents=True)
        self.work.mkdir(parents=True)
        (self.home / ".claude").mkdir()
        self.env = dict(os.environ, HOME=str(self.home), TRAVAS_VAULT=str(self.vault),
                        XDG_RUNTIME_DIR=str(self.tmp / "run"),
                        CLAUDE_SETTINGS=str(self.home / ".claude" / "settings.json"))

    def pede(self, **pedido):
        pedido.setdefault("sessao", "s")
        pedido.setdefault("cwd", str(self.work))
        done = subprocess.run([sys.executable, "-I", str(EXTENSAO / "adaptador.py")], input=json.dumps(pedido),
                              capture_output=True, text=True, env=self.env, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def bash(self, command, **extra):
        return self.pede(evento="antes", ferramenta="bash", entrada={"command": command}, **extra)

    def test_a_trava_que_nega_barra_e_a_que_pede_aprovacao_pergunta(self):
        task = "%s/projects/p/tasks/t.md" % self.vault
        self.assertIn("freitask", self.bash("cd /tmp && rm %s" % task)["barra"])
        self.assertIn("chave de API", self.bash("cat ~/.config/claude/x-api-key")["pergunta"])
        self.assertEqual(self.bash("ls"), {})

    def test_edit_e_write_vao_com_o_caminho_absoluto_como_o_pi_o_abre(self):
        self.assertEqual(
            adaptador.claude_calls({"ferramenta": "write", "cwd": "/w", "entrada": {"path": "a/b", "content": "x"}}),
            [("Write", {"file_path": "/w/a/b", "content": "x"}, "/w")])
        edit = {"ferramenta": "edit", "cwd": "/w",
                "entrada": {"path": "file:///tmp/a%20b", "edits": [{"oldText": "a", "newText": "b"}]}}
        self.assertEqual(adaptador.claude_calls(edit),
                         [("Edit", {"file_path": "/tmp/a b", "old_string": "a", "new_string": "b"}, "/w")])
        with mock.patch.dict(os.environ, HOME="/h"):
            self.assertEqual(adaptador.claude_calls({"ferramenta": "read", "cwd": "/w", "entrada": {"path": "~/x"}}),
                             [("Read", {"file_path": "/h/x"}, "/w")])
        for torto in ({}, {"ferramenta": "edit", "entrada": {}}, {"ferramenta": "bash", "entrada": "ls"}):
            self.assertEqual(adaptador.claude_calls(torto), [])

    def test_o_stop_cobra_o_que_a_sessao_escreveu_e_nao_cobra_a_segunda_passada(self):
        (self.work / "a.sh").write_text("echo a\n")
        repo_verificado(self.work)
        pedido = {"ferramenta": "write", "entrada": {"path": "a.sh", "content": "echo b\n"}, "chamada": "c"}
        self.assertEqual(self.pede(evento="antes", **pedido), {})
        (self.work / "a.sh").write_text("echo b\n")
        self.assertEqual(self.pede(evento="depois", erro=False, **pedido), {})
        self.assertIn("/verificar", self.pede(evento="parar")["bloqueia"])
        self.assertEqual(self.pede(evento="parar", parada_ativa=True), {})

    def test_o_prompt_roda_a_padrao_sem_fable_e_o_aviso_vem_para_o_dono(self):
        settings = self.home / ".claude" / "settings.json"
        settings.write_text(FABLE)
        answer = self.pede(evento="prompt", prompt="oi")
        self.assertIn("Fable", answer["aviso"])
        self.assertNotIn("fable", json.loads(settings.read_text())["model"])
        self.assertEqual(self.pede(evento="prompt", prompt="oi"), {})

    def test_pedido_torto_responde_vazio(self):
        for stdin in ("", "lixo", "[]", json.dumps({"evento": "antes"}), json.dumps({"evento": "outro", "sessao": "s"})):
            done = subprocess.run([sys.executable, "-I", str(EXTENSAO / "adaptador.py")], input=stdin,
                                  capture_output=True, text=True, env=self.env, timeout=60)
            self.assertEqual((done.returncode, json.loads(done.stdout)), (0, {}), stdin)


class ComPi(PiFalso):
    """O `pi` real com as extensões `contexto` e `travas`, como o setup liga."""

    extensoes = ("contexto", "travas")

    def setUp(self):
        super().setUp()
        self.env["XDG_RUNTIME_DIR"] = str(self.tmp / "run")

    def chamada(self, *calls):
        """Um `pi -p` em que o modelo falso pede as `calls`, uma por turno; devolve o que ele leu de cada uma."""
        self.provedor.respostas = list(calls)
        self.pi("-p", "--no-session", "faça")
        return [self.resultado(n + 1) for n in range(len(calls))]

    def resultado(self, pedido):
        """O texto do último resultado de ferramenta no `pedido` ao modelo."""
        mensagens = [m for m in self.provedor.pedidos[pedido]["messages"] if m["role"] == "tool"]
        return textos(mensagens[-1:], "tool")


class TravasNoPi(ComPi):
    def test_a_trava_recusa_e_o_modelo_le_o_motivo(self):
        task = self.grava("ObsidianVault/projects/p/tasks/t.md", "x\n")
        (lido,) = self.chamada(("bash", {"command": "rm %s" % task}))
        self.assertIn("freitask", lido)
        self.assertTrue(task.exists())

    def test_o_stop_pede_um_turno_a_mais_uma_vez_so(self):
        self.grava("proj/a.sh", "echo a\n")
        repo_verificado(self.proj)
        self.provedor.respostas = [("write", {"path": "a.sh", "content": "echo b\n"}), "pronto", "de novo"]
        self.pi("-p", "--no-session", "mude")
        self.assertEqual(len(self.provedor.pedidos), 3)
        ultimo = textos(self.provedor.pedidos[2]["messages"], "user")
        self.assertEqual(ultimo.count("Uma trava do workflow impediu o fim do turno"), 1)
        self.assertIn("/verificar", ultimo)

    def test_sem_nada_pendente_o_stop_nao_pede_turno(self):
        self.pi("-p", "--no-session", "oi")
        self.assertEqual(len(self.provedor.pedidos), 1)

    def test_cada_prompt_roda_a_padrao_sem_fable(self):
        settings = self.grava(".claude/settings.json", FABLE)
        self.pi("-p", "--no-session", "oi")
        self.assertNotIn("fable", json.loads(settings.read_text())["model"])


if __name__ == "__main__":
    unittest.main()
