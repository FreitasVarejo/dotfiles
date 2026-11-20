"""O `setup.sh` da raiz só roda do `~/dotfiles`: de um worktree ou de outro clone
ele recusa antes de tocar em qualquer coisa. HOME é sempre um diretório temporário."""

import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


class SetupDaRaiz(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="setup-raiz-"))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        bin_dir = self.home / "bin"
        bin_dir.mkdir()
        stow = bin_dir / "stow"
        stow.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        stow.chmod(stow.stat().st_mode | stat.S_IXUSR)
        self.env = {**os.environ, "HOME": str(self.home), "PATH": "%s:%s" % (bin_dir, os.environ["PATH"])}

    def copy_to(self, where):
        """Só o setup.sh e o lib/: sem pacotes, o loop não tem o que aplicar."""
        (where / "lib").mkdir(parents=True)
        shutil.copy(REPO / "setup.sh", where / "setup.sh")
        shutil.copy(REPO / "lib" / "common.sh", where / "lib" / "common.sh")

    def run_setup(self, where):
        return subprocess.run(["bash", str(where / "setup.sh")], env=self.env, capture_output=True, text=True)

    def test_recusa_de_outro_clone_e_nao_cria_nada_no_home(self):
        clone = self.home / "outro" / "dotfiles"
        self.copy_to(clone)
        out = self.run_setup(clone)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("só roda de", out.stdout + out.stderr)
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), ["bin", "outro"])

    def test_recusa_de_pasta_com_outro_nome(self):
        clone = self.home / "dotfiles-conector"
        self.copy_to(clone)
        self.assertNotEqual(self.run_setup(clone).returncode, 0)

    def test_roda_de_home_dotfiles(self):
        self.copy_to(self.home / "dotfiles")
        out = self.run_setup(self.home / "dotfiles")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_roda_por_link_que_resolve_para_home_dotfiles(self):
        self.copy_to(self.home / "real")
        (self.home / "dotfiles").symlink_to(self.home / "real")
        out = self.run_setup(self.home / "dotfiles")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)


if __name__ == "__main__":
    unittest.main()
