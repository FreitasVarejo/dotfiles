"""Testes da `pull_freitask` do `vault/hooks/setup.sh` contra repos descartáveis.

O hook inteiro mexe em git config, timers e no vault, então o teste extrai só a
função do arquivo (do `pull_freitask() {` ao `}` da coluna 0) e a roda num bash
com o `lib/common.sh` carregado. O "origin" é um repo bare numa pasta temporária
e o clone é o que a função recebe; o freitask de verdade não entra."""

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
HOOK = RAIZ / "vault" / "hooks" / "setup.sh"
COMMON = RAIZ / "lib" / "common.sh"
ANSI = re.compile(r"\x1b\[[0-9;]*m")

GIT_ENV = {
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t",
}


def funcao_pull_freitask():
    linhas = HOOK.read_text().splitlines()
    ini = linhas.index("pull_freitask() {")
    fim = ini + linhas[ini:].index("}")
    return "\n".join(linhas[ini : fim + 1])


def git(cwd, *args):
    r = subprocess.run(
        ["git", *args], cwd=cwd, env={**os.environ, **GIT_ENV},
        capture_output=True, text=True, check=True,
    )
    return r.stdout.strip()


class PullFreitask(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.origin = base / "origin.git"
        self.clone = base / "clone"
        git(base, "init", "--bare", "-q", "-b", "main", str(self.origin))
        git(base, "clone", "-q", str(self.origin), str(self.clone))
        self.commita("um")
        git(self.clone, "push", "-q", "-u", "origin", "main")

    def commita(self, nome):
        (self.clone / nome).write_text(nome)
        git(self.clone, "add", nome)
        git(self.clone, "commit", "-q", "-m", nome)

    def roda(self):
        script = (
            f'. "{COMMON}"\n{funcao_pull_freitask()}\npull_freitask "{self.clone}"\n'
        )
        r = subprocess.run(
            ["bash", "-c", script], capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        return ANSI.sub("", r.stdout)

    def test_em_dia_mantem_a_linha_de_sempre(self):
        hash_ = git(self.clone, "rev-parse", "--short", "HEAD")
        saida = self.roda()
        self.assertIn(f"freitask em dia com o origin ({hash_})", saida)
        self.assertNotIn("[WARN]", saida)
        self.assertNotIn("à frente", saida)

    def test_a_frente_avisa_com_a_contagem(self):
        for nome in ("dois", "tres", "quatro"):
            self.commita(nome)
        hash_ = git(self.clone, "rev-parse", "--short", "HEAD")
        saida = self.roda()
        self.assertIn(f"[WARN] freitask: 3 commit(s) à frente do origin, ainda sem push ({hash_})", saida)
        self.assertIn(f'git -C "{self.clone}" log \'@{{u}}..\'', saida)
        self.assertNotIn("em dia", saida)

    def test_um_commit_a_frente_conta_um(self):
        self.commita("dois")
        self.assertIn("1 commit(s) à frente", self.roda())

    def test_traz_o_que_o_origin_tem_e_fica_em_dia(self):
        base = self.clone.parent
        outro = base / "outro"
        git(base, "clone", "-q", str(self.origin), str(outro))
        (outro / "novo").write_text("novo")
        git(outro, "add", "novo")
        git(outro, "commit", "-q", "-m", "novo")
        git(outro, "push", "-q")
        saida = self.roda()
        self.assertTrue((self.clone / "novo").exists())
        self.assertIn("freitask em dia com o origin", saida)


if __name__ == "__main__":
    unittest.main()
