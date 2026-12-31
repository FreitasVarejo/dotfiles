"""Testes da trava `agents/travas/merge-so-na-lista`: `gh pr merge` num repo da lista não gera saída; fora
dela, quando o repo não se sabe, com `--admin`, por `ssh` ou por `gh api`, é `deny`. Nunca `allow`.

O script não tem `.py`; roda de verdade, com o JSON do evento no stdin, como o Claude Code o chama, sobre
repos git temporários."""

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

sys.dont_write_bytecode = True
PKG = Path(__file__).resolve().parents[1]
SCRIPT = PKG / "travas" / "merge-so-na-lista"
DADOS = PKG / "travas" / "merge-so-na-lista.json"
LISTA = ["freitask-mcp", "mcp-gateway", "freitask.nvim", "pessoal", "volume", "ui-library", "five-sols-on-mars",
         "pi01-docker-system"]
DENTRO = "FreitasVarejo/volume"
FORA = "FreitasVarejo/bjju-vision"


def github(repo):
    return "git@github.com:%s.git" % repo


class Trava(unittest.TestCase):
    """Uma casa temporária e, sob ela, os repos que o teste pedir."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="merge-na-lista-")).resolve()
        cls.env = {k: v for k, v in os.environ.items() if not k.startswith(("GH_", "GIT_", "XDG_CONFIG"))}
        cls.env.update(HOME=str(cls.tmp), GIT_CONFIG_NOSYSTEM="1")
        cls.dentro = cls.repo("dentro", origin=github(DENTRO))
        cls.fora = cls.repo("fora", origin=github(FORA))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def git(cls, folder, *args):
        subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True, env=cls.env)

    @classmethod
    def repo(cls, name, config=(), **remotes):
        folder = cls.tmp / name
        folder.mkdir()
        cls.git(folder, "init", "-q")
        for remote, url in remotes.items():
            cls.git(folder, "remote", "add", remote, url)
        for key, value in config:
            cls.git(folder, "config", key, value)
        return folder

    def run_trava(self, command, cwd=None, script=SCRIPT, **env):
        event = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd or self.dentro)}
        done = subprocess.run([sys.executable, "-I", str(script)], input=json.dumps(event), capture_output=True,
                              text=True, env={**self.env, **env}, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout) if done.stdout.strip() else None

    def barra(self, command, *trechos, **kwargs):
        out = self.run_trava(command, **kwargs)
        self.assertIsNotNone(out, command)
        decision = out["hookSpecificOutput"]
        self.assertEqual(decision["hookEventName"], "PreToolUse")
        self.assertEqual(decision["permissionDecision"], "deny", command)
        reason = decision["permissionDecisionReason"]
        for trecho in ("do dono", *trechos):
            self.assertIn(trecho, reason, command)
        return reason

    def passa(self, *commands, **kwargs):
        for command in commands:
            with self.subTest(command=command):
                self.assertIsNone(self.run_trava(command, **kwargs), command)

    def barram(self, *commands, **kwargs):
        for command in commands:
            with self.subTest(command=command):
                self.barra(command, **kwargs)


class Lista(Trava):
    def test_o_arquivo_de_dados_e_a_lista_que_o_dono_decidiu(self):
        repos = json.loads(DADOS.read_text(encoding="utf-8"))["repos"]
        self.assertEqual(sorted(repos), sorted("FreitasVarejo/" + name for name in LISTA))

    def test_cada_repo_da_lista_passa_calado(self):
        self.passa(*("gh pr merge 3 --squash -R FreitasVarejo/%s" % name for name in LISTA))

    def test_as_formas_do_merge_num_repo_da_lista(self):
        self.passa("gh pr merge", "gh pr merge 3", "gh pr merge '#3' -sd", "gh pr merge feat/x --merge",
                   "gh pr merge 3 --auto --delete-branch", "gh pr merge 3 --disable-auto",
                   "gh pr merge 3 -t titulo -b 'fecha o #2' -A a@b.c --match-head-commit abc",
                   'gh pr merge 3 --squash --body "$(cat corpo.md)"',
                   "gh pr merge 3 -F - <<'E'\ncorpo com https://github.com/o/r/pull/1\nE",
                   "gh pr merge 3 2>&1 | tail -3", "gh pr checks 3 && gh pr merge 3",
                   "timeout 60 gh pr merge 3", "bash -c 'gh pr merge 3'", "GH_PAGER=cat gh pr merge 3",
                   "/usr/bin/gh pr merge 3", "gh pr merge https://github.com/FreitasVarejo/volume/pull/3")

    def test_prefixo_que_nao_muda_o_repo(self):
        self.passa("sudo gh pr merge 3", "env gh pr merge 3", "sudo -u x gh pr merge 3",
                   "gh pr merge 3 --body \"$(cat <<'EOF'\ntexto (com) $x e `crase`\nEOF\n)\"",
                   "grep ssh <<E\nx\nE\ngh pr merge 3")

    def test_maiusculas_nao_importam(self):
        self.passa("gh pr merge 3 -R freitasvarejo/VOLUME", "gh pr merge 3 -R GitHub.com/FreitasVarejo/Volume",
                   "gh pr merge https://GITHUB.com/freitasvarejo/FREITASK.NVIM/pull/1/files")


class ForaDaLista(Trava):
    def test_o_repo_da_pasta(self):
        self.barra("gh pr merge 3", FORA, cwd=self.fora)
        self.barra("gh pr merge", FORA, cwd=self.fora)

    def test_o_repo_que_o_comando_nomeia(self):
        for command in ("gh pr merge 3 -R %s" % FORA, "gh pr merge 3 -R%s" % FORA, "gh pr merge 3 -R=%s" % FORA,
                        "gh pr merge 3 --repo %s" % FORA, "gh pr merge 3 --repo=%s" % FORA,
                        "gh -R %s pr merge 3" % FORA, "gh pr -R %s merge 3" % FORA,
                        "gh --repo=%s pr merge 3" % FORA, "gh pr merge -sdR%s 3" % FORA,
                        "gh pr merge -sR %s 3" % FORA, "gh pr merge 3 -R github.com/%s" % FORA,
                        "gh pr merge 3 -R https://github.com/%s" % FORA, "gh pr merge 3 -R %s" % github(FORA),
                        "gh pr merge https://github.com/%s/pull/3" % FORA):
            with self.subTest(command=command):
                self.barra(command, FORA)

    def test_outro_dono_com_o_mesmo_nome(self):
        self.barra("gh pr merge 3 -R outro/volume", "outro/volume")

    def test_wrappers_prefixos_e_outros_shells(self):
        for command in ("sudo gh pr merge 3", "env gh pr merge 3", "X=1 gh pr merge 3", "nohup gh pr merge 3",
                        "command gh pr merge 3", "time gh pr merge 3", "timeout 60 gh pr merge 3",
                        "setsid gh pr merge 3", "stdbuf -oL gh pr merge 3", "flock /tmp/l gh pr merge 3",
                        "bash -c 'gh pr merge 3'", "sh -lc 'echo oi; gh pr merge 3'", "eval 'gh pr merge 3'",
                        "timeout 9 bash -c 'gh pr merge 3'", "bash <<E\ngh pr merge 3\nE",
                        'echo "$(gh pr merge 3)"', "if true; then gh pr merge 3; fi",
                        "gh pr view 3 && gh pr merge 3", "\\gh pr merge 3", "gh 'pr' \"merge\" 3",
                        "watch gh pr merge 3", "watch -n 5 'gh pr merge 3'", "su -c 'gh pr merge 3'",
                        "su - root -c 'gh pr merge 3'", "script -qc 'gh pr merge 3' /dev/null",
                        "script --command='gh pr merge 3' log", "trap 'gh pr merge 3' EXIT",
                        "trap -- 'gh pr merge 3' EXIT", "timeout 9 watch gh pr merge 3"):
            with self.subTest(command=command):
                self.barra(command, cwd=self.fora)

    def test_o_repo_nomeado_dentro_de_watch_su_script_e_trap(self):
        for form in ("watch gh pr merge 3 -R %s", "watch -n 2 'gh pr merge 3 -R %s'", "su -c 'gh pr merge 3 -R %s'",
                     "script -c 'gh pr merge 3 -R %s' /dev/null", "trap 'gh pr merge 3 -R %s' EXIT"):
            with self.subTest(form=form):
                self.barra(form % FORA, FORA)
                self.passa(form % DENTRO, cwd=self.fora)

    def test_su_e_trap_nao_dizem_a_pasta(self):
        self.barra("su -c 'gh pr merge 3'", "`su`")
        self.barra("trap 'gh pr merge 3' EXIT; cd %s" % self.fora, "`trap`")
        self.passa("trap 'rm -f x' EXIT; gh pr merge 3", "trap - EXIT; gh pr merge 3", "watch -n 5 gh pr checks 3",
                   "script -c 'gh pr view 3' log", "su -c 'ls'")

    def test_dois_merges_dao_o_motivo_de_quem_esta_fora(self):
        reason = self.barra("gh pr merge 1 -R %s; gh pr merge 2 -R %s" % (DENTRO, FORA), FORA)
        self.assertNotIn(DENTRO, reason)


class Precedencia(Trava):
    def test_a_url_vence_o_repo(self):
        self.barra("gh pr merge https://github.com/%s/pull/3 -R %s" % (FORA, DENTRO), FORA)
        self.passa("gh pr merge https://github.com/%s/pull/3 -R %s" % (DENTRO, FORA), cwd=self.fora)

    def test_o_repo_vence_o_gh_repo_e_o_ultimo_repo_vence(self):
        self.passa("GH_REPO=%s gh pr merge 3 -R %s" % (FORA, DENTRO), "gh pr merge 3 -R %s -R %s" % (FORA, DENTRO))
        self.barra("GH_REPO=%s gh pr merge 3 -R %s" % (DENTRO, FORA), FORA)
        self.barra("gh pr merge 3 -R %s -R %s" % (DENTRO, FORA), FORA)

    def test_o_gh_repo_do_prefixo_do_export_e_do_ambiente(self):
        for command in ("GH_REPO=%s gh pr merge 3", "env GH_REPO=%s gh pr merge 3",
                        "export GH_REPO=%s && gh pr merge 3", "export GH_REPO=%s; echo; gh pr merge 3",
                        "GH_REPO=%s bash -c 'gh pr merge 3'", "export GH_REPO=%s; bash -c 'gh pr merge 3'"):
            with self.subTest(command=command):
                self.barra(command % FORA, FORA)
                self.passa(command % DENTRO, cwd=self.fora)
        self.barra("gh pr merge 3", FORA, GH_REPO=FORA)
        self.passa("gh pr merge 3", cwd=self.fora, GH_REPO=DENTRO)
        self.barra("GH_REPO=%s gh pr merge 3" % FORA, FORA, GH_REPO=DENTRO)

    def test_o_gh_repo_vazio_cai_nos_remotes(self):
        self.barra("GH_REPO= gh pr merge 3", FORA, cwd=self.fora, GH_REPO=DENTRO)

    def test_o_gh_repo_que_o_texto_nao_resolve(self):
        self.barram("GH_REPO=%s; gh pr merge 3" % DENTRO, "unset GH_REPO; gh pr merge 3",
                    "export GH_REPO; gh pr merge 3", "export -n GH_REPO=%s; gh pr merge 3" % DENTRO,
                    "export GH_REPO=$(cat r) && gh pr merge 3", "GH_REPO=$(cat r) gh pr merge 3",
                    'GH_REPO="$R" gh pr merge 3', "(export GH_REPO=%s); gh pr merge 3" % DENTRO,
                    "GH_REPO=%s sudo gh pr merge 3" % DENTRO, "GH_REPO=%s env -i gh pr merge 3" % DENTRO)

    def test_o_gh_repo_de_um_comando_nao_vale_no_seguinte(self):
        self.barra("GH_REPO=%s gh pr view 3; gh pr merge 3" % DENTRO, FORA, cwd=self.fora)


class Host(Trava):
    def test_so_o_github(self):
        self.barram("gh pr merge 3 -R ghe.local/%s" % DENTRO, "gh pr merge https://ghe.local/%s/pull/3" % DENTRO,
                    "gh pr merge 3 -R https://gitlab.com/%s" % DENTRO, "GH_HOST=ghe.local gh pr merge 3",
                    "export GH_HOST=ghe.local; gh pr merge 3 -R %s" % DENTRO,
                    "GH_REPO=ghe.local/%s gh pr merge 3" % DENTRO)
        self.barra("gh pr merge 3", GH_HOST="ghe.local")
        self.passa("GH_HOST=github.com gh pr merge 3")


class NaoDaParaSaber(Trava):
    def test_variavel_ou_substituicao_no_lugar_do_repo_ou_da_pr(self):
        self.barram('gh pr merge "$URL"', "gh pr merge $URL", "gh pr merge ${N}", "gh pr merge $(cat pr)",
                    'gh pr merge "$(cat pr)"', "gh pr merge `cat pr`", "gh pr merge --squash $(cat pr)",
                    'gh pr merge "https://github.com/$R/pull/3"', "gh pr merge 3 -R $R", 'gh pr merge 3 -R "$R"',
                    "gh pr merge 3 -R $(cat r)", "gh pr merge 3 -R FreitasVarejo/$N",
                    "gh pr merge 3 --repo=$(cat r)", "gh pr merge 3 $FLAGS",
                    "for n in 1 2; do gh pr merge $n; done",
                    "gh pr merge {https://github.com/o/r/pull/1,}",
                    "gh pr merge 3 -R FreitasVarejo/{volume,bjju-vision}")

    def test_argumentos_que_o_texto_nao_mostra_ou_nao_le(self):
        self.barram("echo u | xargs gh pr merge", "xargs -a f gh pr merge --squash", "parallel gh pr merge ::: u",
                    "find . -execdir gh pr merge 3 \\;", "gh pr merge 1 2", "gh pr merge 3 --opcao-nova x",
                    "gh pr merge 3 -x", "gh pr merge https://github.com/%s/issues/3" % DENTRO)

    def test_shells_demais(self):
        inner = "gh pr merge 3"
        for _ in range(6):
            inner = "bash -c %s" % ("'%s'" % inner.replace("'", "'\\''"))
        self.barra(inner)


class Remotes(Trava):
    def test_a_pasta_vem_do_cwd_e_do_cd(self):
        self.passa("cd %s && gh pr merge 3" % self.dentro, cwd=self.fora)
        self.passa("cd %s && gh pr merge 3" % self.dentro, cwd=self.tmp)
        self.barra("cd %s && gh pr merge 3" % self.fora, FORA)
        self.barra("cd ~/fora && gh pr merge 3", FORA)
        self.barra("cd ~/fora && bash -c 'gh pr merge 3'", FORA)

    def test_pasta_que_nao_se_sabe(self):
        self.barram("cd /nao-existe && gh pr merge 3", "cd $D && gh pr merge 3", "cd $(pwd) && gh pr merge 3",
                    "cd - && gh pr merge 3", "pushd %s && gh pr merge 3" % self.fora,
                    "(cd %s && git pull); gh pr merge 3" % self.fora,
                    "(cd %s); gh pr merge 3" % self.dentro, "env -C %s gh pr merge 3" % self.fora,
                    "GIT_DIR=%s/.git gh pr merge 3" % self.fora, "export GIT_DIR=x; gh pr merge 3",
                    "GH_CONFIG_DIR=/x gh pr merge 3")

    def test_a_linha_que_muda_os_remotes_antes_do_merge(self):
        for before in ("gh repo set-default %s" % FORA, "git remote set-url origin x", "git remote add upstream x",
                       "git config remote.origin.gh-resolved %s" % FORA, "git -C . remote rename origin o"):
            with self.subTest(before=before):
                self.barra("%s && gh pr merge 3" % before, "muda os remotes")
        self.passa("git remote -v && gh pr merge 3", "git config user.name && gh pr merge 3",
                   "gh pr merge 3 && git remote add x y")

    def test_cd_ou_export_que_pode_nao_valer(self):
        volume = self.dentro
        for before in ("cd %s | true;", "cd %s &", "false && cd %s;", "true || cd %s;", "false && cd %s\n",
                       "if false; then cd %s; fi;", "for n in; do cd %s; done;", "false && { cd %s; };",
                       "cd %s 2>/dev/null | cat;"):
            line = before % volume + " gh pr merge 3"
            with self.subTest(line=line):
                self.barra(line, "pode não valer", cwd=self.fora)
        for before in ("export GH_REPO=%s | true;", "export GH_REPO=%s &", "false && export GH_REPO=%s;",
                       "true || export GH_REPO=%s;", "if false; then export GH_REPO=%s; fi;"):
            line = before % DENTRO + " gh pr merge 3"
            with self.subTest(line=line):
                self.barra(line, "pode não valer", cwd=self.fora)

    def test_cd_e_export_numa_cadeia_simples_valem(self):
        self.passa("cd %s && gh pr merge 3 2>&1 | tail -3" % self.dentro,
                   "cd %s; git pull; gh pr merge 3 || echo falhou" % self.dentro,
                   "cd %s || exit 1; gh pr merge 3" % self.dentro,
                   "git fetch && cd %s && gh pr merge 3" % self.dentro,
                   "cd %s && gh pr merge 3 && git pull\n" % self.dentro,
                   "export GH_REPO=%s && gh pr merge 3 | tail" % DENTRO, cwd=self.fora)

    def test_sem_repo_ou_sem_remote(self):
        solta = self.tmp / "solta"
        solta.mkdir()
        self.barra("gh pr merge 3", "não é a pasta de um repo git", cwd=solta)
        self.barra("gh pr merge 3", "não tem remote", cwd=self.repo("sem-remote"))
        self.passa("gh pr merge 3 -R %s" % DENTRO, cwd=solta)

    def test_upstream_vence_github_que_vence_origin(self):
        upstream = self.repo("up", origin=github(DENTRO), upstream=github(FORA))
        self.barra("gh pr merge 3", FORA, cwd=upstream)
        self.barra("gh pr merge 3", FORA, cwd=self.repo("gh", origin=github(DENTRO), github=github(FORA)))
        self.passa("gh pr merge 3", cwd=self.repo("up2", origin=github(FORA), upstream=github(DENTRO)))
        self.passa("gh pr merge 3", cwd=self.repo("outro", origin=github(DENTRO), espelho=github(FORA)))

    def test_o_gh_resolved_vence_a_ordem(self):
        base = self.repo("base", [("remote.fork.gh-resolved", "base")], origin=github(DENTRO), fork=github(FORA))
        self.barra("gh pr merge 3", FORA, cwd=base)
        nomeado = self.repo("nomeado", [("remote.origin.gh-resolved", FORA)], origin=github(DENTRO))
        self.barra("gh pr merge 3", FORA, cwd=nomeado)
        volta = self.repo("volta", [("remote.origin.gh-resolved", DENTRO)], origin=github(FORA))
        self.passa("gh pr merge 3", cwd=volta)

    def test_ambiguidade_recusa(self):
        dois = self.repo("dois", a=github(DENTRO), b=github(FORA))
        self.barra("gh pr merge 3", "mais de um repo", cwd=dois)
        resolvidos = self.repo("resolvidos", [("remote.origin.gh-resolved", "base"),
                                              ("remote.b.gh-resolved", "base")], origin=github(DENTRO), b=github(FORA))
        self.barra("gh pr merge 3", "mais de um repo", cwd=resolvidos)
        iguais = self.repo("iguais", a=github(DENTRO), b="https://github.com/freitasvarejo/volume")
        self.passa("gh pr merge 3", cwd=iguais)

    def test_url_de_remote(self):
        for n, url in enumerate(("https://github.com/%s.git" % DENTRO, "https://github.com/%s" % DENTRO,
                                 "ssh://git@github.com/%s.git" % DENTRO, "https://x@www.github.com/%s" % DENTRO)):
            self.passa("gh pr merge 3", cwd=self.repo("url%d" % n, origin=url))
        for n, url in enumerate(("git@apelido:%s.git" % DENTRO, "/srv/volume.git", "https://gitlab.com/%s" % DENTRO)):
            with self.subTest(url=url):
                self.barra("gh pr merge 3", cwd=self.repo("torta%d" % n, origin=url))


class SempreRecusa(Trava):
    def test_admin(self):
        for command in ("gh pr merge 3 --admin", "gh pr merge --admin 3", "gh pr merge 3 --admin=true",
                        "gh pr merge 3 -s --admin -R %s" % DENTRO, "bash -c 'gh pr merge 3 --admin'"):
            with self.subTest(command=command):
                self.barra(command, "--admin", DENTRO)

    def test_ssh(self):
        for command in ("ssh pi01 'gh pr merge 3'", "ssh pi01 gh pr merge 3 -R %s" % DENTRO,
                        "ssh -p 22 pi01 'cd x && gh pr merge 3'", """ssh pi01 "bash -c 'gh pr merge 3'" """,
                        "timeout 9 ssh pi01 gh pr merge 3", "ssh pi01 <<E\ngh pr merge 3\nE"):
            with self.subTest(command=command):
                self.barra(command, "ssh pi01")
        self.barra("ssh pi01 gh pr merge 3 -R %s" % DENTRO, DENTRO)

    def test_gh_api_com_put(self):
        path = "repos/%s/pulls/3/merge" % DENTRO
        for command in ("gh api -X PUT %s" % path, "gh api %s --method PUT" % path, "gh api -XPUT /%s" % path,
                        "gh api --method=put %s/" % path, "gh api -iXPUT %s" % path,
                        "gh api -X PUT https://api.github.com/%s?x=1" % path,
                        "gh api -X PUT %s -f merge_method=squash" % path, "gh api -X $M %s" % path,
                        "bash -c 'gh api -X PUT %s'" % path, "ssh pi01 gh api -X PUT %s" % path,
                        "timeout 9 gh api -X PUT %s" % path,
                        'gh api -X PUT "repos/%s/pulls/$N/merge"' % DENTRO,
                        'gh api -X PUT "$ENDPOINT"',
                        "seq 3 | xargs -I{} gh api -X PUT repos/%s/pulls/{}/merge" % DENTRO):
            with self.subTest(command=command):
                self.barra(command, "gh api")
        self.barra("gh api -X PUT %s" % path, DENTRO)
        self.barra("gh api -X PUT 'repos/{owner}/{repo}/pulls/3/merge'", "{owner}/{repo}")

    def test_gh_api_que_mergeia_branch_sem_pr(self):
        for repo in (DENTRO, FORA):
            path = "repos/%s/merges" % repo
            for command in ("gh api -X POST %s -f base=main -f head=x" % path, "gh api %s -f base=main" % path,
                            "gh api %s -F base=main" % path, "gh api %s --raw-field=base=main" % path,
                            "gh api %s --input corpo.json" % path, "gh api --input=- /%s <<E\n{}\nE" % path,
                            "gh api -XPOST https://api.github.com/%s/" % path, "gh api -X $M %s" % path):
                with self.subTest(command=command):
                    self.barra(command, "gh api", repo)

    def test_gh_api_graphql_que_mergeia(self):
        (self.dentro / "merge.graphql").write_text("mutation { mergePullRequest(input: {}) { clientMutationId } }")
        self.barram("gh api graphql -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'",
                    "gh api graphql -f query='mutation { enablePullRequestAutoMerge(input: {}) { x } }'",
                    "gh api graphql -f query='mutation { enqueuePullRequest(input: {}) { x } }'",
                    "gh api graphql -f query='mutation { mergeBranch(input: {}) { x } }'",
                    "gh api /graphql -F query=@merge.graphql", "gh api graphql --input merge.graphql",
                    "gh api graphql -F query=@- <<'E'\nmutation { mergePullRequest(input: {}) { x } }\nE",
                    "Q='mutation { mergePullRequest }'; gh api graphql -f query=\"$Q\"",
                    "gh api graphql -F query=@nao-existe.graphql", "gh api graphql --input $F")


class Passa(Trava):
    def test_o_help(self):
        self.passa("gh pr merge --help", "gh pr merge -h", "gh help pr merge", "gh pr merge 3 --admin --help",
                   "ssh pi01 gh pr merge --help", cwd=self.fora)
        self.barra("gh pr merge 3 --body --help", cwd=self.fora)
        self.barra("gh pr merge 3 --help=false", cwd=self.fora)

    def test_texto_que_so_menciona_o_merge(self):
        self.passa("git commit -m 'gh pr merge'", "git commit -m \"gh pr merge 3 --admin\"", "echo gh pr merge 3",
                   "grep -rn 'gh pr merge' .", "rg mergePullRequest", "echo 'gh api -X PUT repos/a/b/pulls/1/merge'",
                   "cat <<'E' > n.md\ngh pr merge 3\nE", "ls # gh pr merge 3", "find . -name gh",
                   "gh pr create --body 'depois: gh pr merge 3'", "gh pr comment 3 -b 'gh pr merge'",
                   "gh pr list --search merge", "gh pr view 3 --json mergeable", "gh issue create -t 'pr merge'",
                   cwd=self.fora)

    def test_gh_api_que_so_consulta(self):
        path = "repos/%s/pulls/3/merge" % FORA
        self.passa("gh api %s" % path, "gh api -X GET %s" % path, "gh api --method GET %s -f a=b" % path,
                   "gh api repos/%s/pulls/3" % FORA, "gh api -X PUT repos/%s/pulls/3/update-branch" % FORA,
                   "gh api graphql -f query='{ viewer { login } }'", "gh api repos/%s/merges" % FORA,
                   "gh api -X GET repos/%s/merges -f a=b" % FORA,
                   "gh api -X POST repos/%s/merge-upstream -f branch=main" % FORA)

    def test_push_e_merge_local_sao_de_outra_regra(self):
        self.passa("git push", "git push origin main", "git merge --ff-only origin/main", "git merge feat",
                   cwd=self.fora)

    def test_outra_ferramenta_ou_entrada_torta(self):
        for event in ({"tool_name": "Read", "tool_input": {"file_path": "gh pr merge 3"}},
                      {"tool_name": "Bash", "tool_input": {}}, {"tool_name": "Bash", "tool_input": "gh pr merge"}):
            done = subprocess.run([sys.executable, "-I", str(SCRIPT)], input=json.dumps(event), capture_output=True,
                                  text=True, env=self.env)
            self.assertEqual((done.returncode, done.stdout), (0, ""), event)
        for stdin in ("", "{ nao", "[1]", "null"):
            done = subprocess.run([sys.executable, "-I", str(SCRIPT)], input=stdin, capture_output=True, text=True)
            self.assertEqual((done.returncode, done.stdout), (0, ""), stdin)


class FalhaFechada(Trava):
    """Uma cópia da trava, para estragar o que está ao lado dela."""

    def copia(self, nome, lista=None, leitor=None):
        folder = self.tmp / nome
        folder.mkdir()
        shutil.copy(SCRIPT, folder)
        shutil.copy(PKG / "travas" / "comando.py", folder)
        if lista is not None:
            (folder / DADOS.name).write_text(lista)
        if leitor is not None:
            (folder / "comando.py").write_text(leitor)
        return folder / SCRIPT.name

    def test_lista_ausente_ou_ilegivel(self):
        listas = {"ausente": None, "torta": "{", "sem-chave": "{}", "texto": '{"repos": "%s"}' % DENTRO,
                  "numeros": '{"repos": [1]}', "lista-solta": '["%s"]' % DENTRO}
        for nome, lista in listas.items():
            with self.subTest(nome):
                self.barra("gh pr merge 3", "não se lê", DENTRO, script=self.copia(nome, lista))
        script = self.copia("sem-permissao", DADOS.read_text())
        os.chmod(script.parent / DADOS.name, 0)
        if os.geteuid():
            self.barra("gh pr merge 3", "não se lê", script=script)
        self.assertIsNone(self.run_trava("ls", script=script))

    def test_a_trava_que_quebra_recusa_o_merge_e_so_ele(self):
        script = self.copia("quebrada", DADOS.read_text(), "raise RuntimeError('quebrado')\n")
        self.barra("gh pr merge 3", "a trava falhou", script=script)
        self.assertIsNone(self.run_trava("git status", script=script))


class Registro(unittest.TestCase):
    def test_travas_json_registra_a_trava_no_bash_do_pre_tool_use(self):
        spec = json.loads((PKG / "travas" / "travas.json").read_text())
        groups = [g for g in spec["PreToolUse"] if any("merge-so-na-lista" in h["command"] for h in g["hooks"])]
        self.assertEqual([g["matcher"] for g in groups], ["Bash"])
        self.assertTrue(SCRIPT.stat().st_mode & 0o111)

    def test_o_miolo_dos_outros_harnesses_recebe_como_barra(self):
        loader = importlib.machinery.SourceFileLoader("travas_comum", str(PKG / "comum" / "travas.py"))
        miolo = importlib.util.module_from_spec(importlib.util.spec_from_loader("travas_comum", loader))
        loader.exec_module(miolo)
        with tempfile.TemporaryDirectory() as tmp:
            call = ("Bash", {"command": "gh pr merge 3 -R %s" % FORA}, tmp)
            got = miolo.dispatch("PreToolUse", "s", [call])
        self.assertEqual(list(got), ["barra"])
        self.assertIn(FORA, got["barra"])


if __name__ == "__main__":
    unittest.main()
