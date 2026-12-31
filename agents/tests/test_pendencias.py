"""Testes do `agents/skills/fechar/scripts/pendencias --plano`: o item de push, o
pull e o setup do outro host que dependem dele, e quando o diff pede `./setup.sh`;
o fast-forward do clone principal e a limpeza que depende dele; as redes do docker.

`decide_host`, `setup_reason` e `render_plan` são puras. O push, a limpeza e o diff
local precisam de git de verdade: cada teste monta um bare como `origin` num
diretório temporário. O docker é um falso no PATH."""

import importlib.machinery
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True  # o script testado não ganha __pycache__ ao lado
SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "fechar" / "scripts" / "pendencias"
VAULT_VINCULOS = Path(__file__).resolve().parents[2] / "vault" / ".local" / "bin" / "vault-vinculos"
GIT_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
}


def load():
    loader = importlib.machinery.SourceFileLoader("pendencias", str(SCRIPT))
    spec = importlib.util.spec_from_loader("pendencias", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


P = load()


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


class SetupReason(unittest.TestCase):
    PEDEM = [
        ("M", "agents/permissions/deny.json"),
        ("M", "agents/settings/claude.json"),
        ("M", "agents/travas/travas.json"),
        ("M", "agents/mcp/playwright.json"),
        ("M", "agents/hooks/setup.sh"),
        ("M", "setup.sh"),
        ("M", "vault/hooks/check.sh"),
        ("A", "nvim/init.lua"),
        ("A", "agents/skills/nova/SKILL.md"),
        ("D", "agents/travas/doctor-no-stop"),
        ("D", "bash/.bashrc"),
    ]
    NAO_PEDEM = [
        ("M", "agents/travas/doctor-no-stop"),
        ("M", "agents/travas/verificacao-no-stop"),
        ("M", "agents/skills/fechar/SKILL.md"),
        ("M", "agents/skills/fechar/scripts/pendencias"),
        ("M", "agents/instructions/user.md"),
        ("M", "agents/instructions/machines/pi01.md"),
        ("M", "agents/mcp/README.md"),
        ("M", "agents/tests/test_x.py"),
        ("M", "nvim/init.lua"),
        ("M", "docs/agents/verificacao.md"),
    ]

    def test_pedem(self):
        for st, path in self.PEDEM:
            with self.subTest(st=st, path=path):
                self.assertTrue(P.setup_reason([(st, path)]))

    def test_nao_pedem(self):
        for st, path in self.NAO_PEDEM:
            with self.subTest(st=st, path=path):
                self.assertEqual(P.setup_reason([(st, path)]), "")

    def test_o_motivo_diz_o_arquivo_e_por_que(self):
        reason = P.setup_reason([("M", "agents/permissions/deny.json")])
        self.assertIn("agents/permissions/deny.json", reason)
        self.assertIn("mescla", reason)

    def test_um_arquivo_que_pede_basta(self):
        changes = [("M", "agents/skills/fechar/SKILL.md"), ("M", "agents/settings/claude.json")]
        self.assertIn("agents/settings/claude.json", P.setup_reason(changes))


class DecideHost(unittest.TestCase):
    def fact(self, **kw):
        return {"alvo": "pi01", "behind": 0, "ahead": 0, "dirty": 0, **kw}

    def push(self, ahead=2):
        return P.item("git -C /x push origin main", "push", push={"ahead": ahead})

    def diff(self, changes=(("M", "agents/permissions/deny.json"),)):
        return lambda: (list(changes), None)

    def test_host_em_dia_sem_push_nao_propoe_nada(self):
        self.assertEqual(P.decide_host("pi01", self.fact(), self.diff()), ([], []))

    def test_host_em_dia_com_push_propoe_pull_e_setup_dependentes(self):
        push = self.push(ahead=2)
        items, fora = P.decide_host("pi01", self.fact(), self.diff(), push=push)
        self.assertEqual(fora, [])
        pull, setup = items
        self.assertEqual(pull["cmd"], "ssh pi01 'git -C ~/dotfiles pull --ff-only'")
        self.assertIs(pull["dep"], push)
        self.assertIn("2 commits", pull["why"])
        self.assertIs(setup["dep"], pull)
        self.assertIn("agents/permissions/deny.json", setup["why"])

    def test_com_push_e_sem_motivo_de_setup_so_o_pull(self):
        items, fora = P.decide_host("pi01", self.fact(), self.diff([("M", "nvim/init.lua")]), push=self.push())
        self.assertEqual([i["cmd"] for i in items], ["ssh pi01 'git -C ~/dotfiles pull --ff-only'"])
        self.assertEqual(fora, [])

    def test_host_ja_atras_soma_o_que_o_push_leva(self):
        items, _ = P.decide_host("pi01", self.fact(behind=1), self.diff(), push=self.push(ahead=2))
        self.assertIn("3 commits", items[0]["why"])

    def test_host_ja_atras_sem_push_propoe_o_pull_sem_dependencia(self):
        items, _ = P.decide_host("pi01", self.fact(behind=1), self.diff([("M", "nvim/init.lua")]))
        self.assertIsNone(items[0]["dep"])

    def test_com_push_sem_saber_o_diff_o_host_sai_do_plano(self):
        items, fora = P.decide_host("pi01", self.fact(), lambda: (None, "o commit abc do host não existe no clone local"),
                                    push=self.push())
        self.assertEqual(items, [])
        self.assertEqual(len(fora), 1)
        self.assertIn("não existe no clone local", fora[0])

    def test_host_sujo_ou_a_frente_fica_fora_mesmo_com_push(self):
        for kw in ({"dirty": 2}, {"ahead": 1}):
            with self.subTest(kw=kw):
                items, fora = P.decide_host("pi01", self.fact(**kw), self.diff(), push=self.push())
                self.assertEqual(items, [])
                self.assertEqual(len(fora), 1)


class RenderPlan(unittest.TestCase):
    def test_o_pull_diz_de_qual_push_depende(self):
        push = P.item("git -C /x push origin main", "push")
        pull = P.item("ssh pi01 'git -C ~/dotfiles pull --ff-only'", "depende do push (\0): host atrás", dep=push)
        setup = P.item("ssh pi01 'cd ~/dotfiles && ./setup.sh'", "depende do pull (\0): x", dep=pull)
        lines = P.render_plan([push, pull, setup], [])
        self.assertTrue(lines[0].startswith("P1. git -C /x push origin main"))
        self.assertIn("depende do push (P1)", lines[1])
        self.assertIn("depende do pull (P2)", lines[2])

    def test_faxina_com_plano_nao_promete_remover_worktree_desta_sessao_neste_fechamento(self):
        ff = P.item("git -C /x merge --ff-only origin/main", "ff")
        entries = [
            {"where": "~/wt-a [a] já está em origin/main", "dep": ff, "sessao": False},
            {"where": "~/wt-b [b] já está em origin/main", "dep": None, "sessao": False},
            {"where": "~/wt-s [s] já está em origin/main", "dep": None, "sessao": True},
        ]
        lines = P.render_plan([ff], [], entries)
        self.assertIn("- faxina: ~/wt-a [a] já está em origin/main; a faxina a remove depois de P1, numa rodada seguinte",
                      lines)
        self.assertIn("- faxina: ~/wt-b [b] já está em origin/main; a faxina a remove", lines)
        self.assertIn("- faxina: ~/wt-s [s] já está em origin/main; com o plano por rodar, quem a remove é uma rodada seguinte da faxina",
                      lines)
        self.assertNotIn("neste fechamento", "\n".join(lines))

    def test_faxina_sem_plano_diz_que_a_worktree_da_sessao_sai_neste_fechamento(self):
        lines = P.render_plan([], [], [{"where": "~/wt-s [s] já está em origin/main", "dep": None, "sessao": True}])
        self.assertEqual(lines, [
            "(nada a propor)",
            "- faxina: ~/wt-s [s] já está em origin/main; a faxina a remove neste fechamento",
        ])


class Repo(unittest.TestCase):
    """Um clone com bare como origin; a branch padrão é `main`."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.set_docker()
        patcher = mock.patch.dict(os.environ, {**GIT_ENV, "PATH": str(self.bin) + os.pathsep + os.environ["PATH"]})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.origin = self.tmp / "origin.git"
        self.work = self.tmp / "work"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True)
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.work)], check=True, capture_output=True)
        self.commit(self.work, "inicial")
        git(self.work, "push", "-q", "-u", "origin", "main")
        git(self.work, "remote", "set-head", "origin", "main")

    def set_docker(self, containers=(), rc=0):
        fake = self.bin / "docker"
        fake.write_text("#!/bin/sh\ncase \"$1\" in\nps) printf %%s %s ;;\nnetwork) ;;\nesac\nexit %d\n"
                        % (shlex.quote("\n".join(str(c) for c in containers)), rc))
        fake.chmod(0o755)

    def commit(self, root, subject, path=None, quando=None):
        path = path or subject.replace(" ", "-") + ".txt"
        target = Path(root) / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(subject + "\n")
        git(root, "add", "-A")
        env = None if quando is None else {**os.environ, "GIT_AUTHOR_DATE": "%d +0000" % quando,
                                           "GIT_COMMITTER_DATE": "%d +0000" % quando}
        subprocess.run(["git", "-C", str(root), "commit", "-q", "-m", subject], check=True, capture_output=True,
                       text=True, env=env)

    def envelhece_reflog(self, wt, quando):
        log = Path(git(wt, "rev-parse", "--path-format=absolute", "--git-path", "logs/HEAD"))
        if log.exists():
            text = re.sub(r"> \d+ ([+-]\d{4})\t", "> %d \\1\t" % quando, log.read_text())
            log.write_text(text)

    def worktree(self, branch, start=None):
        path = self.tmp / branch
        git(self.work, "worktree", "add", "-q", "-b", branch, str(path), *([start] if start else []))
        return path

    def plan(self, *roots, net=True, dela=(), faxina=None):
        return P.plan_repo(str(self.work), [str(r) for r in roots], net, [str(r) for r in dela], faxina)

    def push_cmd(self, root, branch):
        return "git -C %s push origin %s" % (P.shpath(str(root)), shlex.quote(branch))

    def pushes(self, items):
        return [i for i in items if i.get("push")]


class PlanPush(Repo):
    def test_repo_a_frente_e_sem_esteira_entra(self):
        self.commit(self.work, "feito na sessao")
        items, fora = self.plan(self.work)
        (push,) = self.pushes(items)
        self.assertEqual(push["cmd"], self.push_cmd(self.work, "main"))
        self.assertIn("1 commit", push["why"])
        self.assertIn("feito na sessao", push["why"])
        self.assertEqual(fora, [])

    def test_o_motivo_lista_cada_commit_e_avisa_do_de_outra_sessao(self):
        self.commit(self.work, "primeiro")
        self.commit(self.work, "segundo")
        (push,) = self.pushes(self.plan(self.work)[0])
        self.assertIn("2 commits", push["why"])
        self.assertIn("primeiro", push["why"])
        self.assertIn("segundo", push["why"])
        self.assertIn("outra sessão", push["why"])

    def test_nunca_forca(self):
        self.commit(self.work, "x")
        items, fora = self.plan(self.work)
        for text in [i["cmd"] + i["why"] for i in items] + fora:
            self.assertNotIn("--force", text)
            self.assertNotIn("+main", text)

    def test_em_dia_nao_propoe_nada(self):
        self.assertEqual(self.plan(self.work), ([], []))

    def test_branch_padrao_com_esteira_fica_fora_do_plano(self):
        self.commit(self.work, "ci", ".github/workflows/ci.yml")
        git(self.work, "push", "-q")
        self.commit(self.work, "mais um")
        items, fora = self.plan(self.work)
        self.assertEqual(self.pushes(items), [])
        (motivo,) = fora
        self.assertIn(".github/workflows", motivo)
        self.assertIn("PR", motivo)

    def test_branch_de_pr_a_frente_em_repo_com_esteira_entra(self):
        self.commit(self.work, "ci", ".github/workflows/ci.yml")
        git(self.work, "push", "-q")
        wt = self.worktree("feat")
        self.commit(wt, "da feature")
        git(wt, "push", "-q", "-u", "origin", "feat")
        self.commit(wt, "ajuste do review")
        items, fora = self.plan(wt)
        (push,) = self.pushes(items)
        self.assertEqual(push["cmd"], self.push_cmd(wt, "feat"))
        self.assertIn("ajuste do review", push["why"])
        self.assertEqual(fora, [])

    def test_branch_sem_upstream_e_com_commit_proprio_fica_fora(self):
        wt = self.worktree("nova")
        self.commit(wt, "so local")
        items, fora = self.plan(wt)
        self.assertEqual(self.pushes(items), [])
        (motivo,) = fora
        self.assertIn("sem upstream", motivo)

    def test_branch_recem_criada_sem_commit_nao_aparece(self):
        wt = self.worktree("vazia")
        self.assertEqual(self.pushes(self.plan(wt)[0]), [])
        self.assertEqual([f for f in self.plan(wt)[1] if "sem upstream" in f], [])

    def test_branch_atras_e_a_frente_fica_fora(self):
        outro = self.tmp / "outro"
        subprocess.run(["git", "clone", "-q", str(self.origin), str(outro)], check=True, capture_output=True)
        self.commit(outro, "de outra maquina")
        git(outro, "push", "-q")
        self.commit(self.work, "meu")
        git(self.work, "fetch", "-q")
        items, fora = self.plan(self.work)
        self.assertEqual(self.pushes(items), [])
        (motivo,) = fora
        self.assertIn("atrás", motivo)
        self.assertIn("à frente", motivo)

    def test_branch_so_atras_nao_vira_push(self):
        outro = self.tmp / "outro"
        subprocess.run(["git", "clone", "-q", str(self.origin), str(outro)], check=True, capture_output=True)
        self.commit(outro, "de outra maquina")
        git(outro, "push", "-q")
        git(self.work, "fetch", "-q")
        items, fora = self.plan(self.work)
        self.assertEqual(self.pushes(items), [])
        self.assertEqual([i["cmd"] for i in items], ["git -C %s merge --ff-only origin/main" % P.shpath(str(self.work))])
        self.assertEqual(fora, [])

    def test_upstream_com_outro_nome_nunca_vira_push(self):
        # `worktree add -b x origin/main` faz a branch seguir origin/main: `push origin x:main` seria o desastre.
        wt = self.worktree("feat", start="origin/main")
        self.assertEqual(git(wt, "config", "branch.feat.merge"), "refs/heads/main")
        self.commit(wt, "da feature")
        items, fora = self.plan(wt)
        self.assertEqual(self.pushes(items), [])
        (motivo,) = fora
        self.assertIn("origin/main", motivo)
        self.assertIn("nome", motivo)

    def test_sem_rede_nao_propoe_o_push(self):
        self.commit(self.work, "x")
        items, fora = self.plan(self.work, net=False)
        self.assertEqual(self.pushes(items), [])
        (motivo,) = fora
        self.assertIn("--sem-rede", motivo)

    def test_repo_sem_origin_nao_aparece(self):
        sem = self.tmp / "sem"
        subprocess.run(["git", "init", "-q", "-b", "main", str(sem)], check=True)
        self.commit(sem, "so local")
        self.assertEqual(P.plan_repo(str(sem), [str(sem)], True), ([], []))

    def test_cabeca_destacada_nao_aparece(self):
        git(self.work, "checkout", "-q", "--detach")
        self.assertEqual(self.plan(self.work), ([], []))


class PlanLimpeza(Repo):
    """O fast-forward do clone principal, os `worktree remove`/`branch -d` que dependem dele e o motivo de cada um."""

    def avanca_origin(self, subject="mergeado noutro lugar"):
        """Um commit novo no origin/main, visto pelo fetch, e o clone principal fica atrás."""
        outro = self.tmp / "outro"
        if not outro.exists():
            subprocess.run(["git", "clone", "-q", str(self.origin), str(outro)], check=True, capture_output=True)
        git(outro, "pull", "-q")
        self.commit(outro, subject)
        git(outro, "push", "-q")
        git(self.work, "fetch", "-q")

    def sub_branch_mergeada(self, branch, quando=None):
        """Worktree de uma sub-branch sem upstream que o PR levou ao origin/main, com o principal parado antes dele:
        o `branch -d` só aceita depois do fast-forward (as `issue-105-*` do bjju-vision em 21/10)."""
        wt = self.worktree(branch)
        self.commit(wt, "da " + branch, quando=quando)
        if quando is not None:
            self.envelhece_reflog(wt, quando)
        git(wt, "push", "-q", "origin", "%s:main" % branch)
        git(self.work, "fetch", "-q")
        return wt

    def antiga(self):
        return int(time.time()) - 30 * 3600

    def mergeada_antiga(self, branch, ignore=()):
        wt = self.worktree(branch)
        quando = self.antiga()
        if ignore:
            (wt / ".gitignore").write_text("\n".join(ignore) + "\n")
            git(wt, "add", "-A")
            env = {**os.environ, "GIT_AUTHOR_DATE": "%d +0000" % quando, "GIT_COMMITTER_DATE": "%d +0000" % quando}
            subprocess.run(["git", "-C", str(wt), "commit", "-q", "-m", "ignora " + branch], check=True,
                           capture_output=True, text=True, env=env)
        else:
            self.commit(wt, "da " + branch, quando=quando)
        self.envelhece_reflog(wt, quando)
        git(wt, "push", "-q", "-u", "origin", branch)
        git(self.work, "merge", "-q", "--ff-only", branch)
        git(self.work, "push", "-q")
        return wt

    def ff_cmd(self):
        return "git -C %s merge --ff-only origin/main" % P.shpath(str(self.work))

    def by_cmd(self, items, needle):
        (found,) = [i for i in items if needle in i["cmd"]]
        return found

    def test_principal_atras_e_limpo_ganha_o_fast_forward(self):
        self.avanca_origin()
        (self.work / "novo.txt").write_text("arquivo novo não impede\n")
        items, fora = self.plan(self.work)
        (ff,) = items
        self.assertEqual(ff["cmd"], self.ff_cmd())
        self.assertIn("1 commit atrás de origin/main", ff["why"])
        self.assertEqual(fora, [])

    def test_sem_rede_o_fast_forward_vai_ate_onde_o_fetch_viu(self):
        self.avanca_origin()
        self.assertEqual([i["cmd"] for i in self.plan(self.work, net=False)[0]], [self.ff_cmd()])

    def test_arquivo_rastreado_modificado_tira_o_fast_forward(self):
        self.avanca_origin()
        (self.work / "inicial.txt").write_text("mexido\n")
        items, fora = self.plan(self.work)
        self.assertEqual(items, [])
        (motivo,) = fora
        self.assertIn("arquivo rastreado modificado", motivo)

    def test_principal_fora_da_branch_padrao_ou_divergido_nao_ganha_fast_forward(self):
        self.avanca_origin()
        git(self.work, "checkout", "-q", "-b", "outra")
        self.assertEqual(self.plan(self.work), ([], []))
        git(self.work, "checkout", "-q", "main")
        self.commit(self.work, "local")
        items, fora = self.plan(self.work)
        self.assertEqual(items, [])
        self.assertNotIn("fast-forward", " ".join(fora))

    def test_worktree_limpa_que_so_sai_depois_do_fast_forward_vai_para_a_faxina(self):
        self.sub_branch_mergeada("sub", quando=self.antiga())
        faxina = []
        items, fora = self.plan(self.work, faxina=faxina)
        self.assertEqual(fora, [])
        (ff,) = items
        self.assertEqual(ff["cmd"], self.ff_cmd())
        lines = P.render_plan(items, fora, faxina)
        self.assertTrue(lines[0].startswith("P1. " + self.ff_cmd()))
        self.assertIn("- faxina: %s [sub] já está em origin/main; a faxina a remove depois de P1, numa rodada seguinte"
                      % P.tilde(str(self.tmp / "sub")), lines)

    def test_worktree_com_ignorado_que_so_sai_depois_do_fast_forward_depende_dele(self):
        wt = self.worktree("sub")
        quando = self.antiga()
        self.commit(wt, ".env", ".gitignore", quando=quando)
        self.envelhece_reflog(wt, quando)
        git(wt, "push", "-q", "origin", "sub:main")
        git(self.work, "fetch", "-q")
        (wt / ".env").write_text("S=1\n")
        items, fora = self.plan(self.work)
        self.assertEqual(fora, [])
        ff = self.by_cmd(items, "merge --ff-only")
        rm = self.by_cmd(items, "worktree remove")
        self.assertIs(rm["dep"], ff)
        lines = P.render_plan(items, fora)
        self.assertTrue(lines[0].startswith("P1. " + self.ff_cmd()))
        self.assertIn("depende do fast-forward (P1)", lines[1])
        self.assertIn("o arquivo ignorado .env", lines[1])
        # Rodados na ordem do plano, o git aceita os dois.
        for it in (ff, rm):
            subprocess.run(["bash", "-c", it["cmd"]], check=True, capture_output=True)
        self.assertFalse(wt.exists())
        self.assertEqual(git(self.work, "branch", "--list", "sub"), "")

    def test_branch_fora_de_worktree_que_so_sai_depois_do_fast_forward_depende_dele(self):
        wt = self.sub_branch_mergeada("sub")
        git(self.work, "worktree", "remove", str(wt))
        items, _ = self.plan(self.work)
        self.assertIs(self.by_cmd(items, "branch -d sub")["dep"], self.by_cmd(items, "merge --ff-only"))

    def test_sem_fast_forward_possivel_a_worktree_fica_fora(self):
        self.sub_branch_mergeada("sub", quando=self.antiga())
        (self.work / "inicial.txt").write_text("mexido\n")
        items, fora = self.plan(self.work)
        self.assertEqual(items, [])
        self.assertIn("atualize o clone principal antes", " ".join(fora))

    def test_worktree_recente_com_processo_ou_container_fica_fora_sem_pedido(self):
        self.sub_branch_mergeada("rec")
        items, fora = self.plan(self.work)
        self.assertEqual([i for i in items if "worktree remove" in i["cmd"]], [])
        self.assertIn("recente", " ".join(fora))
        git(self.work, "merge", "-q", "--ff-only", "origin/main")

        wt = self.mergeada_antiga("ant")
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], cwd=wt)
        self.addCleanup(lambda: (proc.terminate(), proc.wait()))
        faxina = []
        items, fora = self.plan(self.work, faxina=faxina)
        self.assertEqual(items, [])
        self.assertEqual(faxina, [])
        self.assertIn("processo com o cwd nela", " ".join(fora))
        proc.terminate()
        proc.wait()

        self.set_docker(containers=[wt / "sub"])
        items, fora = self.plan(self.work, faxina=faxina)
        self.assertEqual(items, [])
        self.assertEqual(faxina, [])
        self.assertIn("container rodando", " ".join(fora))

        self.set_docker(rc=1)
        items, fora = self.plan(self.work, faxina=faxina)
        self.assertEqual(items, [])
        self.assertIn("docker não respondeu", " ".join(fora))

    def test_worktree_de_outra_sessao_e_desta_sessao_entre_faxina_e_plano(self):
        wt = self.mergeada_antiga("feita", ignore=[".env"])
        faxina = []
        items, fora = self.plan(self.work, faxina=faxina)
        self.assertEqual(items, [])
        self.assertEqual(fora, [])
        self.assertEqual(len(faxina), 1)
        self.assertFalse(faxina[0]["sessao"])

        (wt / ".env").write_text("S=1\n")
        (rm,) = self.plan(self.work)[0]
        self.assertIn("worktree remove", rm["cmd"])
        self.assertIsNone(rm["dep"])
        self.assertFalse(rm["last"])
        self.assertIn("worktree [feita] de outra sessão já está em origin/main", rm["why"])
        self.assertIn("o arquivo ignorado .env", rm["why"])

        (rm,) = self.plan(self.work, wt, dela=[wt])[0]
        self.assertTrue(rm["last"])
        self.assertIn("desta sessão", rm["why"])

        (wt / ".env").unlink()
        faxina = []
        items, fora = self.plan(self.work, wt, dela=[wt], faxina=faxina)
        self.assertEqual(items, [])
        self.assertEqual(fora, [])
        self.assertEqual(len(faxina), 1)
        self.assertTrue(faxina[0]["sessao"])

    def test_o_motivo_nomeia_todo_ignorado_e_resume_as_pastas_que_se_recriam(self):
        avulsos = [".env", ".impeccable/hook.cache.json", "a.log", "b.log", "c.log", "d.log"]
        recriaveis = ["build", "coverage", "dist", "node_modules", "target"]
        outras = ["out"]
        wt = self.mergeada_antiga("ign", ignore=[".env", "hook.cache.json", "*.log"] + [p + "/" for p in recriaveis + outras])
        # Só pastas recriáveis: vai para a faxina, sem pedir OK.
        for p in recriaveis:
            (wt / p).mkdir(exist_ok=True)
            (wt / p / "x").write_text("x\n")
        faxina = []
        items, fora = self.plan(self.work, faxina=faxina)
        self.assertEqual(items, [])
        self.assertEqual(fora, [])
        self.assertEqual(len(faxina), 1)

        # Com avulsos e pasta fora do conjunto: volta para o plano, nomeando cada um e resumindo as recriáveis.
        for f in avulsos + ["out/x"]:
            (wt / f).parent.mkdir(parents=True, exist_ok=True)
            (wt / f).write_text("x\n")
        (rm,) = self.plan(self.work)[0]
        self.assertIn("os arquivos ignorados %s" % ", ".join(sorted(avulsos)), rm["why"])
        self.assertIn("a pasta ignorada out/", rm["why"])
        self.assertIn("as pastas que se recriam build/, coverage/, dist/, node_modules/, …", rm["why"])

    def test_pasta_recriavel_com_arquivo_rastreado_segura_o_ignorado_dentro_dela(self):
        wt = self.worktree("rast")
        quando = self.antiga()
        (wt / ".gitignore").write_text("*.o\n")
        (wt / "dist").mkdir()
        (wt / "dist" / ".gitkeep").write_text("")
        git(wt, "add", "-A")
        env = {**os.environ, "GIT_AUTHOR_DATE": "%d +0000" % quando, "GIT_COMMITTER_DATE": "%d +0000" % quando}
        subprocess.run(["git", "-C", str(wt), "commit", "-q", "-m", "dist rastreada"], check=True,
                       capture_output=True, text=True, env=env)
        self.envelhece_reflog(wt, quando)
        git(wt, "push", "-q", "-u", "origin", "rast")
        git(self.work, "merge", "-q", "--ff-only", "rast")
        git(self.work, "push", "-q")
        (wt / "dist" / "a.o").write_text("bin\n")
        (rm,) = self.plan(self.work)[0]
        self.assertIn("o arquivo ignorado dist/a.o", rm["why"])

    def test_nunca_forca_nem_poda(self):
        wt = self.worktree("sub")
        quando = self.antiga()
        self.commit(wt, ".env", ".gitignore", quando=quando)
        self.envelhece_reflog(wt, quando)
        git(wt, "push", "-q", "origin", "sub:main")
        git(self.work, "fetch", "-q")
        (wt / ".env").write_text("S=1\n")
        for text in [i["cmd"] for i in self.plan(self.work)[0]]:
            self.assertNotRegex(text, r"--force| -D |prune")


def compose(projeto, chave="default", nome=None):
    """Rede que o compose criou, com os rótulos de projeto e de chave. `nome`: o `name:` próprio."""
    return (nome or "%s_%s" % (projeto, chave), projeto, chave)


def avulsa(nome):
    """Rede sem o rótulo do compose: as do docker e a criada à mão."""
    return (nome, "", "")


class RedesVazias(unittest.TestCase):
    """As redes vêm de um `docker` falso no PATH: `network ls` e `ps --all`, como o script os chama. O falso
    carrega os rótulos: com o `--filter label=com.docker.compose.network`, só lista as redes do compose. As
    redes saem do `pendencias --plano` e ficam com a `faxina`."""

    def docker(self, redes, usadas, rc=0):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        fake = Path(tmp.name) / "docker"
        linhas = lambda rs: shlex.quote("\n".join("\t".join(r) for r in rs))
        fake.write_text('#!/bin/sh\ncase "$1" in\n'
                        'network) case "$*" in *label=com.docker.compose.network*) printf %%s %s ;; *) printf %%s %s ;; esac ;;\n'
                        'ps) printf %%s %s ;;\nesac\nexit %d\n'
                        % (linhas([r for r in redes if r[2]]), linhas(redes), shlex.quote("\n".join(usadas)), rc))
        fake.chmod(0o755)
        patcher = mock.patch.dict(os.environ, {"PATH": tmp.name + os.pathsep + "/usr/bin:/bin"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_rede_do_compose_sem_container_nenhum_entra(self):
        # `parada_default` só tem container parado; `bridge`, `host` e `none` são do docker.
        self.docker([avulsa("bridge"), avulsa("host"), avulsa("none"), compose("a"), compose("parada"), compose("b")],
                    ["parada_default", "bridge,parada_default", ""])
        self.assertEqual(P.redes_vazias(), ["a_default", "b_default"])

    def test_rede_sem_o_rotulo_e_sem_container_nao_entra(self):
        # A criada à mão e usada como `external: true`: vazia, o docker a removeria sem recusar.
        self.docker([avulsa("bridge"), avulsa("externa"), compose("a")], [])
        self.assertEqual(P.redes_vazias(), ["a_default"])

    def test_rede_do_compose_com_name_proprio_nao_entra(self):
        # Como a `proxy_net` do pi01: o compose que a criou com `name:` pode declará-la `external` depois.
        self.docker([compose("traefik", "proxy_net", nome="proxy_net"),
                     compose("bjju-vision", "interna", nome="bjju-vision-prod-interna")], [])
        self.assertEqual(P.redes_vazias(), [])

    def test_toda_rede_com_container_nao_devolve_nada(self):
        self.docker([avulsa("bridge"), avulsa("host"), avulsa("none"), compose("a")], ["a_default"])
        self.assertEqual(P.redes_vazias(), [])

    def test_docker_que_falha_devolve_none(self):
        self.docker([compose("a")], [], rc=1)
        self.assertIsNone(P.redes_vazias())

    def test_sem_docker_nada(self):
        with mock.patch.object(P.shutil, "which", return_value=None):
            self.assertEqual(P.redes_vazias(), [])


class Arquivar(unittest.TestCase):
    """`## arquivar sem perguntar` mostra o que o `vault-arquivaveis` diz; a regra e o cruzamento com as PRs
    são testados em `vault/tests/test_vault_arquivaveis.py`."""

    def arquivar(self, doc, rc=0, net=True, projects=("p",)):
        with mock.patch.object(P, "run", return_value=(rc, doc if isinstance(doc, str) else json.dumps(doc))) as run:
            linhas = P.report_arquivar(set(projects), net)
        self.run_args = run.call_args.args[0]
        return linhas

    def test_task_arquivavel_vira_linha_com_fase_e_pr(self):
        doc = {"consultou": True, "motivo": "", "tasks": [
            {"projeto": "p", "id": "pronta", "fase": "Em homologação", "callout": "question",
             "estado": "pode-arquivar", "prs": [{"repo": "o/p", "numero": 7}]},
            {"projeto": "p", "id": "parou", "fase": "Bloqueada", "callout": "warning",
             "estado": "pode-arquivar", "prs": [{"repo": "o/a", "numero": 3}, {"repo": "o/b", "numero": 4}]}]}
        self.assertEqual(self.arquivar(doc), [
            "p `pronta` (Em homologação): PR #7 em o/p mergeada, nenhuma aberta, nenhum `- [ ]`",
            "p `parou` (Bloqueada): PR #3 em o/a, #4 em o/b mergeada, nenhuma aberta, nenhum `- [ ]`"])
        self.assertEqual(self.run_args, ["vault-arquivaveis", "p"])

    def test_gh_que_falhou_tira_a_task_e_diz_por_que(self):
        doc = {"consultou": True, "motivo": "", "tasks": [
            {"projeto": "p", "id": "pronta", "fase": "Em homologação", "callout": "question",
             "estado": "gh-falhou", "repos": ["o/p"]}]}
        (linha,) = self.arquivar(doc)
        self.assertIn("não consultei", linha)
        self.assertIn("não arquive", linha)

    def test_sem_task_arquivavel_diz_nada(self):
        self.assertEqual(self.arquivar({"consultou": True, "motivo": "", "tasks": []}), ["nada"])

    def test_sem_rede_passa_a_flag_e_diz_que_nao_consultou(self):
        doc = {"consultou": False, "motivo": "--sem-rede", "tasks": []}
        self.assertEqual(self.arquivar(doc, net=False), ["não consultei (--sem-rede)"])
        self.assertEqual(self.run_args, ["vault-arquivaveis", "--sem-rede", "p"])

    def test_motivo_do_executavel_vai_na_linha(self):
        doc = {"consultou": False, "motivo": "o vault-vinculos não respondeu", "tasks": []}
        self.assertEqual(self.arquivar(doc), ["não consultei (o vault-vinculos não respondeu)"])

    def test_executavel_ausente_ou_que_falha_diz_que_nao_consultou(self):
        for rc, out in ((1, ""), (0, "isto não é json")):
            with self.subTest(rc=rc):
                (linha,) = self.arquivar(out, rc=rc)
                self.assertIn("não consultei (o vault-arquivaveis não respondeu", linha)


class PlanHosts(Repo):
    """O host que fica atrás depois do push: o diff é `HEAD do host..HEAD local`."""

    def setUp(self):
        super().setUp()
        self.pre = git(self.work, "rev-parse", "HEAD")
        self.commit(self.work, "mexe no deny", "agents/permissions/deny.json")
        items, _ = self.plan(self.work)
        (self.push,) = self.pushes(items)
        patcher = mock.patch.object(P, "other_hosts", return_value=[["pi01", "pi01-local"]])
        patcher.start()
        self.addCleanup(patcher.stop)

    def fact(self, **kw):
        home = "/home/u"
        return {"alias": "pi01", "alvo": "pi01", "slug": "o/r", "path": home + "/dotfiles", "home": home,
                "behind": 0, "ahead": 0, "dirty": 0, "head": self.pre, "up": self.pre,
                "upname": "origin/main", **kw}

    def hosts(self, fact):
        return P.plan_hosts(True, ["o/r"], [fact], {"o/r": str(self.work)}, [self.push])

    def test_host_em_dia_ganha_pull_e_setup_que_dependem_do_push(self):
        items, fora = self.hosts(self.fact())
        self.assertEqual(fora, [])
        pull, setup = items
        self.assertIs(pull["dep"], self.push)
        self.assertIs(setup["dep"], pull)
        self.assertIn("agents/permissions/deny.json", setup["why"])

    def test_o_diff_vem_do_head_local_e_nao_do_upstream_do_host(self):
        # O `up` do host é o commit antigo: sem o HEAD local o diff sairia vazio.
        items, _ = self.hosts(self.fact(up=self.pre))
        self.assertEqual(len(items), 2)

    def test_host_que_segue_outra_branch_nao_ganha_previsao(self):
        self.assertEqual(self.hosts(self.fact(upname="origin/outra")), ([], []))

    def test_commit_do_host_desconhecido_no_clone_local_sai_do_plano(self):
        items, fora = self.hosts(self.fact(head="0" * 40, up="0" * 40))
        self.assertEqual(items, [])
        self.assertEqual(len(fora), 1)
        self.assertIn("não existe no clone local", fora[0])

    def test_host_com_head_fora_do_historico_do_push_sai_do_plano(self):
        git(self.work, "checkout", "-q", "-b", "lateral", self.pre)
        self.commit(self.work, "lateral")
        lateral = git(self.work, "rev-parse", "HEAD")
        git(self.work, "checkout", "-q", "main")
        items, fora = self.hosts(self.fact(head=lateral, up=lateral))
        self.assertEqual(items, [])
        self.assertEqual(len(fora), 1)


class Vinculos(unittest.TestCase):
    """Os vínculos vêm do `vault-vinculos` do repo, num HOME de fixture e sem freitask no PATH."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(os.path.realpath(tmp.name))
        bin_dir = self.home / "bin"
        bin_dir.mkdir()
        (bin_dir / "vault-vinculos").symlink_to(VAULT_VINCULOS)
        path = [d for d in os.environ["PATH"].split(os.pathsep) if not os.access(os.path.join(d, "freitask"), os.X_OK)]
        patcher = mock.patch.dict(os.environ, {
            **GIT_ENV, "HOME": str(self.home), "VAULT_HOSTNAME": "notebook",
            "GIT_CEILING_DIRECTORIES": str(self.home), "PATH": os.pathsep.join([str(bin_dir)] + path)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.vault = self.home / "ObsidianVault"
        (self.vault / "projects" / "workflow-ia" / "tasks").mkdir(parents=True)

    def repo(self, name, contract):
        root = self.home / "dev" / name
        subprocess.run(["git", "init", "-q", "-b", "main", str(root)], check=True)
        (root / "docs" / "agents").mkdir(parents=True)
        (root / "docs" / "agents" / "domain.md").write_text(contract + "\n")
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "inicial")
        return root

    def test_contrato_que_cita_so_a_pasta_do_projeto_o_alimenta(self):
        # O ~/dev/freitask.nvim de 20/10 cita projects/workflow-ia/ e nenhum tasks/.
        root = self.repo("freitask.nvim", "O porquê mora em `~/ObsidianVault/projects/workflow-ia/`.")
        self.assertEqual(P.contract_projects(str(root)), {"workflow-ia"})

    def test_worktree_responde_pelo_clone_principal(self):
        root = self.repo("r", "projects/workflow-ia/tasks")
        wt = self.home / "wt"
        git(root, "worktree", "add", "-q", "-b", "wt", str(wt))
        self.assertEqual(P.main_clone(str(wt)), str(root))
        self.assertEqual(P.contract_projects(str(wt)), {"workflow-ia"})

    def test_outras_maquinas_com_os_aliases_em_ordem(self):
        hosts = self.vault / "hosts"
        hosts.mkdir()
        (hosts / "notebook-de-casa.md").write_text("# NoteBook — esta máquina\n")
        (hosts / "servidor.md").write_text("# srv01 — servidor\n")
        self.assertEqual(P.other_hosts(), [["srv01", "srv01-local"]])

    def sem_vault_vinculos(self):
        return os.pathsep.join(d for d in os.environ["PATH"].split(os.pathsep)
                               if not os.access(os.path.join(d, "vault-vinculos"), os.X_OK))

    def vault_vinculos_quebrado(self):
        quebrado = self.home / "quebrado"
        quebrado.mkdir(exist_ok=True)
        (quebrado / "vault-vinculos").write_text("#!/bin/sh\necho lixo\nexit 2\n")
        (quebrado / "vault-vinculos").chmod(0o755)
        return os.pathsep.join([str(quebrado), os.environ["PATH"]])

    def test_sem_resposta_do_vault_vinculos_as_secoes_dizem_que_ele_falta(self):
        self.assertEqual(P.sem_vinculos("x"), [])
        for path in (self.sem_vault_vinculos(), self.vault_vinculos_quebrado()):
            with self.subTest(path=path), mock.patch.dict(os.environ, {"PATH": path}):
                self.assertIn("o vault-vinculos não respondeu", P.report_hosts(["o/r"], True)[0])
                self.assertIn("o vault-vinculos não respondeu", P.report_registro(set())[0])

    def test_sem_resposta_do_vault_vinculos_o_plano_diz_que_nao_sabe_as_outras_maquinas(self):
        with mock.patch.dict(os.environ, {"PATH": self.vault_vinculos_quebrado()}):
            _, fora = P.plan_hosts(True, ["o/r"], [], {})
        self.assertEqual(fora, [P.falta_vinculos("quais são as outras máquinas")])

    def plano_de_um_worktree(self, path):
        """A seção `## plano` rodada de um worktree de um clone com origin, com este PATH."""
        origin = self.home / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
        root = self.repo("r", "projects/workflow-ia/tasks")
        git(root, "remote", "add", "origin", str(origin))
        git(root, "push", "-q", "-u", "origin", "main")
        git(root, "remote", "set-head", "origin", "main")
        wt = self.home / "wt"
        git(root, "worktree", "add", "-q", "-b", "feat", str(wt))
        out = subprocess.run([sys.executable, "-I", str(SCRIPT), "--sem-rede", "--plano"], cwd=wt,
                             env={**os.environ, "PATH": path, "XDG_RUNTIME_DIR": str(self.home)},
                             capture_output=True, text=True, check=True).stdout
        return out.split("## plano", 1)[1]

    def test_sem_vault_vinculos_no_path_nao_ha_plano(self):
        # Sem o clone principal, o worktree passaria por principal e o plano mandaria remover o principal.
        plano = self.plano_de_um_worktree(self.sem_vault_vinculos())
        self.assertIn("o vault-vinculos não respondeu", plano)
        self.assertNotIn("worktree remove", plano)

    def test_vault_vinculos_que_falha_tambem_suspende_o_plano(self):
        plano = self.plano_de_um_worktree(self.vault_vinculos_quebrado())
        self.assertIn("o vault-vinculos não respondeu", plano)
        self.assertNotIn("worktree remove", plano)

    def test_com_vault_vinculos_o_plano_segue(self):
        self.assertNotIn("o vault-vinculos não respondeu", self.plano_de_um_worktree(os.environ["PATH"]))


if __name__ == "__main__":
    unittest.main()
