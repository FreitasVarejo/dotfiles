"""Testes do contrato que o `vault/.local/bin/vault-lint` lê nos repos, num HOME de fixture.

O lint chama o `vault-vinculos` pelo nome no PATH, então cada teste põe o
executável deste repo, e só ele, num diretório do PATH. Nada do que está
instalado em ~/.local/bin entra."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

BIN = Path(__file__).resolve().parents[1] / ".local" / "bin"
GIT = {
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t",
}


class LintContrato(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.fix = Path(os.path.realpath(tmp.name))
        self.home = self.fix / "home"
        (self.home / "ObsidianVault").mkdir(parents=True)
        self.dev = self.home / "dev"
        self.bin = self.fix / "bin"
        self.bin.mkdir()
        (self.bin / "vault-vinculos").symlink_to(BIN / "vault-vinculos")
        # Sem freitask: o do dono apontaria para o HOME de fixture.
        self.env = {
            **os.environ,
            **GIT,
            "HOME": str(self.home),
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "GIT_CEILING_DIRECTORIES": str(self.fix),
        }

    def git(self, cwd, *args):
        subprocess.run(["git", *args], cwd=cwd, env=self.env, check=True, capture_output=True)

    def repo(self, nome, **arquivos):
        raiz = self.dev / nome
        self.git(self.fix, "init", "-q", "-b", "main", str(raiz))
        for rel, texto in arquivos.items():
            self.escreve(raiz / rel, texto)
        self.git(raiz, "add", "-A")
        self.git(raiz, "commit", "-q", "--allow-empty", "-m", "inicial")
        return raiz

    def escreve(self, caminho, texto):
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(texto)

    def lint(self):
        p = subprocess.run(
            [str(BIN / "vault-lint"), "--json"], env=self.env, capture_output=True, text=True
        )
        achados = json.loads(p.stdout)["findings"] if p.stdout else []
        return p.returncode, achados, p.stderr

    def mortos(self, achados):
        return {(a["file"], a["detail"], a["worktrees"]) for a in achados if a["check"] == "caminho-morto"}

    def test_claude_local_da_raiz_acusa_caminho_morto(self):
        self.repo("empresa", **{"AGENTS.md": "regras do time\n"})
        self.escreve(self.dev / "empresa" / "CLAUDE.local.md", "o vault: `~/nao/existe`\n")
        rc, achados, _ = self.lint()
        self.assertEqual(rc, 1)
        self.assertEqual(
            self.mortos(achados), {("~/dev/empresa/CLAUDE.local.md", "~/nao/existe", 1)}
        )

    def test_repo_so_com_claude_local_e_varrido(self):
        self.repo("so-local", **{"README.md": "x\n"})
        self.escreve(self.dev / "so-local" / "CLAUDE.local.md", "`~/nao/existe`\n")
        rc, achados, _ = self.lint()
        self.assertEqual(rc, 1)
        self.assertEqual(
            self.mortos(achados), {("~/dev/so-local/CLAUDE.local.md", "~/nao/existe", 1)}
        )

    def test_claude_local_com_caminho_vivo_nao_acusa(self):
        self.repo("empresa", **{"AGENTS.md": "regras do time\n"})
        self.escreve(self.dev / "empresa" / "CLAUDE.local.md", "o vault: `~/ObsidianVault`\n")
        rc, achados, _ = self.lint()
        self.assertEqual((rc, achados), (0, []))

    def test_claude_local_aninhado_nao_e_contrato(self):
        self.repo("monorepo", **{"AGENTS.md": "x\n", "apps/web/CLAUDE.local.md": "`~/nao/existe`\n"})
        rc, achados, _ = self.lint()
        self.assertEqual((rc, achados), (0, []))

    def test_worktree_nao_le_claude_local_e_segue_lendo_o_resto(self):
        raiz = self.repo("empresa", **{"AGENTS.md": "o time: `~/morto/do-time`\n"})
        self.escreve(raiz / "CLAUDE.local.md", "o meu: `~/morto/meu`\n")
        self.git(raiz, "worktree", "add", "-q", "-b", "wt", str(self.dev / "empresa-wt"))
        rc, achados, _ = self.lint()
        self.assertEqual(rc, 1)
        self.assertEqual(
            self.mortos(achados),
            {
                ("~/dev/empresa/AGENTS.md", "~/morto/do-time", 2),
                ("~/dev/empresa/CLAUDE.local.md", "~/morto/meu", 1),
            },
        )

    def test_vault_vinculos_sem_contrato_para_o_lint(self):
        (self.bin / "vault-vinculos").unlink()
        stub = self.bin / "vault-vinculos"
        stub.write_text('#!/bin/bash\n[[ "$1" == repos ]] && exit 0\nexit 2\n')
        stub.chmod(0o755)
        rc, achados, erro = self.lint()
        self.assertEqual(rc, 2)
        self.assertIn("contrato", erro)


if __name__ == "__main__":
    unittest.main()
