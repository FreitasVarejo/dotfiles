"""A extensão agents/pi/extensions/rodape/ num `pi` falso, no Node, rodando o `claude-statusline` de verdade."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
import pi_instalado

PKG = Path(__file__).resolve().parents[1]
EXT = PKG / "pi" / "extensions" / "rodape" / "index.ts"
NODE = shutil.which("node")

FALSO = """
import { registerHooks } from "node:module"
registerHooks({ resolve: (nome, ctx, proximo) => nome === "@earendil-works/pi-tui"
  ? { url: "%s", shortCircuit: true } : proximo(nome, ctx) })
const tui = await import("@earendil-works/pi-tui")
const m = await import("%s")
const ganchos = {}
let nivel = "medium", rodape = null, desenhos = 0
const status = new Map()
m.default({ on: (n, f) => (ganchos[n] = f), getThinkingLevel: () => nivel })
const resposta = (output, custo) => ({ type: "message", message: { role: "assistant", provider: "p", model: "m",
  usage: { input: 1000, output, cacheRead: 0, cacheWrite: 0, cost: { total: custo } } } })
const sessao = { entradas: [], modelo: { id: "m", name: "Modelo M", reasoning: true, contextWindow: 200000 },
  contexto: { tokens: 62400, contextWindow: 200000, percent: 31.2 } }
const ctx = { mode: "tui", get model() { return sessao.modelo }, getContextUsage: () => sessao.contexto,
  sessionManager: { getEntries: () => sessao.entradas, getBranch: () => sessao.entradas },
  ui: { setFooter: (f) => (rodape = f({ requestRender: () => desenhos++ }, {}, { getExtensionStatuses: () => status })) } }
const limpa = (l) => l.replace(/\\x1b\\[[0-9;]*m/g, "")
const ve = (largura = 100) => rodape.render(largura).map(limpa)
const espera = async (quantos) => { while (desenhos < quantos) await new Promise((r) => setTimeout(r, 10)) }
"""


@unittest.skipUnless(NODE and pi_instalado.modulos() and shutil.which("jq"), "node, o pi instalado ou o jq não encontrado")
class Rodape(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pi-rodape-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def roda(self, corpo, ext=EXT):
        mods = pi_instalado.modulos()
        script = FALSO % ((mods["tui"] / "dist" / "index.js").as_uri(), ext.as_uri()) + corpo
        done = subprocess.run([NODE, "--no-warnings", "--input-type=module", "-e", script], capture_output=True,
                              text=True, timeout=60, env={"HOME": str(self.tmp), "PATH": os.environ["PATH"]})
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_a_linha_do_statusline_com_custo_e_nivel_e_o_modo_embaixo(self):
        out = self.roda("""
sessao.entradas = [resposta(900, 0.3), resposta(2100, 0.12), { type: "usage", provider: "p", model: "m",
  usage: { input: 1, output: 1, cacheRead: 0, cacheWrite: 0, cost: { total: 0.001 } } }]
status.set("outra", "2 agentes"); status.set("vim-modo", "NORMAL")
await ganchos.session_start({}, ctx)
console.log(JSON.stringify(ve()))""")
        self.assertEqual(out, ["Modelo M · ctx 62.4k/200k 31% · out 2.1k · US$ 0,42 · medium", "NORMAL  2 agentes"])
        # Sem os limites da assinatura no JSON, o script não registra uso.
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_sessao_nova_sem_medida_e_modelo_que_nao_pensa(self):
        out = self.roda("""
sessao.modelo = { id: "n", contextWindow: 128000 }
sessao.contexto = { tokens: null, contextWindow: 128000, percent: null }
await ganchos.session_start({}, ctx)
console.log(JSON.stringify(ve()))""")
        self.assertEqual(out, ["n · ctx -/128k · US$ 0,00"])

    def test_os_eventos_atualizam_e_o_modo_muda_sem_rodar_o_script(self):
        out = self.roda("""
await ganchos.session_start({}, ctx)
status.set("vim-modo", "INSERT")
const antes = ve()
nivel = "high"
ganchos.thinking_level_select({}, ctx)
await espera(2)
sessao.entradas = [resposta(5, 1)]
ganchos.turn_end({}, ctx)
await espera(3)
console.log(JSON.stringify([antes, ve(), Object.keys(ganchos).sort()]))""")
        self.assertTrue(out[0][0].endswith("US$ 0,00 · medium"), out[0])
        self.assertEqual(out[0][1], "INSERT")
        self.assertTrue(out[1][0].endswith("out 5 · US$ 1,00 · high"), out[1])
        self.assertEqual(out[2], ["agent_settled", "message_end", "model_select", "session_compact", "session_start",
                                  "session_tree", "thinking_level_select", "turn_end"])

    def test_cada_linha_cabe_na_largura_e_fora_da_tela_nao_ha_rodape(self):
        out = self.roda("""
await ganchos.session_start({}, { ...ctx, mode: "rpc" })
const emRpc = rodape
status.set("vim-modo", "VISUAL LINE")
await ganchos.session_start({}, ctx)
console.log(JSON.stringify([emRpc, rodape.render(20).map((l) => tui.visibleWidth(l))]))""")
        self.assertEqual(out, [None, [20, 11]])

    def test_status_com_quebra_de_linha_nao_abre_linha_no_rodape(self):
        out = self.roda("""
status.set("vim-modo", "INSERT"); status.set("zz", "linha1\\nlinha2\\tfim  ")
await ganchos.session_start({}, ctx)
console.log(JSON.stringify(ve()))""")
        self.assertEqual(out[1:], ["INSERT  linha1 linha2 fim"])

    def test_sem_o_script_fica_o_modelo_com_custo_e_nivel(self):
        copia = self.tmp / "agents"
        for parte in ("pi/extensions/rodape", "pi/extensions/apelidos"):
            shutil.copytree(PKG / parte, copia / parte)
        out = self.roda("""
await ganchos.session_start({}, ctx)
console.log(JSON.stringify(ve()))""", ext=copia / "pi" / "extensions" / "rodape" / "index.ts")
        self.assertEqual(out, ["Modelo M · US$ 0,00 · medium"])


if __name__ == "__main__":
    unittest.main()
