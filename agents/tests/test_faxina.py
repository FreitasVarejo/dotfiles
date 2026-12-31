"""Testes do `agents/skills/fechar/scripts/faxina`: worktrees já mergeadas e redes vazias do compose.

Usa repos git temporários, `vault-vinculos` real em um HOME de fixture, um `docker` falso no PATH e
`XDG_STATE_HOME` / `XDG_RUNTIME_DIR` temporários — nunca toca o repo real, o docker real nem o estado do usuário."""

import datetime
import fcntl
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "fechar" / "scripts" / "faxina"
VAULT_VINCULOS = Path(__file__).resolve().parents[2] / "vault" / ".local" / "bin" / "vault-vinculos"
GIT_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
}


def load():
    loader = importlib.machinery.SourceFileLoader("faxina", str(SCRIPT))
    spec = importlib.util.spec_from_loader("faxina", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


F = load()


def git(cwd, *args, env=None):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True,
                          env=env).stdout.strip()


def iso(offset_s):
    dt = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=offset_s)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.123456789Z")


class Ambiente(unittest.TestCase):
    """HOME de fixture com `vault-vinculos` real, um clone com origin bare, `docker` falso e pastas temporárias."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        self.home = self.tmp / "home"
        self.state = self.tmp / "state"
        self.runtime = self.tmp / "runtime"
        self.bin = self.tmp / "bin"
        for d in (self.home / "dev", self.home / "ObsidianVault" / "projects", self.state, self.runtime, self.bin):
            d.mkdir(parents=True)
        (self.bin / "vault-vinculos").symlink_to(VAULT_VINCULOS)
        self.docker_state = self.tmp / "docker-state.json"
        self.set_docker()
        base_path = [d for d in os.environ["PATH"].split(os.pathsep)
                     if not os.access(os.path.join(d, "freitask"), os.X_OK)
                     and not os.access(os.path.join(d, "vault-vinculos"), os.X_OK)]
        self.env = {
            **os.environ, **GIT_ENV,
            "HOME": str(self.home),
            "XDG_STATE_HOME": str(self.state),
            "XDG_RUNTIME_DIR": str(self.runtime),
            "VAULT_HOSTNAME": "notebook",
            "GIT_CEILING_DIRECTORIES": str(self.tmp),
            "PATH": os.pathsep.join([str(self.bin)] + base_path),
        }
        patcher = mock.patch.dict(os.environ, self.env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.origin = self.tmp / "origin.git"
        self.work = self.home / "dev" / "app"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True)
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.work)], check=True, capture_output=True)
        self.commit(self.work, "inicial", quando=self.antiga())
        git(self.work, "push", "-q", "-u", "origin", "main")
        git(self.work, "remote", "set-head", "origin", "main")

    def antiga(self, horas=30):
        return int(time.time()) - horas * 3600

    def set_docker(self, containers=(), redes=(), usadas=(), created=None, ps_rc=0, ls_rc=0, inspect_rc=0,
                   rm_rc=0, rm_err="", drop_on_second_ls=False):
        """Instala um `docker` falso no PATH guiado por `self.docker_state`."""
        data = {
            "containers": [str(c) for c in containers],
            "redes": [list(r) for r in redes],
            "usadas": list(usadas),
            "created": dict(created or {}),
            "ps_rc": ps_rc, "ls_rc": ls_rc, "inspect_rc": inspect_rc,
            "rm_rc": rm_rc, "rm_err": rm_err,
            "drop_on_second_ls": drop_on_second_ls,
            "ls_calls": 0, "removed": [],
        }
        self.docker_state.write_text(json.dumps(data))
        fake = self.bin / "docker"
        fake.write_text(f"""#!{sys.executable} -I
import json, sys
p = {str(self.docker_state)!r}
d = json.loads(open(p).read())
args = sys.argv[1:]
if args[:1] == ["ps"]:
    if "--all" in args:
        if d["ls_rc"]:
            sys.exit(d["ls_rc"])
        print("\\n".join(d["usadas"]))
        sys.exit(0)
    if d["ps_rc"]:
        sys.exit(d["ps_rc"])
    print("\\n".join(d["containers"]))
    sys.exit(0)
if args[:2] == ["network", "ls"]:
    if d["ls_rc"]:
        sys.exit(d["ls_rc"])
    d["ls_calls"] += 1
    if d["drop_on_second_ls"] and d["ls_calls"] >= 2:
        d["usadas"].append(d["redes"][0][0])
    open(p, "w").write(json.dumps(d))
    filt = any("label=com.docker.compose.network" in a for a in args)
    for r in d["redes"]:
        if not filt or r[2]:
            print("\\t".join(r))
    sys.exit(0)
if args[:2] == ["network", "inspect"]:
    if d["inspect_rc"]:
        sys.exit(d["inspect_rc"])
    nome = args[-1]
    val = d["created"].get(nome)
    if val is None:
        sys.exit(1)
    print(json.dumps(val))
    sys.exit(0)
if args[:2] == ["network", "rm"]:
    if d["rm_rc"]:
        sys.stderr.write(d["rm_err"] or "network in use\\n")
        sys.exit(d["rm_rc"])
    d["removed"].append(args[-1])
    open(p, "w").write(json.dumps(d))
    sys.exit(0)
sys.exit(1)
""")
        fake.chmod(0o755)

    def docker_removed(self):
        return json.loads(self.docker_state.read_text())["removed"]

    def commit(self, root, subject, path=None, quando=None):
        path = path or subject.replace(" ", "-") + ".txt"
        target = Path(root) / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(subject + "\n")
        git(root, "add", "-A")
        env = None if quando is None else {**os.environ, "GIT_AUTHOR_DATE": "%d +0000" % quando,
                                           "GIT_COMMITTER_DATE": "%d +0000" % quando}
        git(root, "commit", "-q", "-m", subject, env=env)

    def envelhece_reflog(self, wt, quando):
        log = Path(git(wt, "rev-parse", "--path-format=absolute", "--git-path", "logs/HEAD"))
        if log.exists():
            text = re.sub(r"> \d+ ([+-]\d{4})\t", "> %d \\1\t" % quando, log.read_text())
            log.write_text(text)

    def worktree(self, branch, merge=True, antiga=True, ignore=(), push_upstream=True):
        path = self.tmp / ("wt-" + branch)
        git(self.work, "worktree", "add", "-q", "-b", branch, str(path))
        quando = self.antiga() if antiga else None
        if ignore:
            (path / ".gitignore").write_text("\n".join(ignore) + "\n")
            git(path, "add", "-A")
            env = None if quando is None else {**os.environ, "GIT_AUTHOR_DATE": "%d +0000" % quando,
                                               "GIT_COMMITTER_DATE": "%d +0000" % quando}
            git(path, "commit", "-q", "-m", "ignora " + branch, env=env)
        else:
            self.commit(path, "da " + branch, quando=quando)
        if antiga:
            self.envelhece_reflog(path, quando)
        if merge:
            if push_upstream:
                git(path, "push", "-q", "-u", "origin", branch)
            git(self.work, "merge", "-q", "--ff-only", branch)
            git(self.work, "push", "-q")
        return path

    def run_cli(self, *args, cwd=None, env=None):
        return subprocess.run([sys.executable, "-I", str(SCRIPT), *args], cwd=cwd or self.tmp,
                              env=env or os.environ, capture_output=True, text=True)

    def log_file(self):
        return self.state / "faxina" / "faxina.log"


class WorktreeRemocaoELog(Ambiente):
    def test_remove_worktree_antiga_com_recriaveis_grava_log_e_desfazer_restaura(self):
        wt = self.worktree("pronta", ignore=["node_modules/", "dist/", "__pycache__/"])
        sha = git(wt, "rev-parse", "HEAD")
        for p in ("node_modules/a", "dist/b", "__pycache__/c.pyc"):
            (wt / p).parent.mkdir(parents=True, exist_ok=True)
            (wt / p).write_text("cache\n")

        res = self.run_cli("--sem-rede")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(wt.exists())
        self.assertEqual(git(self.work, "branch", "--list", "pronta"), "")
        self.assertIn("removi:", res.stdout)
        self.assertIn("worktree %s [pronta]" % wt, res.stdout)
        self.assertIn("ficou: nada", res.stdout)

        log = self.log_file().read_text().strip().splitlines()
        self.assertEqual(len(log), 1)
        partes = log[0].split("\t")
        self.assertEqual(len(partes), 4)
        self.assertIn(sha, partes[2])
        self.assertTrue(partes[3].startswith("desfazer: git -C "))
        desfazer = partes[3].removeprefix("desfazer: ")
        self.assertIn("worktree add -b pronta", desfazer)
        self.assertIn(sha, desfazer)

        # O comando de desfazer do log realmente devolve a worktree e a branch no mesmo SHA.
        subprocess.run(["bash", "-c", desfazer], check=True, env=os.environ, capture_output=True)
        self.assertTrue(wt.exists())
        self.assertEqual(git(wt, "rev-parse", "HEAD"), sha)
        self.assertEqual(git(wt, "rev-parse", "--abbrev-ref", "HEAD"), "pronta")

    def test_help_mostra_regras(self):
        res = self.run_cli("--help")
        self.assertEqual(res.returncode, 0)
        self.assertIn("--ensaio", res.stdout)
        self.assertIn("24 h", res.stdout)
        self.assertIn("node_modules", res.stdout)

    def test_branch_solta_fora_de_worktree_nunca_sai(self):
        wt = self.worktree("solta")
        git(self.work, "worktree", "remove", str(wt))
        res = self.run_cli("--sem-rede")
        self.assertEqual(res.returncode, 0)
        self.assertEqual(git(self.work, "branch", "--list", "solta").strip(), "solta")
        self.assertIn("removi: nada", res.stdout)

    def test_clone_principal_nunca_sai(self):
        res = self.run_cli("--sem-rede", "--repo", str(self.work))
        self.assertEqual(res.returncode, 0)
        self.assertTrue(self.work.exists())
        self.assertIn("removi: nada", res.stdout)


class CondicoesQueSeguram(Ambiente):
    def assert_ficou(self, wt, branch, *trechos, extra_args=()):
        res = self.run_cli("--sem-rede", *extra_args)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(wt.exists(), res.stdout)
        self.assertIn(branch, git(self.work, "branch", "--list", branch))
        self.assertIn("removi: nada", res.stdout)
        for t in trechos:
            self.assertIn(t, res.stdout)
        self.assertEqual(self.log_file().read_text() if self.log_file().exists() else "", "")

    def test_nao_mergeada_nao_sai(self):
        wt = self.worktree("aberta", merge=False)
        res = self.run_cli("--sem-rede")
        self.assertEqual(res.returncode, 0)
        self.assertTrue(wt.exists())
        self.assertIn("removi: nada", res.stdout)

    def test_sem_commit_proprio_nao_sai(self):
        wt = self.tmp / "wt-recem"
        git(self.work, "worktree", "add", "-q", "-b", "recem", str(wt))
        self.envelhece_reflog(wt, self.antiga())
        res = self.run_cli("--sem-rede")
        self.assertEqual(res.returncode, 0)
        self.assertTrue(wt.exists())
        self.assertIn("removi: nada", res.stdout)

    def test_trancada_fica(self):
        wt = self.worktree("trancada")
        git(self.work, "worktree", "lock", str(wt))
        self.assert_ficou(wt, "trancada", "trancada")

    def test_suja_com_modificado_ou_novo_fica(self):
        wt = self.worktree("suja")
        (wt / "inicial.txt").write_text("editado\n")
        self.assert_ficou(wt, "suja", "sujo ou novo")
        git(wt, "checkout", "-q", "--", "inicial.txt")
        (wt / "novo.txt").write_text("novo\n")
        self.assert_ficou(wt, "suja", "sujo ou novo")

    def test_branch_d_que_recusaria_fica(self):
        # Sub-branch mergeada no origin/main sem o principal ter dado fast-forward e sem upstream.
        wt = self.worktree("sem-ff", merge=False)
        git(wt, "push", "-q", "origin", "sem-ff:main")
        git(self.work, "fetch", "-q")
        self.assert_ficou(wt, "sem-ff", "branch -d")

    def test_arquivo_ignorado_avulso_e_pasta_fora_do_conjunto_ficam(self):
        wt = self.worktree("ign", ignore=[".env", "out/"])
        (wt / ".env").write_text("S=1\n")
        self.assert_ficou(wt, "ign", ".env", "pendencias --plano")
        (wt / ".env").unlink()
        (wt / "out").mkdir()
        (wt / "out" / "f").write_text("x\n")
        self.assert_ficou(wt, "ign", "out/", "pendencias --plano")

    def test_pasta_recriavel_com_rastreado_segura_ignorado_dentro(self):
        wt = self.tmp / "wt-rast"
        git(self.work, "worktree", "add", "-q", "-b", "rast", str(wt))
        quando = self.antiga()
        (wt / ".gitignore").write_text("*.o\n")
        (wt / "dist").mkdir()
        (wt / "dist" / ".gitkeep").write_text("")
        self.commit(wt, "dist rastreada", path="dist/.gitkeep", quando=quando)
        self.envelhece_reflog(wt, quando)
        git(wt, "push", "-q", "-u", "origin", "rast")
        git(self.work, "merge", "-q", "--ff-only", "rast")
        git(self.work, "push", "-q")
        (wt / "dist" / "a.o").write_text("x\n")
        self.assert_ficou(wt, "rast", "dist/a.o")

    def test_recente_pelo_commit_fica(self):
        wt = self.worktree("nova", antiga=False)
        self.assert_ficou(wt, "nova", "recente", "24 h")

    def test_commit_antigo_mas_reflog_recente_fica(self):
        wt = self.worktree("reflog-novo", antiga=True)
        # Move o HEAD agora (reflog de agora), mesmo o commit sendo antigo.
        git(wt, "checkout", "-q", "--detach")
        git(wt, "checkout", "-q", "reflog-novo")
        self.assert_ficou(wt, "reflog-novo", "recente", "24 h")

    def test_processo_com_cwd_na_worktree_fica(self):
        wt = self.worktree("ocupada")
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], cwd=wt)
        self.addCleanup(lambda: (proc.terminate(), proc.wait()))
        self.assert_ficou(wt, "ocupada", "processo com o cwd nela")

    def test_container_compose_rodando_dela_fica(self):
        wt = self.worktree("com-docker")
        self.set_docker(containers=[wt / "servicos"])
        self.assert_ficou(wt, "com-docker", "container rodando")

    def test_docker_que_nao_responde_segura_a_worktree(self):
        wt = self.worktree("docker-mudo")
        self.set_docker(ps_rc=1)
        self.assert_ficou(wt, "docker-mudo", "docker não respondeu")

    def test_sem_docker_instalado_a_condicao_nao_se_aplica(self):
        wt = self.worktree("sem-docker")
        buf = io.StringIO()
        with mock.patch.object(F.P.shutil, "which", return_value=None), redirect_stdout(buf):
            rc = F.main(["--sem-rede"])
        self.assertEqual(rc, 0)
        self.assertFalse(wt.exists(), buf.getvalue())

    def test_leitura_que_falha_segura_a_worktree(self):
        wt = self.worktree("falha")
        buf = io.StringIO()
        with mock.patch.object(F.P, "ignorados", return_value=None), redirect_stdout(buf):
            rc = F.main(["--sem-rede"])
        self.assertEqual(rc, 0)
        self.assertTrue(wt.exists())
        self.assertIn("não consegui ler o que o git ignora", buf.getvalue())


class SessaoECwd(Ambiente):
    def test_chamada_sem_sessao_e_sem_repo_nao_trata_cwd_como_worktree_da_sessao(self):
        # Worktree recente: rodar de dentro dela sem --sessao/--repo não a trata como da sessão.
        wt_nova = self.worktree("cwd-nova", antiga=False)
        res = self.run_cli("--sem-rede", cwd=wt_nova)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(wt_nova.exists())
        self.assertIn("recente", res.stdout)

        # Worktree antiga (>24h): rodar de dentro dela sem --sessao/--repo ainda vê o processo com cwd nela.
        wt_antiga = self.worktree("cwd-antiga", antiga=True)
        res = self.run_cli("--sem-rede", cwd=wt_antiga)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(wt_antiga.exists())
        self.assertIn("processo com o cwd nela", res.stdout)

    def test_repo_dispensa_idade_e_processo_e_sai_por_ultimo(self):
        # `aaa` é desta sessão (recente e cwd da própria faxina); `zzz` é antiga de outra sessão.
        wt_sessao = self.worktree("aaa", antiga=False)
        wt_outra = self.worktree("zzz", antiga=True)
        res = self.run_cli("--sem-rede", "--repo", str(wt_sessao), cwd=wt_sessao)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(wt_sessao.exists())
        self.assertFalse(wt_outra.exists())
        log = self.log_file().read_text().strip().splitlines()
        self.assertEqual(len(log), 2)
        self.assertIn("[zzz]", log[0])
        self.assertIn("[aaa]", log[1])

    def test_sessao_pela_lista_da_trava_dispensa_idade_e_processo(self):
        wt = self.worktree("da-trava", antiga=False)
        travas = self.runtime / "claude-travas"
        travas.mkdir(parents=True)
        (travas / "verif-s123-1").write_text("%s\n# toques v2\n" % wt)
        res = self.run_cli("--sem-rede", "--sessao", "s123", cwd=wt)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(wt.exists())
        self.assertIn("[da-trava]", res.stdout)


class AlcanceEFetch(Ambiente):
    def test_fetch_enxerga_merge_remoto_e_falha_do_fetch_segue_com_refs_locais(self):
        wt = self.worktree("remota", merge=False)
        git(wt, "push", "-q", "-u", "origin", "remota")
        # Outro clone faz o merge no origin; o clone principal local ainda não fez fetch.
        outro = self.tmp / "outro"
        subprocess.run(["git", "clone", "-q", str(self.origin), str(outro)], check=True, capture_output=True)
        git(outro, "merge", "-q", "--ff-only", "origin/remota")
        git(outro, "push", "-q")

        res = self.run_cli()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(wt.exists())

        # Agora quebra o origin: o fetch falha, avisa em `ficou`, mas ainda remove o que já era sabido mergeado.
        git(self.work, "merge", "-q", "--ff-only", "origin/main")
        wt2 = self.worktree("ja-sabida")
        git(self.work, "remote", "set-url", "origin", str(self.tmp / "inexistente.git"))
        res = self.run_cli()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("`git fetch` falhou", res.stdout)
        self.assertFalse(wt2.exists())

    def test_sem_vault_vinculos_sai_diferente_de_zero(self):
        (self.bin / "vault-vinculos").unlink()
        res = self.run_cli("--sem-rede")
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("vault-vinculos", res.stdout)


class TravaERecusa(Ambiente):
    def test_outra_faxina_rodando_espera_e_sai_zero_sem_mexer(self):
        wt = self.worktree("espera")
        lock_path = self.state / "faxina" / "lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        # Um subprocesso real segura a trava no mesmo arquivo.
        segura = subprocess.Popen(
            [sys.executable, "-c",
             "import fcntl, sys, time; fh = open(sys.argv[1], 'a'); fcntl.flock(fh, fcntl.LOCK_EX); "
             "print('ok', flush=True); time.sleep(30)", str(lock_path)],
            stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (segura.terminate(), segura.wait(), segura.stdout.close()))
        self.assertEqual(segura.stdout.readline().strip(), "ok")

        buf = io.StringIO()
        with mock.patch.object(F, "ESPERA_S", 0.3), redirect_stdout(buf):
            rc = F.main(["--sem-rede"])
        self.assertEqual(rc, 0)
        self.assertIn("outra faxina está rodando", buf.getvalue())
        self.assertTrue(wt.exists())
        self.assertFalse(self.log_file().exists())

    def test_espera_a_outra_faxina_soltar_a_trava_e_segue(self):
        wt = self.worktree("depois")
        lock_path = self.state / "faxina" / "lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        segura = subprocess.Popen(
            [sys.executable, "-c",
             "import fcntl, sys, time; fh = open(sys.argv[1], 'a'); fcntl.flock(fh, fcntl.LOCK_EX); "
             "print('ok', flush=True); time.sleep(0.3)", str(lock_path)],
            stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (segura.wait(), segura.stdout.close()))
        self.assertEqual(segura.stdout.readline().strip(), "ok")

        buf = io.StringIO()
        with mock.patch.object(F, "ESPERA_S", 5), redirect_stdout(buf):
            rc = F.main(["--sem-rede"])
        self.assertEqual(rc, 0)
        self.assertFalse(wt.exists())
        self.assertIn("[depois]", buf.getvalue())

    def test_recusa_do_git_nao_e_contornada_e_vira_linha_de_ficou(self):
        wt = self.worktree("recusada")
        buf = io.StringIO()
        with mock.patch.object(F, "tentar", return_value="fatal: recusa simulada"), redirect_stdout(buf):
            rc = F.main(["--sem-rede"])
        self.assertEqual(rc, 0)
        self.assertTrue(wt.exists())
        self.assertIn("o git recusou: fatal: recusa simulada", buf.getvalue())
        self.assertEqual(self.log_file().read_text(), "")

    def test_recusa_so_no_branch_d_registra_worktree_e_avisa_da_branch(self):
        wt = self.worktree("so-wt")
        real_tentar = F.tentar

        def so_recusa_branch(args):
            if "branch" in args and "-d" in args:
                return "error: not fully merged"
            return real_tentar(args)

        buf = io.StringIO()
        with mock.patch.object(F, "tentar", side_effect=so_recusa_branch), redirect_stdout(buf):
            rc = F.main(["--sem-rede"])
        self.assertEqual(rc, 0)
        self.assertFalse(wt.exists())
        self.assertIn("(a branch ficou)", buf.getvalue())
        self.assertIn("o `branch -d` recusou: error: not fully merged", buf.getvalue())
        self.assertIn("worktree add ", self.log_file().read_text())
        self.assertNotIn("worktree add -b ", self.log_file().read_text())


class Ensaio(Ambiente):
    def test_ensaio_nao_remove_nao_pega_trava_e_nao_escreve_log(self):
        wt = self.worktree("fica-no-ensaio")
        self.set_docker(redes=[("p_default", "p", "default")], created={"p_default": iso(-7200)})
        # Mesmo com a trava ocupada, o --ensaio não espera nem falha.
        lock_path = self.state / "faxina" / "lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        segura = subprocess.Popen(
            [sys.executable, "-c",
             "import fcntl, sys, time; fh = open(sys.argv[1], 'a'); fcntl.flock(fh, fcntl.LOCK_EX); "
             "print('ok', flush=True); time.sleep(30)", str(lock_path)],
            stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (segura.terminate(), segura.wait(), segura.stdout.close()))
        self.assertEqual(segura.stdout.readline().strip(), "ok")

        res = self.run_cli("--ensaio", "--sem-rede")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("removeria:", res.stdout)
        self.assertIn("worktree %s [fica-no-ensaio]" % wt, res.stdout)
        self.assertIn("rede p_default", res.stdout)
        self.assertTrue(wt.exists())
        self.assertIn("fica-no-ensaio", git(self.work, "branch", "--list", "fica-no-ensaio"))
        self.assertEqual(self.docker_removed(), [])
        self.assertFalse(self.log_file().exists())


class Redes(Ambiente):
    def test_remove_rede_antiga_vazia_e_segura_nova_e_com_container(self):
        self.set_docker(
            redes=[
                ("velha_default", "velha", "default"),
                ("nova_default", "nova", "default"),
                ("parada_default", "parada", "default"),
                ("proxy_net", "traefik", "proxy_net"),
                ("externa", "", ""),
            ],
            usadas=["parada_default"],
            created={"velha_default": iso(-7200), "nova_default": iso(-600)},
        )
        res = self.run_cli("--sem-rede")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.docker_removed(), ["velha_default"])
        self.assertIn("rede velha_default", res.stdout)
        self.assertIn("compose up", res.stdout)
        self.assertIn("rede nova_default — criada há menos de 1 h", res.stdout)
        log = self.log_file().read_text()
        self.assertIn("rede velha_default\t-\tdesfazer: o `compose up`", log)

    def test_rede_que_deixa_de_estar_vazia_na_reconferencia_fica(self):
        self.set_docker(
            redes=[("corre_default", "corre", "default")],
            created={"corre_default": iso(-7200)},
            drop_on_second_ls=True,
        )
        res = self.run_cli("--sem-rede")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.docker_removed(), [])
        self.assertIn("deixou de estar vazia", res.stdout)

    def test_recusa_do_docker_no_network_rm_vira_ficou(self):
        self.set_docker(
            redes=[("presa_default", "presa", "default")],
            created={"presa_default": iso(-7200)},
            rm_rc=1, rm_err="Error: network has active endpoints",
        )
        res = self.run_cli("--sem-rede")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("o docker recusou: Error: network has active endpoints", res.stdout)
        self.assertEqual(self.log_file().read_text(), "")

    def test_docker_mudo_relata_que_nao_consultou_redes(self):
        self.set_docker(ls_rc=1)
        res = self.run_cli("--sem-rede")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("redes — não consultei (o docker não respondeu)", res.stdout)


if __name__ == "__main__":
    unittest.main()
