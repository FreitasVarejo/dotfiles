"""O adaptador das travas do Antigravity CLI (agents/agy/travas/adaptador.py), chamado como o hook o chama.

Contra as travas de verdade e contra um `travas.json` falso, numa cópia do pacote. HOME, vault, runtime e PATH
temporários: nada do $HOME real entra."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
PKG = Path(__file__).resolve().parents[1]
ADAPTADOR = PKG / "agy" / "travas" / "adaptador.py"
GIT_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
}


class Ambiente(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="agy-travas-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home = self.tmp / "home"
        self.vault = self.home / "ObsidianVault"
        (self.vault / "projects" / "p" / "tasks").mkdir(parents=True)
        (self.vault / "projects" / "p" / "tasks" / "x.md").write_text("task\n")
        runtime, bin_dir = self.tmp / "rt", self.tmp / "bin"
        runtime.mkdir()
        bin_dir.mkdir()
        (bin_dir / "freitask").write_text("#!/bin/sh\nexit 0\n")
        (bin_dir / "freitask").chmod(0o755)
        self.repo = self.home / "repo"
        self.repo.mkdir()
        self.env = {**os.environ, **GIT_ENV, "HOME": str(self.home), "TRAVAS_VAULT": str(self.vault),
                    "XDG_RUNTIME_DIR": str(runtime), "PATH": str(bin_dir) + os.pathsep + os.environ["PATH"]}

    def evento(self, tool=None, args=None, **campos):
        data = {"conversationId": "conv-1", "cwd": str(self.repo), "workspacePaths": [str(self.repo)],
                "lastUserInput": "faça", "hookEventName": "PreToolUse", **campos}
        if tool:
            data["toolCall"] = {"id": "call-1", "name": tool, "args": args}
        return data

    def roda(self, modo, data, adaptador=ADAPTADOR):
        stdin = data if isinstance(data, str) else json.dumps(data)
        done = subprocess.run([sys.executable, "-I", str(adaptador), modo], input=stdin, capture_output=True,
                              text=True, env=self.env, cwd=str(self.tmp), timeout=90)
        self.assertNotIn('"allow"', done.stdout)
        return done

    def responde(self, modo, data, adaptador=ADAPTADOR):
        done = self.roda(modo, data, adaptador)
        self.assertEqual(done.returncode, 0, done.stderr)
        out = json.loads(done.stdout)
        self.assertLessEqual(set(out), {"decision", "reason"})
        return out

    def comando(self, linha, **args):
        return self.responde("antes", self.evento("run_command", {"CommandLine": linha, **args}))


class Antes(Ambiente):
    def test_mv_numa_task_do_vault_e_negado_pela_trava_de_verdade(self):
        out = self.comando("mv %s/projects/p/tasks/x.md /tmp/x.md" % self.vault)
        self.assertEqual(out["decision"], "deny")
        self.assertIn("freitask", out["reason"])

    def test_o_cwd_da_chamada_vale_sobre_o_da_sessao(self):
        out = self.comando("rm x.md", Cwd=str(self.vault / "projects" / "p" / "tasks"))
        self.assertEqual(out["decision"], "deny")
        self.assertEqual(self.comando("rm x.md"), {})

    def test_a_pergunta_de_uma_trava_vira_force_ask(self):
        out = self.comando("cat ~/.config/claude/x-api-key")
        self.assertEqual(out["decision"], "force_ask")
        self.assertIn("claude", out["reason"])

    def test_sem_nada_a_dizer_segue_o_fluxo_normal(self):
        self.assertEqual(self.comando("ls -la"), {})
        self.assertEqual(self.responde("antes", self.evento("write_file", {"Path": "a.txt", "Content": "x"})), {})

    def test_o_pedido_do_dono_nao_decide_nada(self):
        data = self.evento("run_command", {"CommandLine": "ls"},
                           lastUserInput="rode mv %s/projects/p/tasks/x.md e cat ~/.config/claude/k" % self.vault)
        self.assertEqual(self.responde("antes", data), {})

    def test_escrever_em_sync_conflict_e_negado(self):
        nome = "nota.sync-conflict-20261230-ABC.md"
        os.symlink(self.vault, self.home / "atalho")
        casos = (self.vault / nome, self.vault / "a" / "b" / "c" / nome, self.home / "atalho" / nome,
                 "../ObsidianVault/" + nome, "~/ObsidianVault/" + nome)
        for caminho in casos:
            for tool in ("write_file", "edit_file"):
                with self.subTest(caminho=str(caminho), tool=tool):
                    out = self.responde("antes", self.evento(tool, {"Path": str(caminho), "Content": "x"}))
                    self.assertEqual(out["decision"], "deny")
                    self.assertIn("sync-conflict", out["reason"])
        for caminho in (self.vault / "nota.md", self.repo / nome):
            with self.subTest(caminho=str(caminho)):
                self.assertEqual(self.responde("antes", self.evento("write_file", {"Path": str(caminho)})), {})

    def test_o_destino_do_link_tambem_conta(self):
        alvo = self.vault / "n.sync-conflict-1.md"
        alvo.write_text("x\n")
        os.symlink(alvo, self.repo / "inocente.md")
        out = self.responde("antes", self.evento("edit_file", {"Path": "inocente.md", "Target": "x", "Replacement": "y"}))
        self.assertEqual(out["decision"], "deny")

    def test_ferramenta_sem_trava_passa(self):
        self.assertEqual(self.responde("antes", self.evento("view_file", {"Path": "a"})), {})

    def test_o_que_nao_se_le_sai_sem_stdout_e_com_codigo_de_erro(self):
        sem_conversa = self.evento("run_command", {"CommandLine": "ls"})
        del sem_conversa["conversationId"]
        sem_cwd = self.evento("run_command", {"CommandLine": "ls"}, cwd="", workspacePaths=[])
        casos = ["", "lixo", "[]", "{}", self.evento(), self.evento("run_command", {}),
                 self.evento("run_command", {"CommandLine": 3}), self.evento("run_command", None),
                 self.evento("write_file", {"Content": "x"}), self.evento("edit_file", "x"),
                 self.evento("write_file", {"Path": "a\u0000b"}), sem_conversa, sem_cwd]
        for data in casos:
            with self.subTest(data=data):
                done = self.roda("antes", data)
                self.assertNotEqual(done.returncode, 0)
                self.assertEqual(done.stdout, "")

    def test_modo_desconhecido(self):
        done = self.roda("outro", self.evento())
        self.assertEqual(done.returncode, 2)
        self.assertEqual(done.stdout, "")


class Copia(Ambiente):
    """Uma cópia do adaptador e do miolo, com `travas.json` e `deny.json` do teste."""

    def setUp(self):
        super().setUp()
        self.pkg = self.tmp / "pkg"
        for rel in ("agy/travas/adaptador.py", "comum/travas.py"):
            (self.pkg / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(PKG / rel, self.pkg / rel)
        self.copia = self.pkg / "agy" / "travas" / "adaptador.py"
        (self.pkg / "travas").mkdir()
        (self.pkg / "permissions").mkdir()
        self.log = self.tmp / "visto.jsonl"

    def travas(self, saida="{}"):
        hook = self.tmp / "hook.sh"
        hook.write_text("#!/bin/sh\ncat >> '%s'; echo >> '%s'\necho '%s'\n" % (self.log, self.log, saida))
        hook.chmod(0o755)
        group = [{"hooks": [{"type": "command", "command": "'%s'" % hook, "timeout": 10}]}]
        events = ("PreToolUse", "PostToolUse", "PostToolUseFailure", "Stop")
        (self.pkg / "travas" / "travas.json").write_text(json.dumps({event: group for event in events}))

    def visto(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def test_deny_json_ilegivel_recusa_a_escrita(self):
        self.travas()
        deny = self.pkg / "permissions" / "deny.json"
        for conteudo in (None, "lixo", "[]", '{"edit": "x"}'):
            with self.subTest(conteudo=conteudo):
                if conteudo is not None:
                    deny.write_text(conteudo)
                out = self.responde("antes", self.evento("write_file", {"Path": "a"}), self.copia)
                self.assertEqual(out["decision"], "deny")
                self.assertIn("deny.json", out["reason"])

    def test_depois_escolhe_o_evento_pelo_erro_e_sai_vazio(self):
        self.travas('{"decision":"block","reason":"x"}')
        for erro, evento in (("", "PostToolUse"), ("exit status 1", "PostToolUseFailure")):
            with self.subTest(erro=erro):
                self.log.unlink(missing_ok=True)
                data = self.evento("run_command", {"CommandLine": "ls"}, error=erro, result="saída")
                self.assertEqual(self.responde("depois", data, self.copia), {})
                (visto,) = self.visto()
                self.assertEqual((visto["hook_event_name"], visto["session_id"], visto["tool_name"],
                                  visto["tool_input"], visto["tool_use_id"]),
                                 (evento, "conv-1", "Bash", {"command": "ls"}, "call-1"))

    def test_parar_segura_so_a_parada_normal_e_uma_vez(self):
        self.travas('{"decision":"block","reason":"falta isto"}')
        stop = lambda **c: self.responde("parar", self.evento(**c), self.copia)
        self.assertEqual(stop(terminationReason="NO_TOOL_CALL", continuationActive=False),
                         {"decision": "continue", "reason": "falta isto"})
        self.assertIs(self.visto()[-1]["stop_hook_active"], False)
        self.assertEqual(stop(terminationReason="NO_TOOL_CALL", continuationActive=True), {})
        self.assertIs(self.visto()[-1]["stop_hook_active"], True)
        chamadas = len(self.visto())
        for razao in ("USER_CANCELED", "ERROR", "MAX_INVOCATIONS", None):
            with self.subTest(razao=razao):
                self.assertEqual(stop(terminationReason=razao, continuationActive=False), {})
        self.assertEqual(len(self.visto()), chamadas)

    def test_falha_em_depois_e_parar_vira_objeto_vazio(self):
        self.travas()
        for modo in ("depois", "parar"):
            for data in ("lixo", "[]", self.evento("run_command", {}, terminationReason="NO_TOOL_CALL",
                                                   conversationId="")):
                with self.subTest(modo=modo, data=data):
                    self.assertEqual(self.responde(modo, data, self.copia), {})
        os.remove(self.pkg / "comum" / "travas.py")
        data = self.evento("run_command", {"CommandLine": "ls"}, terminationReason="NO_TOOL_CALL")
        self.assertEqual(self.responde("parar", data, self.copia), {})
        self.assertEqual(self.responde("depois", data, self.copia), {})
        done = self.roda("antes", data, self.copia)
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(done.stdout, "")


class Verificacao(Ambiente):
    def test_o_que_o_agy_escreveu_segura_a_parada_pelas_travas_de_verdade(self):
        subprocess.run(["git", "-C", str(self.repo), "init", "-q"], check=True, env=self.env)
        (self.repo / "docs" / "agents").mkdir(parents=True)
        (self.repo / "docs" / "agents" / "verificacao.md").write_text("```portoes\n*  true\n```\n")
        subprocess.run(["git", "-C", str(self.repo), "add", "-A"], check=True, env=self.env)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "base"], check=True, env=self.env)
        data = self.evento("write_file", {"Path": "novo.txt", "Content": "x"})
        self.assertEqual(self.responde("antes", data), {})
        (self.repo / "novo.txt").write_text("x\n")
        self.assertEqual(self.responde("depois", data), {})
        out = self.responde("parar", self.evento(terminationReason="NO_TOOL_CALL", continuationActive=False))
        self.assertEqual(out["decision"], "continue")
        self.assertIn(str(self.repo), out["reason"])


if __name__ == "__main__":
    unittest.main()
