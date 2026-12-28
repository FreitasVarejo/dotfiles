"""O miolo das travas fora do Claude Code (`agents/comum/travas.py`): "pergunta" e "barra" saem distintas, com o
motivo da trava, para cada harness decidir o que fazer com a pergunta. O que o adaptador do OpenCode faz por
cima é de `test_opencode_travas.py`.

Contra um `travas.json` falso e contra as travas de verdade, com vault e runtime temporários."""

import importlib.machinery
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
PKG = Path(__file__).resolve().parents[1]


def load_miolo():
    loader = importlib.machinery.SourceFileLoader("travas_comum", str(PKG / "comum" / "travas.py"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("travas_comum", loader))
    loader.exec_module(module)
    return module


miolo = load_miolo()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="comum-travas-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)


class PerguntaEBarra(Base):
    """`dispatch` contra um `travas.json` falso: uma trava por resposta, na ordem dada."""

    def spec(self, event, *outputs):
        hooks = []
        for n, out in enumerate(outputs):
            path = self.tmp / ("hook%d.sh" % n)
            path.write_text("#!/bin/sh\ncat >/dev/null; echo '%s'\n" % json.dumps(out))
            path.chmod(0o755)
            hooks.append({"type": "command", "command": "'%s'" % path, "timeout": 5})
        return {event: [{"hooks": hooks}]}

    def antes(self, *outputs):
        spec = self.spec("PreToolUse", *outputs)
        return miolo.dispatch("PreToolUse", "s", [("Bash", {"command": "x"}, str(self.tmp))], spec)

    @staticmethod
    def decisao(decision, reason):
        return {"hookSpecificOutput": {"permissionDecision": decision, "permissionDecisionReason": reason}}

    def test_deny_sai_como_barra_e_ask_como_pergunta_so_com_o_motivo_da_trava(self):
        self.assertEqual(self.antes(self.decisao("deny", "não")), {"barra": "não"})
        self.assertEqual(self.antes(self.decisao("ask", "pode?")), {"pergunta": "pode?"})

    def test_quem_barra_vence_quem_pergunta_na_ordem_que_vier(self):
        ask, deny = self.decisao("ask", "pode?"), self.decisao("deny", "não")
        self.assertEqual(self.antes(ask, deny), {"barra": "não"})
        self.assertEqual(self.antes(deny, ask), {"barra": "não"})

    def test_varias_perguntas_juntam_os_motivos_sem_repetir(self):
        asks = [self.decisao("ask", reason) for reason in ("um", "dois", "um")]
        self.assertEqual(self.antes(*asks), {"pergunta": "um\n\ndois"})

    def test_o_stop_que_bloqueia_sai_como_bloqueia_e_sem_resposta_sai_vazio(self):
        spec = self.spec("Stop", {"decision": "block", "reason": "falta isto"})
        self.assertEqual(miolo.dispatch("Stop", "s", [(None, {}, str(self.tmp))], spec), {"bloqueia": "falta isto"})
        self.assertEqual(self.antes({}), {})


class TravaQueFalha(Base):
    """A que falha não barra, não pergunta e não leva junto a que vem depois."""

    NEGA = {"hookSpecificOutput": {"permissionDecision": "deny", "permissionDecisionReason": "não"}}

    def hook(self, nome, corpo, timeout=20):
        path = self.tmp / nome
        path.write_text("#!/bin/sh\ncat >/dev/null\n" + corpo + "\n")
        path.chmod(0o755)
        return {"type": "command", "command": "'%s'" % path, "timeout": timeout}

    def despacha(self, *grupos):
        return miolo.dispatch("PreToolUse", "s", [("Bash", {"command": "x"}, str(self.tmp))],
                              {"PreToolUse": list(grupos)})

    def test_cada_falha_passa_e_a_trava_seguinte_ainda_barra(self):
        falhas = {
            "lixo": self.hook("lixo", "echo '{não é json'"),
            "lista": self.hook("lista", "echo '[1]'"),
            "forma": self.hook("forma", 'echo \'{"hookSpecificOutput": "deny"}\''),
            "saida-2": self.hook("saida2", "echo '%s'; exit 2" % json.dumps(self.NEGA)),
            "sumiu": {"type": "command", "command": "'%s/nao-existe'" % self.tmp},
            "tempo-torto": dict(self.hook("torto", "true"), timeout="muito"),
        }
        boa = {"hooks": [self.hook("boa", "echo '%s'" % json.dumps(self.NEGA))]}
        for nome, falha in falhas.items():
            with self.subTest(nome):
                self.assertEqual(self.despacha({"hooks": [falha]}), {})
                self.assertEqual(self.despacha({"hooks": [falha]}, boa), {"barra": "não"})
        for matcher in ("(", 3):
            with self.subTest(matcher=matcher):
                self.assertEqual(self.despacha({"matcher": matcher, "hooks": boa["hooks"]}), {})
                self.assertEqual(self.despacha({"matcher": matcher, "hooks": boa["hooks"]}, boa), {"barra": "não"})
        self.assertEqual(self.despacha({"hooks": 3}, boa), {"barra": "não"})
        self.assertEqual(miolo.dispatch("PreToolUse", "s", [("Bash", {}, str(self.tmp))], {"PreToolUse": 3}), {})

    def test_o_tempo_estourado_mata_o_grupo_e_nao_espera_o_filho(self):
        marca = self.tmp / "sobreviveu"
        lenta = self.hook("lenta", "(sleep 4; touch '%s') &\nsleep 30" % marca, timeout=1)
        inicio = time.monotonic()
        self.assertEqual(self.despacha({"hooks": [lenta]}), {})
        self.assertLess(time.monotonic() - inicio, 4)
        time.sleep(4.5)
        self.assertFalse(marca.exists())


class TravasDeVerdade(Base):
    def setUp(self):
        super().setUp()
        self.vault = self.tmp / "vault"
        (self.vault / "projects" / "p" / "tasks").mkdir(parents=True)
        (self.vault / "projects" / "p" / "tasks" / "x.md").write_text("task\n")
        patcher = mock.patch.dict(os.environ, {"TRAVAS_VAULT": str(self.vault), "XDG_RUNTIME_DIR": str(self.tmp)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def bash(self, command):
        return miolo.dispatch("PreToolUse", "ses_comum", [("Bash", {"command": command}, str(self.tmp))])

    def test_o_miolo_usa_as_travas_do_repo(self):
        self.assertEqual(miolo.TRAVAS_DIR, str((PKG / "travas").resolve()))

    def test_chave_de_api_pergunta_e_mv_de_task_barra(self):
        asked = self.bash("cat ~/.config/claude/a-api-key")
        self.assertEqual(list(asked), ["pergunta"])
        self.assertIn("~/.config/claude/a-api-key", asked["pergunta"])
        self.assertNotIn("OpenCode", asked["pergunta"])  # o que cada harness diz além do motivo é dele
        denied = self.bash("mv %s/projects/p/tasks/x.md /tmp/y.md" % self.vault)
        self.assertEqual(list(denied), ["barra"])
        self.assertIn("freitask archive", denied["barra"])
        self.assertEqual(self.bash("ls"), {})


if __name__ == "__main__":
    unittest.main()
