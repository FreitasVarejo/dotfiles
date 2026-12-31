"""Testes da trava `agents/travas/push-com-aprovacao`: o push e a PR que a regra `ask` não alcança pedem
aprovação (`ask`); o `git push` e o `gh pr create` puros, e o `push` que não é subcomando, não geram saída.

O script não tem `.py`; roda de verdade, com o JSON do evento no stdin, como o Claude Code o chama."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
PKG = Path(__file__).resolve().parents[1]
SCRIPT = PKG / "travas" / "push-com-aprovacao"
HOME = os.path.realpath(tempfile.gettempdir()) + "/casa-da-trava"


def run(event):
    done = subprocess.run([sys.executable, "-I", str(SCRIPT)], input=json.dumps(event), capture_output=True, text=True,
                          env={**os.environ, "HOME": HOME})
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout) if done.stdout.strip() else None


def bash(command, cwd="/tmp"):
    return {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": cwd}


class Trava(unittest.TestCase):
    def asks(self, command, *trechos, cwd="/tmp"):
        out = run(bash(command, cwd))
        self.assertIsNotNone(out, command)
        decision = out["hookSpecificOutput"]
        self.assertEqual(decision["hookEventName"], "PreToolUse")
        self.assertEqual(decision["permissionDecision"], "ask", command)
        for trecho in trechos:
            self.assertIn(trecho, decision["permissionDecisionReason"], command)
        return decision["permissionDecisionReason"]

    def silent(self, *commands):
        for command in commands:
            self.assertIsNone(run(bash(command)), command)


class OpcaoAntesDoPush(Trava):
    def test_o_git_menos_c_que_o_plano_imprime(self):
        self.asks("git -C ~/dotfiles push origin main", "Pasta: ~/dotfiles;", "remote: origin;", "branch: main.")

    def test_as_outras_opcoes_globais(self):
        for options in ("-c a=b", "--git-dir=/r/.git", "--git-dir /r/.git", "--work-tree /r", "--work-tree=/r",
                        "--namespace n", "--namespace=n", "--no-pager", "-P", "-p", "--no-optional-locks",
                        "--config-env=a=B", "-c push.default=current -C /r --no-pager"):
            with self.subTest(options=options):
                self.asks("git %s push" % options, "Push")

    def test_a_pasta_vem_do_cwd_do_cd_e_dos_menos_c(self):
        self.asks("git --no-pager push", "Pasta: /srv/repo;", cwd="/srv/repo")
        self.asks("cd /srv && git -C repo push", "Pasta: /srv/repo;")
        self.asks("git -C /srv -C repo push", "Pasta: /srv/repo;")
        self.asks("git --git-dir=/srv/repo/.git push", "Pasta: /srv/repo/.git;")

    def test_o_que_o_comando_nao_nomeia_diz_que_nao_nomeia(self):
        self.asks("git -C /r push", "remote: o do upstream", "branch: a atual")
        self.asks("git -C /r push -u origin", "remote: origin;", "branch: a atual")

    def test_as_opcoes_do_push_nao_viram_remote_nem_branch(self):
        self.asks("git -C /r push -o ci.skip --receive-pack x origin a b", "remote: origin;", "branch: a, b.")
        self.asks("git -C /r push --repo=outro", "remote: outro;")

    def test_substituicao_no_lugar_do_valor(self):
        self.asks("git -C $(pwd) push", "Push")
        self.asks('git -C "$(pwd)" push', "Push")

    def test_no_meio_de_outros_comandos(self):
        self.asks("cd /tmp && git -C /r push && echo ok", "Pasta: /r;")
        self.asks("git -C /r status; git -C /r push 2>&1 | tail -3", "Push")
        self.asks('echo "$(git -C /r push)"', "Push")
        self.asks("if true; then git -C /r push; fi", "Push")

    def test_dois_pushes_dao_os_dois_motivos(self):
        reason = self.asks("git -C /a push; git -C /b push; git -C /a push", "Pasta: /a;", "Pasta: /b;")
        self.assertEqual(reason.count("Pasta: /a;"), 1)


class PushPuroQueARegraNaoAlcanca(Trava):
    def test_pelo_ssh(self):
        self.asks("ssh pi01 'git push'", "no host pi01", "Pasta: de login")
        self.asks("ssh -p 22 pi01 git push origin main", "no host pi01", "branch: main.")
        self.asks("ssh pi01 'cd ~/dotfiles && git push'", "Pasta: ~/dotfiles no host pi01")
        self.asks("ssh pi01 'git -C dotfiles push'", "Pasta: dotfiles no host pi01")
        self.asks("""ssh pi01 "bash -c 'git push'" """, "no host pi01")

    def test_por_bash_c(self):
        for command in ("bash -c 'git push'", "sh -c 'echo oi; git push'", "bash -lc 'git push'",
                        "sudo env X=1 bash -c 'git push'"):
            with self.subTest(command=command):
                self.asks(command, "Push")
        self.asks("cd /srv && bash -c 'cd repo && git push'", "Pasta: /srv/repo;")

    def test_depois_de_um_prefixo(self):
        for command in ("sudo git push", "sudo -u x git push", "env X=1 git push", "X=1 git push", "nohup git push",
                        "command git push", "time git push", "timeout 60 git push", "timeout 60 git -C /r push",
                        "ls | xargs git push", "flock /tmp/l git push", "setsid git push", "stdbuf -oL git push",
                        "find . -exec git push \\;", "/usr/bin/git push"):
            with self.subTest(command=command):
                self.asks(command, "Push")


class Pr(Trava):
    def test_opcao_antes_do_pr_create(self):
        self.asks("gh -R o/r pr create --fill", "PR", "repo: o/r;", cwd="/srv/x")
        self.asks("gh --repo=o/r pr create", "repo: o/r;")
        self.asks("gh pr -R o/r create --head feat", "repo: o/r;", "branch: feat.")
        self.asks("gh pr new", "PR", "o comando não nomeia")

    def test_dentro_de_outro_shell_ou_depois_de_prefixo(self):
        self.asks("ssh pi01 'gh pr create'", "no host pi01")
        self.asks("bash -c 'gh pr create'", "PR")
        self.asks("timeout 30 gh pr create", "PR")

    def test_o_puro_e_as_outras_acoes_de_pr_ficam_calados(self):
        self.silent("gh pr create --fill", "gh pr create -R o/r", "cd /r && gh pr create", "gh pr list",
                    "gh -R o/r pr view 3", "gh pr checks", "gh issue create")


class Calada(Trava):
    def test_o_push_puro_no_nivel_de_cima_e_da_regra(self):
        self.silent("git push", "git push origin main", "git push -u origin feat", "cd /r && git push",
                    "git status && git push", "git push 2>&1 | tail -3", "(git push)")

    def test_push_como_argumento_de_outra_coisa(self):
        self.silent("git -C /r log --grep push", "git -C /r log --grep=push", "git -C /r stash push",
                    "git -C /r stash push -m x", "git commit -m 'push'", "git -C /r commit -m push",
                    "git -c a=push status", "git -C /r config push.default current",
                    "git -C /r remote set-url --push o u", "git -C push status", "echo git -C /r push",
                    "grep 'git -C x push' f", "ls push", "ssh pi01 'git -C dotfiles pull --ff-only'",
                    "timeout 5 git -C /r fetch", "xargs grep push")

    def test_outra_ferramenta_ou_entrada_torta(self):
        self.assertIsNone(run({"tool_name": "Read", "tool_input": {"file_path": "git -C x push"}}))
        self.assertIsNone(run({"tool_name": "Bash", "tool_input": {}}))
        self.assertIsNone(run({"tool_name": "Bash", "tool_input": "git -C x push"}))
        for stdin in ("", "{ nao", "[1]", "null"):
            done = subprocess.run([sys.executable, "-I", str(SCRIPT)], input=stdin, capture_output=True, text=True)
            self.assertEqual((done.returncode, done.stdout), (0, ""), stdin)


class Registro(unittest.TestCase):
    def test_travas_json_registra_a_trava_no_bash_do_pre_tool_use(self):
        spec = json.loads((PKG / "travas" / "travas.json").read_text())
        groups = [g for g in spec["PreToolUse"] if any("push-com-aprovacao" in h["command"] for h in g["hooks"])]
        self.assertEqual([g["matcher"] for g in groups], ["Bash"])
        self.assertTrue(SCRIPT.stat().st_mode & 0o111)


if __name__ == "__main__":
    unittest.main()
