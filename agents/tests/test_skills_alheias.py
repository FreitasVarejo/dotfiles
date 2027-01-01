"""O check.sh do pacote acusa skill em ~/.claude/skills que é symlink para fora do repo
(de um clone, por exemplo): a regra é cópia vendorada com metadata.upstream. É aviso,
nunca falha. O que aponta para agents/skills/, o synced/, o que começa com ponto e o
diretório real ficam de fora.

O HOME é temporário e o PATH não tem `claude`, `opencode`, `pi` nem `agy`: nada do $HOME real entra
na conta, e o check só lê."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
PKG = Path(__file__).resolve().parents[1]


class SkillsAlheias(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="skills-alheias-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home = self.tmp / "home"
        self.skills = self.home / ".claude" / "skills"
        self.skills.mkdir(parents=True)

    def check(self):
        dirs = [d for d in os.environ["PATH"].split(":") if d and not os.path.exists(os.path.join(d, "claude"))
                and not os.path.exists(os.path.join(d, "pi"))
                and not os.path.exists(os.path.join(d, "opencode"))
                and not os.path.exists(os.path.join(d, "agy"))]
        env = {k: v for k, v in os.environ.items()
               if k not in ("XDG_CONFIG_HOME", "OPENCODE_CONFIG_DIR", "GEMINI_DIR")}
        env.update(HOME=str(self.home), PATH=":".join(dirs), AGENTS_MACHINE="wsl-trabalho")
        return subprocess.run(["bash", str(PKG / "hooks" / "check.sh")], capture_output=True, text=True, env=env)

    def test_link_para_fora_do_repo_e_acusado_com_o_alvo_e_o_conserto(self):
        clone = self.tmp / "clone" / "skill-alheia"
        clone.mkdir(parents=True)
        (self.skills / "skill-alheia").symlink_to(clone)
        out = self.check()
        self.assertIn("skill 'skill-alheia' em ~/.claude/skills é symlink para fora do repo", out.stdout)
        self.assertIn(str(clone), out.stdout)
        self.assertIn("Vendorar em agents/skills/ com metadata.upstream", out.stdout)

    def test_link_pendurado_para_fora_tambem_e_acusado(self):
        (self.skills / "sumiu").symlink_to(self.tmp / "nao-existe")
        self.assertIn("skill 'sumiu' em ~/.claude/skills é symlink para fora do repo", self.check().stdout)

    def test_link_para_dentro_de_agents_skills_nao_e_acusado(self):
        (self.skills / "domain-modeling").symlink_to(PKG / "skills" / "domain-modeling")
        self.assertNotIn("symlink para fora do repo", self.check().stdout)

    def test_synced_ponto_e_diretorio_real_ficam_de_fora(self):
        alvo = self.tmp / "alvo"
        alvo.mkdir()
        (self.skills / "synced").symlink_to(alvo)
        (self.skills / ".trash").symlink_to(alvo)
        (self.skills / "real").mkdir()
        self.assertNotIn("symlink para fora do repo", self.check().stdout)

    def test_o_aviso_nao_deixa_o_check_vermelho_por_si(self):
        (self.skills / "skill-alheia").symlink_to(self.tmp)
        sem = self.check()
        for skill in (PKG / "skills").iterdir():
            (self.skills / skill.name).symlink_to(skill)
        com = self.check()
        self.assertEqual(com.returncode, 0, com.stdout)
        self.assertIn("symlink para fora do repo", com.stdout)
        self.assertEqual(sem.returncode, 1)  # sem as skills do pacote, é o outro check que cai


if __name__ == "__main__":
    unittest.main()
