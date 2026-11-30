"""O `permissions.ask` versionado em `agents/settings/claude.json`: push e PR pedem a
aprovação do dono, e nada no `allow` do repo as libera por cima."""

import json
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
SETTINGS = Path(__file__).resolve().parents[1] / "settings" / "claude.json"


class AskDePushEPr(unittest.TestCase):
    def setUp(self):
        self.perms = json.loads(SETTINGS.read_text(encoding="utf-8"))["permissions"]

    def test_push_e_pr_create_pedem_aprovacao(self):
        self.assertIn("Bash(git push*)", self.perms["ask"])
        self.assertIn("Bash(gh pr create*)", self.perms["ask"])

    def test_nenhum_allow_do_repo_libera_push_ou_pr(self):
        allow = self.perms.get("allow", [])
        self.assertFalse([a for a in allow if "git push" in a or "gh pr" in a or a in ("Bash(git *)", "Bash(gh *)")])


if __name__ == "__main__":
    unittest.main()
