"""O adaptador das travas do Antigravity CLI (agents/agy/travas/adaptador.py), chamado como o hook o chama.

Contra as travas e as regras do pi de verdade, e contra um `travas.json` falso, numa cópia do pacote. HOME, vault,
runtime e PATH temporários: nada do $HOME real entra, e nenhum comando é executado."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
PKG = Path(__file__).resolve().parents[1]
ADAPTADOR = PKG / "agy" / "travas" / "adaptador.py"
NODE = shutil.which("node")
ESCRITA = ("write_file", "edit_file", "write_to_file", "replace_file_content", "multi_replace_file_content",
           "notebook_edit")
CAMINHOS = ("Path", "TargetFile", "AbsolutePath")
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
        self.env = {**{k: v for k, v in os.environ.items() if k not in ("GH_REPO", "PI_CODING_AGENT_DIR")}, **GIT_ENV, "HOME": str(self.home), "TRAVAS_VAULT": str(self.vault),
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

    def confere(self, esperado, *linhas, **args):
        """Cada linha sai com esta decisão: "deny", "force_ask" ou None (passa)."""
        for linha in linhas:
            with self.subTest(linha=linha, **args):
                self.assertEqual(self.comando(linha, **args).get("decision"), esperado)


@unittest.skipUnless(NODE, "node não encontrado: as regras do pi só rodam nele")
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
        out = self.comando("chaves listar")
        self.assertEqual(out["decision"], "force_ask")
        self.assertIn("chaves", out["reason"])

    def test_a_barra_ganha_da_pergunta(self):
        for linha in ("git push && env", "chaves listar; cat ~/.config/claude/x-api-key"):
            with self.subTest(linha=linha):
                self.assertEqual(self.comando(linha)["decision"], "deny")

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
                 self.evento("write_file", {"Path": "a\u0000b"}), self.evento("write_to_file", {"TargetFile": ""}),
                 self.evento("notebook_edit", {"NotebookPath": "a.ipynb"}), self.evento("read_file", {}),
                 self.evento("write_file", {"Path": "a", "TargetFile": 3}),
                 self.evento("invoke_subagent", {"Prompt": "x"}), sem_conversa, sem_cwd]
        for data in casos:
            with self.subTest(data=data):
                done = self.roda("antes", data)
                self.assertNotEqual(done.returncode, 0)
                self.assertEqual(done.stdout, "")

    def test_modo_desconhecido(self):
        done = self.roda("outro", self.evento())
        self.assertEqual(done.returncode, 2)
        self.assertEqual(done.stdout, "")


@unittest.skipUnless(NODE, "node não encontrado: as regras do pi só rodam nele")
class Permissoes(Ambiente):
    """O `deny.json` e o `permissions.ask` do pacote, dentro do comando de shell e nas ferramentas do agy."""

    def setUp(self):
        super().setUp()
        self.daily = self.vault / "daily"
        self.daily.mkdir()
        (self.daily / "d.md").write_text("dia\n")
        (self.home / ".bashrc.local").write_text("segredo de mentira\n")

    def ferramenta(self, nome, **args):
        return self.responde("antes", self.evento(nome, args))

    def test_o_comando_que_escreve_no_que_o_edit_nega_e_barrado(self):
        self.confere("deny", "sed -i s/a/b/ ~/ObsidianVault/daily/d.md", "sed --in-place s/a/b/ %s/d.md" % self.daily,
                     "perl -pi -e s/a/b/ $HOME/ObsidianVault/daily/d.md", "cp x ~/ObsidianVault/daily/",
                     "cp x ~/ObsidianVault/daily", "mv x ~/ObsidianVault/daily/n.md",
                     "dd if=x of=~/ObsidianVault/daily/n.md", "cp --target-directory=~/ObsidianVault/daily x",
                     "sort --output=%s/d.md -i x; tee %s/n.md" % (self.daily, self.daily),
                     "echo x >> ~/ObsidianVault/daily/d.md", "bash -c 'rm ~/ObsidianVault/daily/d.md'")
        self.confere("deny", "sed -i s/a/b/ d.md", "rm *.md", Cwd=str(self.daily))

    def test_o_comando_que_le_o_que_o_read_nega_e_barrado(self):
        self.confere("deny", "cat ~/.bashrc.local", "bash -c 'cat ~/.bashrc.local'", "grep x $HOME/.bashrc.local",
                     "wc -l < ~/.bashrc.local", "grep --file=%s/.bashrc.local y" % self.home,
                     "echo \"$(cat ~/.bashrc.local)\"", "gh auth token", "printenv HOME", "env | sort")
        self.confere("deny", "cat .bashrc.local", Cwd=str(self.home))
        self.confere("deny", "cat ../.bashrc.local")
        self.confere(None, "cat .bashrc.local")

    def test_o_cwd_vale_para_o_curinga_na_pasta_das_tasks(self):
        self.confere("deny", "rm *.md", Cwd=str(self.vault / "projects" / "p" / "tasks"))

    def test_o_ask_do_repo_pergunta_tambem_no_comando_composto(self):
        self.confere("force_ask", "git push", "cd . && git push", "git -C /tmp push origin main",
                     "bash -lc 'git push'", "gh pr create --title x", "cf-write dns list")
        self.assertIn("settings/claude.json", self.comando("git push")["reason"])

    def test_o_que_nao_e_negado_passa(self):
        self.confere(None, "cat ~/ObsidianVault/daily/d.md", "git status", "ls -la", "# só um comentário",
                     "cp ~/ObsidianVault/daily/d.md /tmp/d.md")

    def test_a_trava_do_merge_roda_pelo_travas_json(self):
        self.confere(None, "gh pr merge 1 -R FreitasVarejo/freitask.nvim --merge")
        self.confere("deny", "gh pr merge 1 -R alheio/repo --merge", "gh pr merge 1 --merge",
                     "gh pr merge 1 -R FreitasVarejo/freitask.nvim --admin")
        self.assertIn("lista", self.comando("gh pr merge 1 -R alheio/repo --merge")["reason"])

    def test_o_comando_que_nao_se_le_e_barrado(self):
        for linha in ("echo 'aberta", 'echo "aberta', "echo $(ls"):
            with self.subTest(linha=linha):
                out = self.comando(linha)
                self.assertEqual(out["decision"], "deny")
                self.assertIn("não se lê", out["reason"])

    def test_read_file_segue_o_read_do_deny(self):
        for caminho in (str(self.home / ".config" / "claude" / "x"), "~/.bashrc.local", "../.bashrc.local",
                        "file://%s/.bashrc.local" % self.home):
            with self.subTest(caminho=caminho):
                self.assertEqual(self.ferramenta("read_file", Path=caminho)["decision"], "deny")
        self.assertEqual(self.ferramenta("read_file", Path=str(self.daily / "d.md")), {})

    def test_toda_ferramenta_de_escrita_segue_o_edit_e_o_read_em_cada_chave_de_caminho(self):
        for nome in ESCRITA:
            for chave in CAMINHOS:
                with self.subTest(nome=nome, chave=chave):
                    for negado in (self.daily / "n.md", self.home / ".bashrc.local"):
                        self.assertEqual(self.ferramenta(nome, **{chave: str(negado)})["decision"], "deny", negado)
                    self.assertEqual(self.ferramenta(nome, **{chave: "a.txt"}), {})

    def test_com_duas_chaves_de_caminho_as_duas_se_conferem(self):
        for args in ({"Path": "a", "TargetFile": str(self.daily / "n.md")},
                     {"Path": str(self.daily / "n.md"), "AbsolutePath": "a"}):
            with self.subTest(args=args):
                self.assertEqual(self.ferramenta("write_to_file", **args)["decision"], "deny")

    def test_o_subagente_do_deny_e_barrado(self):
        for nome in ("general-purpose", "claude"):
            out = self.ferramenta("invoke_subagent", TypeName=nome, Prompt="x")
            self.assertEqual(out["decision"], "deny", nome)
            self.assertIn("deny.json", out["reason"])
        self.assertEqual(self.ferramenta("invoke_subagent", TypeName="auditor", Prompt="x"), {})

    def test_sem_o_node_que_responda_nada_passa(self):
        falso = self.tmp / "falso"
        falso.mkdir()
        casos = (("ausente", None), ("cai", "exit 7"), ("lixo", "echo lixo"), ("sem ask", "echo '{}'"))
        self.env["PATH"] = str(falso)
        for nome, corpo in casos:
            with self.subTest(nome):
                if corpo:
                    (falso / "node").write_text("#!/bin/sh\n%s\n" % corpo)
                    (falso / "node").chmod(0o755)
                out = self.comando("ls")
                self.assertEqual(out["decision"], "deny")
                self.assertIn("deny.json", out["reason"])


@unittest.skipUnless(NODE, "node não encontrado: as regras do pi só rodam nele")
class Copia(Ambiente):
    """Uma cópia do adaptador, do miolo e das regras, com `travas.json` e `deny.json` do teste."""

    def setUp(self):
        super().setUp()
        self.pkg = self.tmp / "pkg"
        for rel in ("agy/travas/adaptador.py", "agy/travas/permissoes.ts", "agy/hooks.json", "comum/travas.py",
                    "comum/caminhos.ts", "comum/contexto.ts", "pi/confianca.ts", "pi/extensions/travas/adaptador.py",
                    "pi/extensions/travas/regras.ts", "travas/comando.py", "settings/claude.json",
                    "permissions/deny.json"):
            (self.pkg / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(PKG / rel, self.pkg / rel)
        self.copia = self.pkg / "agy" / "travas" / "adaptador.py"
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

    def test_deny_json_ilegivel_recusa_tudo_o_que_se_confere(self):
        self.travas()
        deny = self.pkg / "permissions" / "deny.json"
        chamadas = (("write_file", {"Path": "a"}), ("read_file", {"Path": "a"}), ("run_command", {"CommandLine": "ls"}),
                    ("invoke_subagent", {"TypeName": "auditor"}))
        for conteudo in (None, "lixo", "[]", '{"edit": "x"}', "{}"):
            deny.unlink(missing_ok=True)
            if conteudo is not None:
                deny.write_text(conteudo)
            for tool, args in chamadas:
                with self.subTest(conteudo=conteudo, tool=tool):
                    out = self.responde("antes", self.evento(tool, args), self.copia)
                    self.assertEqual(out["decision"], "deny")
                    self.assertIn("deny.json", out["reason"])
        self.assertEqual(self.visto(), [])

    def registrado(self, segundos=None):
        """O comando de `antes` do hooks.json, na cópia, rodado como o agy o roda; `segundos` encurta o `timeout`."""
        command = json.loads((self.pkg / "agy" / "hooks.json").read_text())["dotfiles-travas"]["PreToolUse"][0]
        command = command["hooks"][0]["command"].replace("${AGY_DIR}", str(self.pkg / "agy"))
        if segundos:
            command = re.sub(r"^timeout -k 5 \d+ ", "timeout -k 5 %d " % segundos, command)
        done = subprocess.run(command, shell=True, input=json.dumps(self.evento("run_command", {"CommandLine": "ls"})),
                              capture_output=True, text=True, env=self.env, timeout=90)
        return json.loads(done.stdout)

    def test_o_comando_registrado_responde_deny_quando_o_adaptador_quebra_ou_trava(self):
        self.travas()
        self.assertEqual(self.registrado(), {})
        self.copia.write_text("raise RuntimeError('x')\n")
        self.assertEqual(self.registrado()["decision"], "deny")
        self.copia.write_text("import time\ntime.sleep(30)\n")
        self.assertEqual(self.registrado(segundos=1)["decision"], "deny")

    def test_o_node_que_nao_responde_a_tempo_recusa(self):
        self.travas()
        self.copia.write_text(self.copia.read_text().replace("NODE_TIMEOUT = 15", "NODE_TIMEOUT = 1"))
        falso = self.tmp / "falso"
        falso.mkdir()
        (falso / "node").write_text("#!/bin/sh\nexec /bin/sleep 30\n")
        (falso / "node").chmod(0o755)
        self.env["PATH"] = str(falso)
        out = self.responde("antes", self.evento("run_command", {"CommandLine": "ls"}), self.copia)
        self.assertEqual(out["decision"], "deny")
        self.assertIn("TimeoutExpired", out["reason"])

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


class Tempo(unittest.TestCase):
    def test_o_pior_caso_cabe_no_timeout_e_o_timeout_no_do_hook(self):
        """Estourado o `timeout` do hook, o agy deixa a ferramenta passar: quem tem de vencer antes é o nosso."""
        hook = json.loads((PKG / "agy" / "hooks.json").read_text())["dotfiles-travas"]["PreToolUse"][0]["hooks"][0]
        kill, limit = map(int, re.match(r"timeout -k (\d+) (\d+) ", hook["command"]).groups())
        groups = json.loads((PKG / "travas" / "travas.json").read_text())["PreToolUse"]
        travas = sum(h["timeout"] for g in groups for h in g["hooks"])
        node = int(re.search(r"^NODE_TIMEOUT = (\d+)$", ADAPTADOR.read_text(), re.M).group(1))
        self.assertLess(node + travas, limit)
        self.assertLess(limit + kill, hook["timeout"])


@unittest.skipUnless(NODE, "node não encontrado: as regras do pi só rodam nele")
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
