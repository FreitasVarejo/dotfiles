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
import { askRules, denyRules, evaluate, trustRules } from "%s"
import { commands } from "%s"
const home = process.env.HOME, cwd = %s, sets = [denyRules(), askRules(), trustRules(home)], out = []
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
        env = dict(os.environ, HOME=str(self.home))
        env.pop("PI_CODING_AGENT_DIR", None)
        done = subprocess.run([NODE, "--no-warnings", "--input-type=module", "-e", script], capture_output=True,
                              text=True, env=env, timeout=600)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def bash(self, *commands):
        out = self.veredito(*[("bash", {"command": c}) for c in commands])
        return {c: ("barra" if "deny" in v else "pergunta" if v["ask"] else "passa") for c, v in zip(commands, out)}

    def confere(self, esperado, *commands):
        self.assertEqual(self.bash(*commands), {c: esperado for c in commands})

    def test_cada_entrada_de_shell_do_deny_json_barra(self):
        self.confere("barra", *[e[:-2] + " x" if e.endswith(":*") else e for e in DENY["shell"]])

    def test_o_token_do_gh_e_barrado_com_e_sem_argumento(self):
        self.confere("barra", "gh auth token", "gh auth token -h github.com", "gh auth token --hostname=github.com",
                     "gh auth token -u x", 'echo "$(gh auth token -h github.com)"')
        self.confere("passa", "gh auth status", "gh auth token-de-outro-comando")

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

    def test_a_conta_nao_esconde_o_que_o_shell_executa(self):
        self.confere("pergunta", "echo $(( $(git push) ))", "echo $(( `git push` ))", 'echo "$(( $(git push) ))"',
                     "echo $(( $(( $(git push) + 1 )) * 2 ))", "echo $(( (1) + $(git push) ))",
                     "echo $(( '$(git push)' ))", "(( $(git push) ))", "for ((i=$(git push); i<3; i++)); do ls; done",
                     "cat <<EOF\n$(( $(git push) ))\nEOF")
        self.confere("barra", "echo $(( $(gh auth token) + 1 ))", 'echo "$(( `gh auth token` + 1 ))"',
                     "echo $(( $(cat ~/.bashrc.local | wc -l) + 1 ))", 'echo "$(( $(cat ~/.bashrc.local) ))"',
                     "echo $(( `cat ~/.bashrc.local | wc -l` + 1 ))")

    def test_o_que_parece_conta_e_e_comando_se_le(self):
        self.confere("pergunta", "echo $((git push); (ls))", "((git push); (ls))", "cat <<EOF\n$((git push); ls)\nEOF",
                     "echo $[1<<2]\ngit push", "let x=1<<2\ngit push")

    def test_o_comando_nao_se_parte_em_volta_da_substituicao(self):
        self.confere("pergunta", "git $(true) push", "git `true` push", "$(true) git push",
                     'echo "$(case x in x) git push;; esac)"', "x=$(if true; then case a in (a) git push;; esac; fi)")
        self.confere("barra", "cat $(true) ~/.bashrc.local", "cat $((0)) ~/.bashrc.local", "gh $(echo) auth token")

    def test_a_substituicao_colada_na_palavra_nao_esconde_o_comando(self):
        self.confere("barra", "gh auth token$(true)", "env$(true)", "printenv$(true) HOME", "gh auth token$((0))",
                     "cat ~/.bashrc.local$(true)", "cat ~/.bashrc.local`true`", "cat < ~/.bashrc.local$(true)",
                     'env"$(true)"')
        self.confere("pergunta", "$(true)git push", "`true`git push", "git push$(true)", "bash -c 'git push'$(true)",
                     "$(true) timeout $(echo 5) git push", "$(true) git -C $(pwd) push")

    def test_a_substituicao_nao_tira_o_comando_da_pasta_nem_da_vez(self):
        self.confere("barra", "cd $(true) && cat .bashrc.local", "cd $(echo ~) && rm ObsidianVault/daily/a.md",
                     "cd ~/$(true) && cat .config/claude/x-api-key", "cd ~/ObsidianVault/$(true) && rm daily/a.md",
                     "timeout $(echo 5) $(which sudo) cat ~/.bashrc.local", "xargs -n $(nproc) $(which sudo) gh auth token")
        self.confere("pergunta", "timeout $(echo 5) $(echo) git push", "env -S sudo --user x git push",
                     "git -C $(pwd) $(x) push")

    def test_o_shell_aberto_por_su_e_sudo_le_o_que_recebe(self):
        self.confere("pergunta", "su x <<'EOF'\ngit push\nEOF", "su - x <<< 'git push'", "sudo -s <<'EOF'\ngit push\nEOF",
                     "sudo -i <<'EOF'\ngit push\nEOF", "sudo -u x -s <<< 'git push'", "runuser x <<'EOF'\ngit push\nEOF")

    def test_as_outras_escritas_de_flock_su_env_coproc_e_case(self):
        self.confere("pergunta", "flock -- /tmp/l git push", "flock -nw 5 /tmp/l git push",
                     "flock --wait 5 /tmp/l git push", "flock /tmp/l -- git push", "runuser -ux git push",
                     "runuser --user=x git push", "su -c'git push'", "env -a foo git push", "env --argv0 foo git push",
                     "coproc X { git push; }", 'echo $(( $(true # "\ngit push # "\n) ))',
                     'echo "$(case x in y) echo esac;; x) git push;; esac)"',
                     'echo "$( (case a in a) ls;; esac); git push )"',
                     'echo "$(case a in a) case b in b) ls;; esac;; c) git push;; esac)"')

    def test_o_argumento_de_opcao_do_prefixo_nao_vira_o_programa(self):
        self.confere("pergunta", "sudo -u x git push", "sudo -H -u x git push", "sudo -u x -H git push",
                     "sudo -Hu x git push", "sudo -uroot git push", "sudo --user x -E git push", "doas -u x git push")
        self.confere("barra", "sudo -u x -E env", "exec -a x env", "sudo -u x -E gh auth token")

    def test_o_que_flock_su_runuser_e_trap_lancam_se_le(self):
        self.confere("pergunta", "flock /tmp/l git push", "flock /tmp/l -c 'git push'", "flock -w 5 /tmp/l git push",
                     "su -c 'git push'", "su x -c 'git push'", "su -lc 'git push' x", "su --command='git push'",
                     "runuser -u x -- git push", "trap 'git push' EXIT", "trap -- 'git push' INT TERM")
        self.confere("barra", "flock /tmp/l env", "trap 'gh auth token' EXIT")

    def test_contas_e_comandos_comuns_continuam_passando(self):
        self.confere("passa", "echo $((1+2))", "for ((i=0;i<3;i++)); do ls; done", "(( x > 1 )) && ls",
                     "x=$(( (1+2)*3 ))", "echo $((16#ff + (1<<3)))\nls", "echo $(( $(wc -l < a) + 1 ))",
                     'echo "$(date)"', "trap - EXIT", "trap '' INT", "flock /tmp/l ls", "su -c ls", "sudo -u x ls",
                     "x=$(case a in a) echo b;; esac)", "x=$(grep -c 'a|case b' f)", 'echo "$(cat <<EOF\nx\nEOF)"',
                     "git commit -m \"$(cat <<'EOF'\nfoo ) bar (\nEOF\n)\"", "find . \\( -name a -o -name b \\)",
                     'for f in $(ls *.py); do wc -l "$f"; done', 'echo "${#a} $((${#a} - 1))"', "echo a$(date)b",
                     "sudo -s <<'EOF'\nls\nEOF", 'echo "$(case x in (a) echo esac;; *) (ls);; esac)"', "flock -n /tmp/l ls",
                     "coproc cat", "git log $(git merge-base main HEAD)..HEAD")

    def test_a_substituicao_entre_aspas_entregue_a_um_shell_se_le(self):
        self.confere("passa", 'eval "$(ssh-agent)"', 'eval set -- "$(getopt -o a -- "$@")"', 'bash -c "$(cat a)"',
                     'sudo bash -c "$(cat a)"', 'timeout 5 sh -c "$(cat a)"', 'su -c "$(cat a)" x',
                     'trap "$(cat a)" EXIT')
        self.confere("pergunta", 'eval "$(git push)"', 'bash -c "$(git push)"', 'eval "$(cat a)" && git push')
        self.confere("barra", 'eval "$(gh auth token)"')
        self.confere("pergunta", "sudo -iu x <<'EOF'\ngit push\nEOF", "sudo -iu x <<< 'git push'",
                     "sudo -i -u x <<'EOF'\ngit push\nEOF")

    def test_o_texto_de_outro_nao_vira_comando(self):
        self.confere("passa", "sudo docker exec -i db psql <<'SQL'\n-- don't\nSQL", "sudo mysql -s <<'SQL'\n-- it's\nSQL",
                     "sudo sed -i s/a/b/ f <<'EOF'\ndon't\nEOF", "grep su <<'EOF'\nit's\nEOF",
                     "cat >> notas/su <<'EOF'\ndon't\nEOF", 'flock -n /tmp/l grep -c "it\'s" f',
                     'runuser -u x -- grep -c "it\'s" f', "(( env > 0 ))", "echo $((env))", "echo `ls # c`",
                     "cat <<'EOF'\r\nit's\r\nEOF\r", "su postgres -c psql <<'SQL'\n-- it's\nSQL",
                     "su - postgres -c 'psql -At' <<'SQL'\n-- it's\nSQL", "runuser -u x -- psql <<'SQL'\n-- it's\nSQL",
                     "sudo -i -u x psql <<'SQL'\n-- it's\nSQL")

    def test_o_resto_passa(self):
        self.confere("passa", "ls", "git status", "echo git push", "echo 'git push'", "git commit -m 'push depois'",
                     "env FOO=1 ls", "cf zones list", "gh pr view", "grep env a.sh", "echo '$(env)'",
                     "git commit -F - <<'EOF'\ntexto com `gh auth token` citado\nEOF",
                     "git commit -m \"$(cat <<'EOF'\nit's (a) `env` note\nEOF\n)\"", "ls # git push",
                     "# git push", "echo '# git push'", "echo $((1<<2))\nls", "bash -o pipefail script.sh",
                     "bash script.sh -c 'git push'")

    def test_o_comando_que_nao_se_le_e_erro(self):
        for command in ("echo 'sem fechar", 'echo "$(git push"', 'echo "`git push',
                        "echo " + "$(" * 14 + "ls" + ")" * 14):
            done = subprocess.run([sys.executable, "-I", str(EXTENSAO / "adaptador.py"), "comandos"],
                                  input=json.dumps({"command": command, "cwd": str(self.proj)}), capture_output=True,
                                  text=True, timeout=60)
            self.assertNotEqual(done.returncode, 0, command)

    def test_o_comando_que_nao_se_le_responde_o_motivo_sem_os_comandos(self):
        casos = {
            "echo 'sem fechar": ("aspas simples (') sem fechar", False),
            "echo $(ls": ("parêntese (() sem fechar", False),
            "bash -c \"echo 'a\"": ("aspas simples (') sem fechar", False),
            "echo " + "$(" * 14 + "ls" + ")" * 14: ("comando dentro de comando além do que se lê", True),
            "eval " * 14 + "ls": ("comando dentro de comando além do que se lê", True),
            "echo " + "$(" * 101 + "ls" + ")" * 101: ("substituição aninhada além do que se lê", True),
        }
        for command, (motivo, aninhado) in casos.items():
            with self.subTest(command=command):
                done = subprocess.run([sys.executable, "-I", str(EXTENSAO / "adaptador.py"), "comandos"],
                                      input=json.dumps({"command": command, "cwd": str(self.proj)}),
                                      capture_output=True, text=True, timeout=60)
                self.assertEqual(json.loads(done.stdout), {"ilegivel": {"motivo": motivo, "aninhado": aninhado}},
                                 done.stderr)
                self.assertEqual((done.returncode, done.stderr), (1, ""))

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

    def test_quem_copia_ou_liga_o_arquivo_tambem_o_le(self):
        self.confere("barra", "rsync ~/.bashrc.local /tmp/a", "install ~/.bashrc.local /tmp/a",
                     "ln -s ~/.bashrc.local a", "ln ~/.bashrc.local a", "bat ~/.bashrc.local", "batcat ~/.bashrc.local",
                     "scp ~/.bashrc.local maquina:", "perl -pe 1 ~/.bashrc.local", "split ~/.bashrc.local parte",
                     "csplit ~/.bashrc.local 2", "cpio -t -I ~/.bashrc.local", "pr ~/.bashrc.local")
        self.confere("passa", "rsync -a a/ b/", "install -m 755 a /tmp/b", "ln -s a b", "bat README.md",
                     "scp a maquina:", "perl -e 'print 1'", "split -l 10 a", "pr a")

    def test_o_repo_do_gh_no_meio_dos_subcomandos(self):
        self.confere("barra", "gh pr -R a/b merge 3", "gh pr --repo a/b merge 3", "gh pr --repo=a/b merge 3",
                     "gh pr -Ra/b merge 3", "gh -R a/b pr merge 3")
        self.confere("pergunta", "gh pr -R a/b create --fill", "gh pr --repo=a/b create")
        self.confere("passa", "gh pr -R a/b view 3", "gh -R a/b pr list")

    def test_escrever_o_arquivo_da_confianca_pergunta_e_ler_nao(self):
        arquivo = "~/.pi/agent/confianca-claude.json"
        (self.home / ".pi" / "agent").mkdir(parents=True)
        os.symlink(self.home / ".pi" / "agent" / "confianca-claude.json", self.proj / "atalho")
        calls = [("write", {"path": arquivo}), ("edit", {"path": arquivo}), ("write", {"path": "atalho"})]
        for call, veredito in zip(calls, self.veredito(*calls)):
            self.assertEqual(len(veredito["ask"]), 1, call)
            self.assertIn("(confiança na pasta)", veredito["ask"][0])
        self.assertEqual(self.veredito(("read", {"path": arquivo})), [{"ask": []}])
        self.confere("pergunta", "echo '{}' > %s" % arquivo, "echo x >> $HOME/.pi/agent/confianca-claude.json",
                     "echo '{}' | tee %s" % arquivo, "cp /tmp/x.json %s" % arquivo, "mv /tmp/x.json %s" % arquivo,
                     "sed -i s/false/true/ %s" % arquivo, "cd ~/.pi/agent && echo x > confianca-claude.json",
                     "cp /tmp/confianca-claude.json ~/.pi/agent/", "mv /tmp/confianca-claude.json ~/.pi/agent",
                     "cp -t ~/.pi/agent /tmp/confianca-claude.json", "ln -sf /tmp/confianca-claude.json ~/.pi/agent",
                     "bash -c 'echo x > %s'" % arquivo,
                     "cp --target-directory=~/.pi/agent /tmp/confianca-claude.json",
                     "mv --target-directory ~/.pi/agent /tmp/confianca-claude.json",
                     "cp -vt ~/.pi/agent /tmp/confianca-claude.json", "cp -t~/.pi/agent /tmp/confianca-claude.json",
                     "rsync -t /tmp/confianca-claude.json ~/.pi/agent/",
                     "cp --target=~/.pi/agent /tmp/confianca-claude.json",
                     "cp -Zt ~/.pi/agent /tmp/confianca-claude.json", "ln -sFt ~/.pi/agent /tmp/confianca-claude.json",
                     "cd ~/.pi/agent && ln -s /tmp/confianca-claude.json")
        self.confere("passa", "cat %s" % arquivo, "cp %s /tmp/copia.json" % arquivo, "cp /tmp/a ~/.pi/agent/",
                     "cp /tmp/confianca-claude.json /tmp/outra", "ls ~/.pi/agent")

    def test_copiar_para_dentro_da_pasta_escreve_o_arquivo_de_la(self):
        (self.home / "ObsidianVault").mkdir()
        (self.proj / "n.sync-conflict-1.md").write_text("x\n")
        self.confere("barra", "cp n.sync-conflict-1.md ~/ObsidianVault/", "mv *.md ~/ObsidianVault",
                     "cp --target-directory=~/ObsidianVault/daily a.md", "cp -vt ~/ObsidianVault/daily a.md",
                     "rsync -t n.sync-conflict-1.md ~/ObsidianVault/")
        self.confere("passa", "cp n.sync-conflict-1.md /tmp/", "cp ~/ObsidianVault/a.md .")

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

    def test_o_comando_que_nao_se_le_e_recusado_com_o_motivo(self):
        comeco = "O comando não pôde ser lido: %s. A chamada foi recusada porque, sem ler, não dá para conferir as regras. "
        corrija, parta = comeco + "Corrija e mande de novo.", comeco + "Parta em comandos menores."
        casos = [
            ("echo RODOU 'a", corrija % "aspas simples (') sem fechar"),
            ('echo RODOU "a', corrija % 'aspas duplas (") sem fechar'),
            ("echo RODOU $(ls", corrija % "parêntese (() sem fechar"),
            ("echo RODOU `ls", corrija % "crase (`) sem fechar"),
            ("echo RODOU " + "$(" * 14 + "ls" + ")" * 14, parta % "comando dentro de comando além do que se lê"),
            ("echo RODOU " + "$(" * 101 + "ls" + ")" * 101, parta % "substituição aninhada além do que se lê"),
        ]
        lidos = self.chamada(*[("bash", {"command": command}) for command, _ in casos])
        self.assertEqual(lidos, [recusa for _, recusa in casos])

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

    def test_o_grep_truncado_nao_guarda_o_arquivo_barrado_na_sessao(self):
        self.grava(self.agent / "settings.json", json.dumps({"defaultTools": ["+grep"]}))
        # grande o bastante para o pi truncar, e sozinho: o trecho que sobra é dele
        self.grava(".config/claude/x-api-key", "".join("%s %d %s\n" % (SEGREDO, n, "x" * 400) for n in range(300)))
        self.provedor.respostas = [("grep", {"pattern": "SEGREDO", "path": str(self.home), "limit": 1000}), "pronto"]
        saida = self.pi("--mode", "json", "-p", "busque").stdout
        eventos = [json.loads(line) for line in saida.splitlines() if line.startswith("{")]
        (fim,) = [e for e in eventos if e.get("type") == "tool_execution_end"]
        self.assertIn("omitidas", fim["result"]["details"]["truncation"]["content"])
        (sessao,) = self.agent.rglob("*.jsonl")
        for texto in (saida, sessao.read_text(), self.tudo_que_o_modelo_leu()):
            self.assertNotIn(SEGREDO + " ", texto)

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

    def test_escrever_a_confianca_pede_o_sim_do_dono(self):
        arquivo = self.agent / "confianca-claude.json"
        escrita = ("write", {"path": str(arquivo), "content": json.dumps({str(self.proj): True})})
        (lido,) = self.chamada(escrita)
        self.assertIn("não há tela para perguntar", lido)
        self.assertIn("(confiança na pasta)", lido)
        self.assertFalse(arquivo.exists())
        self.provedor.pedidos.clear()
        self.provedor.respostas = [("bash", {"command": "echo '{}' > " + str(arquivo)})]
        dialogos = self.rpc().conversa("faça", lambda _: {"confirmed": False})
        self.assertEqual([d["method"] for d in dialogos], ["confirm"])
        self.assertIn("(confiança na pasta)", dialogos[0]["message"])
        self.assertIn("O dono não aprovou", self.resultado(1))
        self.assertFalse(arquivo.exists())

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

    def test_o_adaptador_quebrado_diz_a_ultima_linha_do_erro(self):
        calado = "o adaptador das travas respondeu o que não é JSON"
        quebras = {
            "travas/comando.py": ("raise RuntimeError('quebrado')\n",
                                  "o adaptador das travas falhou: RuntimeError: quebrado"),
            "pi/extensions/travas/adaptador.py": ("raise SystemExit(1)\n", calado),
        }
        original = {rel: (self.pkg / rel).read_text() for rel in quebras}
        for rel, (text, why) in quebras.items():
            with self.subTest(rel):
                self.provedor.pedidos.clear()
                for other, content in original.items():
                    self.estraga(other, content)
                self.estraga(rel, text)
                (lido,) = self.chamada(("bash", {"command": "ls"}))
                self.assertEqual(lido, "Não foi possível conferir o deny.json, então a chamada foi recusada: " + why)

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


CONFIANCA_JS = """
import { readTrust, saveTrust, trustFile, trustKey } from "%s"
const home = process.env.HOME, [passos] = [%s], out = []
for (const [acao, cwd, valor] of passos) {
  try {
    if (acao === "chave") out.push(trustKey(cwd))
    else if (acao === "le") out.push(readTrust(cwd, home) ?? null)
    else if (acao === "grava") out.push(saveTrust(cwd, home, valor) ?? null)
    else out.push(trustFile(home))
  } catch (error) {
    out.push("erro")
  }
}
console.log(JSON.stringify(out))
"""


@unittest.skipUnless(NODE, "node não encontrado: a confiança só se testa com ele")
class Confianca(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pi-confianca-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home, self.agent = self.tmp / "home", self.tmp / "agent"
        self.repo = self.home / "repo"
        (self.home / "solta" / "dentro").mkdir(parents=True)
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "c")

    def roda(self, *passos):
        script = CONFIANCA_JS % ((PKG / "pi" / "confianca.ts").as_uri(), json.dumps([list(p) for p in passos]))
        done = subprocess.run([NODE, "--no-warnings", "--input-type=module", "-e", script], capture_output=True,
                              text=True, timeout=60,
                              env=dict(os.environ, HOME=str(self.home), PI_CODING_AGENT_DIR=str(self.agent)))
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_o_worktree_herda_e_o_git_posto_a_mao_nao(self):
        worktree = self.tmp / "wt"
        git(self.repo, "worktree", "add", "-q", str(worktree))
        falso = self.tmp / "falso"
        falso.mkdir()
        (falso / ".git").write_text("gitdir: %s/.git/worktrees/wt\n" % self.repo)
        inventado = self.tmp / "inventado"
        inventado.mkdir()
        (inventado / ".git").write_text("gitdir: %s/.git/worktrees/nao-existe\n" % self.repo)
        os.symlink(self.repo, self.tmp / "atalho")
        lidos = self.roda(("grava", str(self.repo), True), ("le", str(worktree)), ("le", str(self.tmp / "atalho")),
                          ("le", str(falso)), ("le", str(inventado)))
        self.assertEqual(lidos, [None, True, True, None, None])

    def test_fora_de_git_vale_a_pasta_e_o_nao_tambem_fica(self):
        solta = self.home / "solta"
        lidos = self.roda(("grava", str(solta), False), ("le", str(solta)), ("le", str(solta / "dentro")),
                          ("arquivo", str(solta)))
        self.assertEqual(lidos[1:3], [False, None])
        self.assertEqual(json.loads(Path(lidos[3]).read_text()), {str(solta): False})
        self.assertEqual(Path(lidos[3]).parent, self.agent)

    def test_o_arquivo_que_nao_se_le_nao_vale_nem_se_sobrescreve(self):
        self.agent.mkdir()
        for texto in ("{", "[1]"):
            (self.agent / "confianca-claude.json").write_text(texto)
            lidos = self.roda(("le", str(self.repo)), ("grava", str(self.repo), True))
            self.assertEqual(lidos, ["torta", "erro"])
            self.assertEqual((self.agent / "confianca-claude.json").read_text(), texto)


def hook(command, matcher=None, **extra):
    group = {"hooks": [dict({"type": "command", "command": command}, **extra)]}
    return group if matcher is None else dict(group, matcher=matcher)


def diz(**specific):
    return "cat >/dev/null; echo '%s'" % json.dumps({"hookSpecificOutput": specific})


class HooksDoProjeto(unittest.TestCase):
    """O protocolo do Claude Code, pelo `adaptador.py` como a extensão o chama."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pi-hooks-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def pede(self, evento, hooks, **campos):
        request = dict({"evento": evento, "sessao": "s", "cwd": str(self.tmp)}, **campos)
        request["projeto"] = {"raiz": str(self.tmp), "hooks": hooks}
        done = subprocess.run([sys.executable, "-I", str(EXTENSAO / "adaptador.py")], input=json.dumps(request),
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def antes(self, *grupos, ferramenta="bash", entrada=None):
        return self.pede("antes", {"PreToolUse": list(grupos)}, ferramenta=ferramenta,
                         entrada=entrada or {"command": "ls"})

    def test_recusa_pelo_codigo_2_e_pelo_json_e_pergunta(self):
        self.assertEqual(self.antes(hook('echo "raiz $CLAUDE_PROJECT_DIR" >&2; exit 2')),
                         {"barra": "raiz %s" % self.tmp})
        nega = diz(permissionDecision="deny", permissionDecisionReason="não")
        self.assertEqual(self.antes(hook(nega)), {"barra": "não"})
        pergunta = diz(permissionDecision="ask", permissionDecisionReason="posso?")
        self.assertEqual(self.antes(hook(pergunta)), {"pergunta": "posso?"})

    def test_o_matcher_e_o_do_claude_code(self):
        barra = "exit 2"
        casa = [("bash", "Bash"), ("bash", "Edit|Bash"), ("bash", "Bas."), ("bash", "*"), ("bash", None),
                ("mcp__a__b", "mcp__a__.*")]
        nao = [("bash", "Bas"), ("bash", "Edit, Write"), ("bash", "("), ("mcp__a__b", "mcp__a")]
        for ferramenta, matcher in casa:
            self.assertIn("barra", self.antes(hook(barra, matcher), ferramenta=ferramenta), matcher)
        for ferramenta, matcher in nao:
            self.assertEqual(self.antes(hook(barra, matcher), ferramenta=ferramenta), {}, matcher)

    def test_o_mesmo_comando_em_dois_grupos_roda_uma_vez(self):
        conta = 'cat >/dev/null; echo x >> "$CLAUDE_PROJECT_DIR/contagem"'
        self.assertEqual(self.antes(hook(conta), hook(conta, "Bash"), hook("exit 0")), {})
        self.assertEqual((self.tmp / "contagem").read_text(), "x\n")
        # o tempo menor de uma repetição não faz o hook estourar
        lento = "sleep 2; exit 2"
        self.assertIn("barra", self.antes(hook(lento, timeout=30), hook(lento, timeout=1)))

    def test_o_hook_que_falha_nao_barra(self):
        falhas = [hook("echo '{'"), hook("exit 1"), hook("/nao/existe"), hook("sleep 30", timeout=1),
                  hook("printf '\\377'"), {"hooks": 3}, 7, {"hooks": [{"type": "prompt", "prompt": "x"}]}]
        for falha in falhas:
            self.assertEqual(self.antes(falha), {}, falha)
            self.assertEqual(self.antes(falha, hook("exit 2")), {"barra": "recusado por um hook do projeto"}, falha)

    def test_o_stop_o_prompt_e_o_toque(self):
        stop = 'grep -q \'"stop_hook_active": false\' && { echo falta >&2; exit 2; }; true'
        self.assertEqual(self.pede("parar", {"Stop": [hook(stop)]}, parada_ativa=False), {"bloqueia": "falta"})
        self.assertEqual(self.pede("parar", {"Stop": [hook(stop)]}, parada_ativa=True), {})
        eco = {"UserPromptSubmit": [hook("grep -o '\"prompt\": \"oi\"'", "ignorado")]}
        self.assertEqual(self.pede("prompt", eco, prompt="oi"), {"contexto": '"prompt": "oi"'})
        partida = {"SessionStart": [hook("echo partiu", "startup"), hook("echo compactou", "compact")]}
        self.assertEqual(self.pede("inicio", partida, origem="compact"), {"contexto": "compactou"})
        toque = {"PostToolUse": [hook(diz(additionalContext="nota"), "Write")],
                 "PostToolUseFailure": [hook("echo falhou >&2; exit 2")]}
        escrita = {"ferramenta": "write", "entrada": {"path": "a", "content": "x"}}
        self.assertEqual(self.pede("depois", toque, **escrita), {"contexto": "nota"})
        self.assertEqual(self.pede("depois", toque, erro=True, **escrita), {"contexto": "falhou"})


class ProjetoNoPi(ComPi):
    """O `.claude/` do projeto no `pi` de verdade."""

    MARCA = 'cat >/dev/null; touch "$CLAUDE_PROJECT_DIR/rodou-%s"'

    def setUp(self):
        super().setUp()
        shutil.rmtree(self.proj / ".git")
        git(self.proj, "init", "-q")
        self.projeto(self.proj)

    def projeto(self, raiz, **hooks):
        settings = {
            "permissions": {"deny": ["Bash(git reset --hard*)"], "ask": ["Bash(echo pergunta*)"]},
            "hooks": dict({
                "SessionStart": [hook("echo CONTEXTO-DA-PARTIDA")],
                "UserPromptSubmit": [hook("cat >/dev/null; echo CONTEXTO-DO-PROMPT")],
                "PreToolUse": [hook(self.MARCA % "pre", "Bash")],
                "PostToolUse": [hook(diz(additionalContext="NOTA-DO-TOQUE"), "Bash")],
                "Stop": [hook(self.MARCA % "stop")],
            }, **hooks),
        }
        (raiz / ".claude" / "skills" / "faz-do-projeto").mkdir(parents=True, exist_ok=True)
        (raiz / ".claude" / "settings.json").write_text(json.dumps(settings))
        (raiz / ".claude" / "skills" / "faz-do-projeto" / "SKILL.md").write_text(
            "---\nname: faz-do-projeto\ndescription: DESCRICAO-DA-SKILL\n---\ncorpo\n")

    def local(self, settings=None):
        """O `.claude/settings.local.json` do projeto; sem `settings`, um com deny, ask e hook."""
        settings = settings or {
            "permissions": {"deny": ["Bash(git clean*)"], "ask": ["Bash(echo local*)"]},
            "hooks": {"PreToolUse": [hook(self.MARCA % "local", "Bash")]},
        }
        text = settings if isinstance(settings, str) else json.dumps(settings)
        (self.proj / ".claude").mkdir(exist_ok=True)
        (self.proj / ".claude" / "settings.local.json").write_text(text)

    def do_local(self):
        return self.chamada(("bash", {"command": "git clean -n"}), ("bash", {"command": "echo local"}),
                            ("bash", {"command": "git reset --hard"}))

    def confia(self, resposta=True):
        self.agent.joinpath("confianca-claude.json").write_text(json.dumps({str(self.proj): resposta}))

    def guardado(self):
        path = self.agent / "confianca-claude.json"
        return json.loads(path.read_text()) if path.exists() else {}

    def enviado(self):
        return json.dumps(self.provedor.pedidos, ensure_ascii=False)

    def marcas(self, raiz=None):
        return sorted(p.name for p in (raiz or self.proj).glob("rodou-*"))

    def passos(self):
        return self.chamada(("bash", {"command": "git reset --hard"}), ("bash", {"command": "echo pergunta"}),
                            ("bash", {"command": "echo livre-$((1+1))"}))

    def test_o_settings_local_soma_as_regras_e_os_hooks_dele(self):
        self.local()
        self.confia()
        clean, pergunta, reset = self.do_local()
        self.assertIn("Barrado pela regra Bash(git clean*) (.claude/settings.local.json do projeto)", clean)
        self.assertIn("não há tela para perguntar", pergunta)
        self.assertIn("(.claude/settings.local.json do projeto)", pergunta)
        self.assertIn("Barrado pela regra Bash(git reset --hard*) (.claude/settings.json do projeto)", reset)
        self.assertEqual(self.marcas(), ["rodou-local", "rodou-pre", "rodou-stop"])

    def test_o_settings_local_sem_confianca_nao_entra(self):
        self.local()
        clean, pergunta, _ = self.do_local()
        self.assertNotIn("Barrado", clean)
        self.assertEqual(pergunta.strip(), "local")
        self.assertEqual(self.marcas(), [])

    def test_so_o_settings_local_ja_pede_confianca(self):
        shutil.rmtree(self.proj / ".claude")
        self.local()
        dialogos, lido = self.conversa({"value": "Sim"})
        self.assertEqual(len(dialogos), 1)
        for parte in ("hooks", "PreToolUse", "deny e ask"):
            self.assertIn(parte, dialogos[0]["title"])
        self.assertNotIn("Barrado", lido)
        self.assertEqual(self.marcas(), ["rodou-local"])

    def test_o_settings_local_quebrado_pergunta_e_o_outro_segue_valendo(self):
        self.local('{"SEGREDO-NO-ERRO": ')
        self.confia()
        reset, livre = self.chamada(("bash", {"command": "git reset --hard"}), ("bash", {"command": "echo livre"}))
        self.assertIn("Barrado pela regra Bash(git reset --hard*)", reset)
        self.assertIn(".claude/settings.local.json do projeto não se lê como settings", livre)
        self.assertNotIn("SEGREDO-NO-ERRO", livre)

    def test_sem_confianca_nada_do_projeto_entra(self):
        for resposta in (None, False):
            with self.subTest(resposta=resposta):
                self.provedor.pedidos.clear()
                if resposta is not None:
                    self.confia(resposta)
                reset, pergunta, livre = self.passos()
                self.assertNotIn("Barrado", reset)
                self.assertEqual(pergunta.strip(), "pergunta")
                self.assertEqual(livre.strip(), "livre-2")
                self.assertEqual(self.marcas(), [])
                for texto in ("DESCRICAO-DA-SKILL", "CONTEXTO-DA-PARTIDA", "CONTEXTO-DO-PROMPT", "NOTA-DO-TOQUE"):
                    self.assertNotIn(texto, self.enviado())
                self.assertEqual(self.guardado(), {} if resposta is None else {str(self.proj): False})

    def test_com_confianca_entram_as_regras_os_hooks_e_as_skills(self):
        self.confia()
        reset, pergunta, livre = self.passos()
        self.assertIn("Barrado pela regra Bash(git reset --hard*) (.claude/settings.json do projeto)", reset)
        self.assertIn("não há tela para perguntar", pergunta)
        self.assertIn("livre-2", livre)
        self.assertIn("NOTA-DO-TOQUE", livre)
        self.assertEqual(self.marcas(), ["rodou-pre", "rodou-stop"])
        for texto in ("DESCRICAO-DA-SKILL", "CONTEXTO-DA-PARTIDA", "CONTEXTO-DO-PROMPT"):
            self.assertIn(texto, self.enviado())

    def test_o_worktree_le_o_settings_local_do_clone_principal(self):
        self.local()
        git(self.proj, "commit", "-q", "--allow-empty", "-m", "c")
        worktree = self.tmp / "wt"
        git(self.proj, "worktree", "add", "-q", str(worktree))
        self.confia()
        self.provedor.respostas = [("bash", {"command": "git clean -n"})]
        self.pi("-p", "--no-session", "faça", cwd=worktree)
        self.assertIn("Barrado pela regra Bash(git clean*) (.claude/settings.local.json do clone principal)",
                      self.resultado(1))
        # o hook que passa mostra que os do principal também rodam, com o worktree como pasta do projeto
        self.provedor.respostas = [("bash", {"command": "echo livre"})]
        self.pi("-p", "--no-session", "faça", cwd=worktree)
        self.assertIn("rodou-local", self.marcas(worktree))

    def test_o_worktree_herda_e_le_o_proprio_claude(self):
        git(self.proj, "commit", "-q", "--allow-empty", "-m", "c")
        worktree = self.tmp / "wt"
        git(self.proj, "worktree", "add", "-q", str(worktree))
        self.projeto(worktree, Stop=[hook(self.MARCA % "do-worktree")])
        self.confia()
        self.provedor.respostas = ["pronto"]
        self.pi("-p", "--no-session", "oi", cwd=worktree)
        self.assertEqual(self.marcas(worktree), ["rodou-do-worktree"])

    def test_a_partida_roda_antes_do_hook_de_prompt(self):
        self.confia()
        self.projeto(self.proj, SessionStart=[hook('touch "$CLAUDE_PROJECT_DIR/partiu"')],
                     UserPromptSubmit=[hook('cat >/dev/null; [ -e "$CLAUDE_PROJECT_DIR/partiu" ] && echo NA-ORDEM')])
        self.provedor.respostas = ["pronto"]
        self.pi("-p", "--no-session", "oi")
        self.assertIn("NA-ORDEM", self.enviado())

    def test_a_confianca_que_nao_se_le_e_avisada_e_nada_entra(self):
        self.agent.joinpath("confianca-claude.json").write_text("{")
        rpc = self.rpc()
        avisos, dialogos = [], []
        # dois prompts: o aviso é um por sessão
        for _ in range(2):
            rpc.manda("prompt", message="oi")
            for line in rpc.proc.stdout:
                data = json.loads(line)
                if data.get("type") == "extension_ui_request":
                    (avisos if data["method"] == "notify" else dialogos).append(data)
                elif data.get("type") == "agent_settled":
                    break
        self.assertEqual(dialogos, [])
        self.assertEqual(len([a for a in avisos if "confianca-claude.json não se lê" in a["message"]]), 1, avisos)
        self.assertEqual(self.marcas(), [])

    def test_o_hook_de_prompt_recusa_antes_do_modelo_e_o_stop_cobra(self):
        self.confia()
        self.projeto(self.proj, UserPromptSubmit=[hook("cat >/dev/null; echo recusado >&2; exit 2")])
        self.pi("-p", "--no-session", "oi")
        self.assertEqual(self.provedor.pedidos, [])
        cobra = 'grep -q \'"stop_hook_active": false\' && { echo FALTA-O-PASSO >&2; exit 2; }; true'
        self.projeto(self.proj, Stop=[hook(cobra)])
        self.provedor.respostas = ["pronto", "de novo"]
        self.pi("-p", "--no-session", "oi")
        self.assertEqual(len(self.provedor.pedidos), 2)
        self.assertIn("FALTA-O-PASSO", textos(self.provedor.pedidos[-1]["messages"], "user"))

    def test_o_settings_quebrado_de_pasta_confiavel_nao_deixa_passar_calado(self):
        self.confia()
        (self.proj / ".claude" / "settings.json").write_text('{"SEGREDO-NO-ERRO": ')
        (lido,) = self.chamada(("bash", {"command": "echo livre"}))
        self.assertIn("não se lê como settings", lido)
        self.assertNotIn("SEGREDO-NO-ERRO", lido)

    def conversa(self, resposta):
        self.provedor.respostas = [("bash", {"command": "git reset --hard"})]
        dialogos = self.rpc().conversa("faça", lambda _: resposta)
        return [d for d in dialogos if d["method"] == "select"], self.resultado(1)

    def test_a_pergunta_vem_uma_vez_e_o_sim_vale_ja_no_primeiro_turno(self):
        dialogos, lido = self.conversa({"value": "Sim"})
        self.assertEqual(len(dialogos), 1)
        self.assertEqual(dialogos[0]["options"], ["Sim", "Não"])
        for parte in (str(self.proj), "hooks", "PreToolUse", "deny e ask", "faz-do-projeto"):
            self.assertIn(parte, dialogos[0]["title"])
        self.assertIn("Barrado pela regra", lido)
        self.assertIn("CONTEXTO-DA-PARTIDA", json.dumps(self.provedor.pedidos[0], ensure_ascii=False))
        self.assertEqual(self.guardado(), {str(self.proj): True})
        self.provedor.pedidos.clear()
        dialogos, lido = self.conversa({"value": "Sim"})
        self.assertEqual(dialogos, [])
        self.assertIn("Barrado pela regra", lido)

    def test_o_nao_fica_guardado_e_o_fechar_nao(self):
        for resposta, guardado in (({"cancelled": True}, {}), ({"value": "Não"}, {str(self.proj): False})):
            with self.subTest(resposta=resposta):
                self.provedor.pedidos.clear()
                dialogos, lido = self.conversa(resposta)
                self.assertEqual(len(dialogos), 1)
                self.assertNotIn("Barrado", lido)
                self.assertEqual(self.marcas(), [])
                self.assertEqual(self.guardado(), guardado)

    def test_o_import_de_fora_tambem_pergunta_e_o_sim_ja_vale(self):
        shutil.rmtree(self.proj / ".claude")
        self.grava("ObsidianVault/nota.md", "NOTA-DO-VAULT\n")
        self.grava("proj/CLAUDE.local.md", "@~/ObsidianVault/nota.md\n")
        self.provedor.respostas = ["pronto"]
        (dialogo,) = [d for d in self.rpc().conversa("oi", lambda _: {"value": "Sim"}) if d["method"] == "select"]
        self.assertIn("@~/ObsidianVault/nota.md", dialogo["title"])
        self.assertIn("NOTA-DO-VAULT", self.enviado())

    def test_o_link_para_fora_do_repo_tambem_pergunta_e_o_sim_ja_vale(self):
        shutil.rmtree(self.proj / ".claude")
        self.grava("ObsidianVault/nota.md", "NOTA-LINKADA\n")
        os.symlink(self.home / "ObsidianVault" / "nota.md", self.proj / "CLAUDE.md")
        self.provedor.respostas = ["pronto"]
        (dialogo,) = [d for d in self.rpc().conversa("oi", lambda _: {"value": "Sim"}) if d["method"] == "select"]
        self.assertIn("link para arquivo de fora do repo (~/proj/CLAUDE.md -> ~/ObsidianVault/nota.md)",
                      dialogo["title"])
        self.assertIn("NOTA-LINKADA", self.enviado())

    def test_o_agents_md_que_e_link_para_fora_pergunta_e_o_nao_o_tira(self):
        shutil.rmtree(self.proj / ".claude")
        self.grava("ObsidianVault/nota.md", "NOTA-LINKADA\n")
        os.symlink(self.home / "ObsidianVault" / "nota.md", self.proj / "AGENTS.md")
        self.provedor.respostas = ["pronto"]
        (dialogo,) = [d for d in self.rpc().conversa("oi", lambda _: {"value": "Não"}) if d["method"] == "select"]
        self.assertIn("link para arquivo de fora do repo (~/proj/AGENTS.md -> ~/ObsidianVault/nota.md)",
                      dialogo["title"])
        self.assertNotIn("NOTA-LINKADA", self.enviado())

    def test_sem_nada_a_confiar_nao_ha_pergunta(self):
        shutil.rmtree(self.proj / ".claude")
        dialogos, _ = self.conversa({"value": "Sim"})
        self.assertEqual(dialogos, [])


if __name__ == "__main__":
    unittest.main()
