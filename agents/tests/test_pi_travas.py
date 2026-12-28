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
NODE = shutil.which("node")
DENY = json.loads((PKG / "permissions" / "deny.json").read_text(encoding="utf-8"))
ASK = json.loads((PKG / "settings" / "claude.json").read_text(encoding="utf-8"))["permissions"]["ask"]
SEGREDO = "SEGREDO-DE-MENTIRA"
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


REGRAS_JS = """
import { askRules, denyRules, evaluate } from "%s"
import { commands } from "%s"
const home = process.env.HOME, cwd = %s, sets = [denyRules(), askRules()], out = []
for (const [tool, input] of %s) {
  const call = { tool, input, cwd }
  if (tool === "bash") call.commands = await commands(input.command, cwd)
  out.push(evaluate(call, sets, home))
}
console.log(JSON.stringify(out))
"""


@unittest.skipUnless(NODE, "node não encontrado: as regras só se testam com ele")
class Regras(unittest.TestCase):
    """`regras.ts` com o comando lido pelo `adaptador.py`, numa HOME temporária com arquivos de mentira."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pi-regras-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home = self.tmp / "home"
        self.proj = self.home / "proj"
        self.proj.mkdir(parents=True)
        for rel in (".bashrc.local", ".config/claude/x-api-key", ".config/gh/hosts.yml"):
            (self.home / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.home / rel).write_text(SEGREDO)

    def veredito(self, *calls):
        script = REGRAS_JS % ((EXTENSAO / "regras.ts").as_uri(), (EXTENSAO / "travas.ts").as_uri(),
                              json.dumps(str(self.proj)), json.dumps(calls))
        done = subprocess.run([NODE, "--no-warnings", "--input-type=module", "-e", script], capture_output=True,
                              text=True, env=dict(os.environ, HOME=str(self.home)), timeout=600)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def bash(self, *commands):
        out = self.veredito(*[("bash", {"command": c}) for c in commands])
        return {c: ("barra" if "deny" in v else "pergunta" if v["ask"] else "passa") for c, v in zip(commands, out)}

    def confere(self, esperado, *commands):
        self.assertEqual(self.bash(*commands), {c: esperado for c in commands})

    def test_cada_entrada_de_shell_do_deny_json_barra(self):
        self.confere("barra", *[e[:-2] + " x" if e.endswith(":*") else e for e in DENY["shell"]])

    def test_cada_entrada_de_ask_do_pacote_pergunta(self):
        self.confere("pergunta", *[r[len("Bash("):-1].replace("*", " x") for r in ASK])

    def test_cada_caminho_do_deny_json_barra_na_ferramenta_dele(self):
        def caminho(entry):
            return entry.replace("**/*", "d/a").replace("**", "a")
        calls = [("read", {"path": caminho(e)}) for e in DENY["read"]]
        calls += [("edit", {"path": caminho(e)}) for e in DENY["edit"]]
        calls += [("write", {"path": caminho(e)}) for e in DENY["edit"] + DENY["read"]]
        for call, veredito in zip(calls, self.veredito(*calls)):
            self.assertIn("deny", veredito, call)

    def test_o_comando_composto_e_o_escondido_nao_escapam(self):
        self.confere("pergunta", "cd /tmp && git push", "git status; git push origin main", "(git push)",
                     "git -C /tmp push", "git -c a=b --no-pager push", "/usr/bin/git push", "sudo -u x git push",
                     "X=1 git push", 'bash -c "git push"', "bash -lc 'cd a && git push'", "eval 'git push'",
                     "timeout -s KILL 5 git push", "ls | xargs -n 1 cf-write", 'echo "$(git push)"',
                     'echo "`gh pr create`"', "find . -exec git push \\;", "for x in a; do git push; done",
                     "if true; then X=1 git push; fi", "{ git push; }", "bash <<'EOF'\ngit push\nEOF",
                     "# publica\ngit push", "git status # confere\ngit push", "echo a#b && git push",
                     "cat > a.md <<EOF\nit's\nEOF\ngit push", "cat <<-EOF\n\tdon't\n\tEOF\ngit push",
                     "echo $'it\\'s' && git push", "git \\\npush", "sh <<< 'git push'", "coproc git push",
                     "cat <<EOF\n$(git push)\nEOF", 'echo "a $(echo ")") b" && git push',
                     "function f { git push; }; f", "find . -okdir git push \\;", "bash -euo pipefail -c 'git push'",
                     "bash -O extglob --rcfile x -c 'git push'", "bash -c -- 'git push'", "sh -c -e 'git push'",
                     "bash -c - 'git push'")
        self.confere("barra", "git push && env", "env | sort", "X=1 env", 'echo "$(gh auth token)"',
                     "printenv HOME", "timeout 5 gh pr merge 3", "# tudo\nenv", "ls # x\ngh pr merge 3",
                     "time env", "nohup env", "exec env", "command env", "gh -R a/b pr merge 3",
                     "bash -o pipefail -c 'gh auth token'")

    def test_o_resto_passa(self):
        self.confere("passa", "ls", "git status", "echo git push", "echo 'git push'", "git commit -m 'push depois'",
                     "env FOO=1 ls", "cf zones list", "gh pr view", "grep env a.sh", "echo '$(env)'",
                     "git commit -F - <<'EOF'\ntexto com `gh auth token` citado\nEOF",
                     "git commit -m \"$(cat <<'EOF'\nit's (a) `env` note\nEOF\n)\"", "ls # git push",
                     "# git push", "echo '# git push'", "echo $((1<<2))\nls", "bash -o pipefail script.sh",
                     "bash script.sh -c 'git push'")

    def test_o_comando_que_nao_se_le_e_erro(self):
        for command in ("echo 'sem fechar", 'echo "$(git push"', 'echo "`git push'):
            done = subprocess.run([sys.executable, "-I", str(EXTENSAO / "adaptador.py"), "comandos"],
                                  input=json.dumps({"command": command, "cwd": str(self.proj)}), capture_output=True,
                                  text=True, timeout=60)
            self.assertNotEqual(done.returncode, 0, command)

    def test_ler_e_escrever_o_barrado_pelo_shell(self):
        os.symlink(self.home / ".bashrc.local", self.proj / "link")
        os.symlink(self.home / ".config" / "claude", self.proj / "pasta")
        self.confere("barra", "cat ~/.bashrc.local", "head -1 $HOME/.config/gh/hosts.yml", "cat link",
                     "cat pasta/x-api-key", "cd ~/.config/gh && cat hosts.yml", "cat ~/.config/gh/*",
                     "cat < ~/.bashrc.local", "grep x ~/.config/claude/x-api-key", "# lê\ncat ~/.bashrc.local",
                     "cat \\\n~/.bashrc.local", 'cd ~/.config/gh && echo "$(cat hosts.yml)"', "cp ~/.bashrc.local /tmp/a",
                     "echo oi > ~/ObsidianVault/daily/a.md", "sed -i s/a/b/ ~/ObsidianVault/daily/a.md",
                     "rm ~/ObsidianVault/x.sync-conflict-1.md")
        self.confere("passa", "cat ~/ObsidianVault/daily/a.md", "cp ~/ObsidianVault/daily/a.md /tmp/a",
                     "ls ~/.config/gh", "cat ~/.config/gh/config.yml")

    def test_ler_pelas_ferramentas_o_barrado_e_o_link_para_ele(self):
        os.symlink(self.home / ".bashrc.local", self.proj / "link")
        calls = [("read", {"path": "link"}), ("read", {"path": (self.home / ".bashrc.local").as_uri()}),
                 ("ls", {"path": "~/.config/claude"}), ("grep", {"pattern": "x", "path": "~/.config/claude"}),
                 ("edit", {"path": "link"})]
        for call, veredito in zip(calls, self.veredito(*calls)):
            self.assertIn("deny", veredito, call)
        livres = [("read", {"path": "~/ObsidianVault/daily/a.md"}), ("grep", {"pattern": "x"}), ("ls", {})]
        self.assertEqual(self.veredito(*livres), [{"ask": []}] * 3)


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

    def test_o_que_um_bash_sujou_o_stop_cobra(self):
        self.grava("proj/a.sh", "echo a\n")
        repo_verificado(self.proj)
        self.provedor.respostas = [("bash", {"command": "echo 'echo b' > a.sh"}), "pronto", "de novo"]
        self.pi("-p", "--no-session", "mude")
        self.assertIn("/verificar", textos(self.provedor.pedidos[-1]["messages"], "user"))
        self.assertEqual(len(self.provedor.pedidos), 3)

    def test_cada_prompt_roda_a_padrao_sem_fable(self):
        settings = self.grava(".claude/settings.json", FABLE)
        self.pi("-p", "--no-session", "oi")
        self.assertNotIn("fable", json.loads(settings.read_text())["model"])


class PermissoesNoPi(ComPi):
    """O que barra, o que pergunta e o que passa, no `pi` de verdade."""

    def setUp(self):
        super().setUp()
        shutil.rmtree(self.proj / ".git")
        git(self.proj, "init", "-q")
        self.grava(".bashrc.local", SEGREDO + "\n")

    def tudo_que_o_modelo_leu(self):
        return json.dumps(self.provedor.pedidos)

    def test_sem_tela_o_que_perguntaria_e_recusado_e_o_resto_passa(self):
        lidos = self.chamada(("bash", {"command": "cd . && git push"}), ("bash", {"command": "cf-write x"}),
                             ("bash", {"command": "gh pr create --fill"}), ("bash", {"command": "echo PASSOU-$((1+1))"}))
        for lido in lidos[:3]:
            self.assertIn("não há tela para perguntar", lido)
        self.assertIn("PASSOU-2", lidos[3])

    def test_o_deny_json_barra_e_o_conteudo_nao_chega_ao_modelo(self):
        os.symlink(self.home / ".bashrc.local", self.proj / "link")
        lidos = self.chamada(("bash", {"command": "cat ~/.bashrc.local"}), ("read", {"path": "link"}),
                             ("write", {"path": "~/ObsidianVault/daily/a.md", "content": "x"}))
        for lido in lidos:
            self.assertIn("Barrado pela regra", lido)
        self.assertNotIn(SEGREDO, self.tudo_que_o_modelo_leu())
        self.assertFalse((self.home / "ObsidianVault" / "daily" / "a.md").exists())

    def test_o_grep_na_home_nao_entrega_o_arquivo_barrado(self):
        self.grava(self.agent / "settings.json", json.dumps({"defaultTools": ["+grep"]}))
        self.grava("nota.md", "SEGREDO na nota comum\n")
        (lido,) = self.chamada(("grep", {"pattern": "SEGREDO", "path": str(self.home)}))
        self.assertIn("nota.md:1:", lido)
        self.assertIn("linhas de arquivo barrado", lido)
        self.assertNotIn(SEGREDO, self.tudo_que_o_modelo_leu())

    def dialogo(self, resposta, command):
        self.provedor.respostas = [("bash", {"command": command})]
        dialogos = self.rpc().conversa("faça", lambda _: {"confirmed": resposta})
        return dialogos, self.resultado(1)

    def test_na_tela_o_sim_do_dono_roda_o_comando(self):
        dialogos, lido = self.dialogo(True, "git push")
        self.assertEqual([d["method"] for d in dialogos], ["confirm"])
        self.assertIn("git push", dialogos[0]["message"])
        self.assertIn("Bash(git push*)", dialogos[0]["message"])
        # sem remoto, quem responde é o próprio git
        self.assertIn("fatal:", lido)

    def test_na_tela_o_nao_recusa(self):
        _, lido = self.dialogo(False, "git push")
        self.assertIn("O dono não aprovou", lido)
        self.assertNotIn("fatal:", lido)

    def test_a_trava_que_pede_aprovacao_pergunta_na_tela(self):
        dialogos, lido = self.dialogo(False, "ls ~/.config/claude")
        self.assertIn("chave de API", dialogos[0]["message"])
        self.assertIn("O dono não aprovou", lido)

    def test_o_que_barra_nao_chega_a_perguntar(self):
        dialogos, lido = self.dialogo(True, "git push && env")
        self.assertEqual(dialogos, [])
        self.assertIn("Barrado pela regra Bash(env)", lido)


class FalhasNoPi(ComPi):
    """Sobre uma cópia do pacote, para estragar uma peça de cada vez."""

    def setUp(self):
        super().setUp()
        self.pkg = self.tmp / "pacote"
        shutil.copytree(PKG, self.pkg,
                        ignore=shutil.ignore_patterns("tests", "skills", "mods", "bateria", "__pycache__"))
        for name in self.extensoes:
            link = self.agent / "extensions" / name
            link.unlink()
            link.symlink_to(self.pkg / "pi" / "extensions" / name)
        self.grava("proj/a.txt", "CONTEUDO-DO-A\n")

    def estraga(self, rel, text):
        (self.pkg / rel).write_text(text)

    def tres(self):
        return self.chamada(("bash", {"command": "echo RODOU-$((1+1))"}), ("read", {"path": "a.txt"}),
                            ("write", {"path": "b.txt", "content": "x"}))

    def test_o_deny_json_ilegivel_barra_shell_leitura_e_escrita(self):
        for text in ("{", "[]", "{}", '{"read": "x"}'):
            with self.subTest(text=text):
                self.provedor.pedidos.clear()
                self.estraga("permissions/deny.json", text)
                lidos = self.tres()
                for lido in lidos:
                    self.assertIn("Não foi possível conferir o deny.json", lido)
                self.assertFalse((self.proj / "b.txt").exists())

    def test_sem_a_lista_do_que_pergunta_so_o_shell_para(self):
        self.estraga("settings/claude.json", "{")
        bash, read, _ = self.tres()
        self.assertIn("Não foi possível conferir", bash)
        self.assertIn("CONTEUDO-DO-A", read)
        self.assertTrue((self.proj / "b.txt").exists())

    def test_sem_ler_o_comando_o_shell_para(self):
        self.estraga("travas/comando.py", "raise RuntimeError('quebrado')\n")
        bash, read, _ = self.tres()
        self.assertIn("Não foi possível conferir", bash)
        self.assertIn("CONTEUDO-DO-A", read)

    def test_as_travas_quebradas_nao_barram_nada(self):
        quebras = {
            "miolo": ("comum/travas.py", "raise RuntimeError('quebrado')\n"),
            "travas.json": ("travas/travas.json", "{"),
            "trava que estoura o tempo": ("travas/travas.json", json.dumps({"PreToolUse": [
                {"hooks": [{"type": "command", "command": "sleep 30", "timeout": 1}]}]})),
            "trava que devolve lixo": ("travas/travas.json", json.dumps({"PreToolUse": [
                {"hooks": [{"type": "command", "command": "echo lixo; exit 1"}]}]})),
        }
        original = {rel: (self.pkg / rel).read_text() for rel, _ in quebras.values()}
        for nome, (rel, text) in quebras.items():
            with self.subTest(nome):
                self.provedor.pedidos.clear()
                for other, content in original.items():
                    self.estraga(other, content)
                self.estraga(rel, text)
                bash, read, _ = self.tres()
                self.assertIn("RODOU-2", bash)
                self.assertIn("CONTEUDO-DO-A", read)


if __name__ == "__main__":
    unittest.main()
