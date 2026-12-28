"""As teclas combinadas do pi: agents/pi/keybindings.json lido pelo pi instalado, com os bytes que o tmux do dono
entrega (extended-keys off), e a extensão agents/pi/extensions/teclas/ num `pi` falso, no Node."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
import pi_instalado

PKG = Path(__file__).resolve().parents[1]
TECLAS = PKG / "pi" / "keybindings.json"
EXT = PKG / "pi" / "extensions" / "teclas" / "index.ts"
NODE = shutil.which("node")

# tecla → os bytes dela num terminal sem o protocolo estendido, como o tmux os repassa.
BYTES = {"alt+enter": "\x1b\r", "ctrl+q": "\x11", "shift+left": "\x1b[1;2D", "shift+right": "\x1b[1;2C",
         "alt+p": "\x1bp", "ctrl+j": "\n", "shift+up": "\x1b[1;2A", "shift+down": "\x1b[1;2B", "shift+tab": "\x1b[Z"}


def node(script):
    done = subprocess.run([NODE, "--no-warnings", "--input-type=module", "-e", script], capture_output=True,
                          text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@unittest.skipUnless(NODE and pi_instalado.modulos(), "node ou o pi instalado não encontrado")
class NoPiInstalado(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = Path(tempfile.mkdtemp(prefix="pi-teclas-"))
        cls.addClassCleanup(shutil.rmtree, tmp, ignore_errors=True)
        shutil.copy(TECLAS, tmp / "keybindings.json")
        mods = pi_instalado.modulos()
        cls.declaradas = json.loads(TECLAS.read_text())
        cls.out = node("""
const tui = await import("%s/dist/index.js")
const { KeybindingsManager, KEYBINDINGS } = await import("%s/dist/core/keybindings.js")
const kb = KeybindingsManager.create(%s)
const bytes = %s
const acoes = Object.keys(KEYBINDINGS)
console.log(JSON.stringify({ acoes, faz: Object.fromEntries(Object.entries(bytes).map(([tecla, data]) =>
  [tecla, acoes.filter((a) => kb.matches(data, a))])) }))""" % (mods["tui"].as_uri(), mods["agente"].as_uri(),
                                                          json.dumps(str(tmp)), json.dumps(BYTES)))

    def faz(self, tecla):
        return set(self.out["faz"][tecla])

    def test_cada_acao_declarada_existe_no_pi_instalado(self):
        self.assertEqual(set(self.declaradas) - set(self.out["acoes"]), set())

    def test_alt_enter_quebra_a_linha_e_ctrl_q_poe_na_fila(self):
        self.assertIn("tui.input.newLine", self.faz("alt+enter"))
        self.assertNotIn("app.message.followUp", self.faz("alt+enter"))
        self.assertIn("tui.input.newLine", self.faz("ctrl+j"))
        self.assertIn("app.message.followUp", self.faz("ctrl+q"))

    def test_shift_setas_giram_os_modelos_e_alt_p_escolhe(self):
        self.assertIn("app.model.cycleForward", self.faz("shift+right"))
        self.assertIn("app.model.cycleBackward", self.faz("shift+left"))
        self.assertIn("app.model.select", self.faz("alt+p"))

    def test_shift_tab_fica_livre(self):
        # `app.session.toggleNamedFilter` e afins só valem dentro das telas deles, não no prompt.
        self.assertNotIn("app.thinking.cycle", self.faz("shift+tab"))

    def test_shift_cima_e_baixo_nao_colidem_com_acao_do_pi(self):
        self.assertEqual((self.faz("shift+up"), self.faz("shift+down")), (set(), set()))


@unittest.skipUnless(NODE and pi_instalado.modulos(), "node ou o pi instalado não encontrado")
class Extensao(unittest.TestCase):
    def test_shift_cima_e_baixo_andam_um_nivel_e_param_nas_pontas(self):
        # O que o pi entrega a uma extensão que importa `@earendil-works/pi-ai` (dist/core/extensions/loader.js).
        ia = pi_instalado.modulos()["agente"] / "dist" / "core" / "extensions" / "pi-ai-extension-view.js"
        out = node("""
import { registerHooks } from "node:module"
registerHooks({ resolve: (nome, ctx, proximo) => nome === "@earendil-works/pi-ai"
  ? { url: "%s", shortCircuit: true } : proximo(nome, ctx) })
const m = await import("%s")
let nivel = "medium"
const atalhos = {}, trocas = [], avisos = []
m.default({ registerShortcut: (k, o) => (atalhos[k] = o.handler), getThinkingLevel: () => nivel,
  setThinkingLevel: (n) => { nivel = n; trocas.push(n) } })
const ctx = (model) => ({ model, ui: { notify: (t) => avisos.push(t) } })
const pensa = ctx({ reasoning: true })
for (const t of ["up", "up", "up", "down", "down", "down", "down", "down", "down"]) atalhos["shift+" + t](pensa)
const antes = trocas.length
atalhos["shift+up"](ctx({ reasoning: false }))
atalhos["shift+up"](ctx(undefined))
console.log(JSON.stringify([trocas, avisos, trocas.length - antes]))""" % (ia.as_uri(), EXT.as_uri()))
        self.assertEqual(out[0], ["high", "medium", "low", "minimal", "off"])
        self.assertEqual(out[1], ["pensamento no máximo: high"] * 2 + ["pensamento no mínimo: off"] * 2
                         + ["este modelo não tem níveis de pensamento"])
        self.assertEqual(out[2], 0)


if __name__ == "__main__":
    unittest.main()
