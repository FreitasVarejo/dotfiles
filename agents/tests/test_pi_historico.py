"""A extensão agents/pi/extensions/historico/ num `pi` falso, no Node: o que ela grava e a tela da busca, com o
`Input` e as teclas do pi instalado. A leitura, a ordem e o filtro da lista são de `comum/historico.ts`, que
`test_opencode_claude_ui.py` cobre."""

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
EXT = PKG / "pi" / "extensions" / "historico" / "index.ts"
NODE = shutil.which("node")

FALSO = """
import { registerHooks } from "node:module"
const alvo = %s
registerHooks({ resolve: (nome, ctx, proximo) => alvo[nome] ? { url: alvo[nome], shortCircuit: true } : proximo(nome, ctx) })
const { readFileSync, existsSync } = await import("node:fs")
const tui = await import("@earendil-works/pi-tui")
const { KeybindingsManager } = await import("%s/dist/core/keybindings.js")
const teclas = new KeybindingsManager({})
tui.setKeybindings(teclas)
const m = await import("%s")
const ganchos = {}, comandos = {}, eventos = {}
m.default({ on: (n, f) => (ganchos[n] = f), registerCommand: (n, o) => (comandos[n] = o),
  events: { on: (n, f) => (eventos[n] = f) } })
const tema = { fg: (cor, t) => t }
const tela = { componente: null, texto: null, pronto: null }
const ctx = { mode: "tui", cwd: "/proj", sessionManager: { getSessionId: () => "sessao-1" }, ui: {
  custom: (f) => new Promise((resolve) => { tela.componente = f({}, tema, teclas, resolve); tela.componente.focused = true }),
  setEditorText: (t) => (tela.texto = t),
} }
const gravado = () => existsSync(process.env.PI_CODING_AGENT_DIR + "/historico.jsonl")
  ? readFileSync(process.env.PI_CODING_AGENT_DIR + "/historico.jsonl", "utf8").trim().split("\\n").map(JSON.parse) : []
const envia = (text, source = "interactive") => ganchos.input({ text, source }, ctx)
const abre = async () => { const fim = eventos["historico:buscar"](ctx); while (!tela.componente) await new Promise((r) => setTimeout(r, 5)); return { fim } }
const limpa = (l) => l.replace(/\\x1b\\[[0-9;]*m|\\x1b_pi:c\\x07/g, "").trimEnd()
const ve = (largura = 60) => tela.componente.render(largura).map(limpa)
const tecla = (...t) => t.forEach((k) => tela.componente.handleInput(k))
const ENTER = "\\r", ESC = "\\x1b", BAIXO = "\\x1b[B", CIMA = "\\x1b[A", CTRL_R = "\\x12"
"""


@unittest.skipUnless(NODE and pi_instalado.modulos(), "node ou o pi instalado não encontrado")
class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pi-historico-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def roda(self, corpo):
        mods = pi_instalado.modulos()
        alvo = {"@earendil-works/pi-tui": (mods["tui"] / "dist" / "index.js").as_uri(),
                "@earendil-works/pi-coding-agent": (mods["agente"] / "dist" / "config.js").as_uri()}
        script = FALSO % (json.dumps(alvo), mods["agente"].as_uri(), EXT.as_uri()) + corpo
        done = subprocess.run([NODE, "--no-warnings", "--input-type=module", "-e", script], capture_output=True,
                              text=True, timeout=60, env={"PI_CODING_AGENT_DIR": str(self.tmp), "HOME": str(self.tmp),
                                                          "TZ": "UTC"})
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def semeia(self, *textos):
        linhas = [{"display": t, "pastedContents": {}, "timestamp": 1_000_000_000_000 + i * 60_000}
                  for i, t in enumerate(textos)]
        (self.tmp / "historico.jsonl").write_text("".join(json.dumps(l) + "\n" for l in linhas))


class Grava(Base):
    def test_o_que_se_digita_e_os_comandos_de_shell_com_projeto_e_sessao(self):
        out = self.roda("""
await envia("primeiro prompt")
await envia("/skill:verificar agora")
await envia("do rpc", "rpc")
await envia("de uma extensão", "extension")
await envia("   ")
await ganchos.user_bash({ command: "ls", excludeFromContext: false }, ctx)
await ganchos.user_bash({ command: "pwd", excludeFromContext: true }, ctx)
console.log(JSON.stringify(gravado()))""")
        self.assertEqual([r["display"] for r in out], ["primeiro prompt", "/verificar agora", "!ls", "!!pwd"])
        self.assertEqual((out[0]["project"], out[0]["sessionId"]), ("/proj", "sessao-1"))
        self.assertGreater(out[0]["timestamp"], 0)

    def test_disco_que_nao_grava_nao_derruba_o_envio(self):
        (self.tmp / "historico.jsonl").mkdir()
        self.assertEqual(self.roda('await envia("oi"); console.log(JSON.stringify("seguiu"))'), "seguiu")


class Busca(Base):
    def test_a_lista_vai_do_mais_novo_ao_mais_antigo_com_data_e_o_enter_poe_no_prompt(self):
        self.semeia("corrige o teste", "abre a task", "linha um\nlinha dois")
        out = self.roda("""
const { fim } = await abre()
const antes = ve()
tecla(BAIXO, ENTER)
await fim
console.log(JSON.stringify([antes, tela.texto]))""")
        linhas = out[0]
        self.assertIn("Histórico", linhas[0])
        self.assertEqual([l[2:].split("  ")[0] for l in linhas[2:]], ["linha um", "abre a task", "corrige o teste"])
        self.assertTrue(linhas[2].startswith("→ "))
        self.assertIn("09/09/2001 01:48 · 2 linhas", linhas[2])
        self.assertEqual(out[1], "abre a task")

    def test_digitar_filtra_por_palavras_e_ctrl_r_anda_para_o_mais_antigo(self):
        self.semeia("teste do vim", "outra coisa", "vim sem teste", "rodapé")
        out = self.roda("""
const { fim } = await abre()
tecla("v", "i", "m", " ", "t", "e")
const filtrada = ve()
tecla(CTRL_R, CTRL_R, CTRL_R, ENTER)
await fim
console.log(JSON.stringify([filtrada, tela.texto]))""")
        self.assertEqual(len(out[0]), 4)
        self.assertEqual(out[1], "teste do vim")

    def test_esc_volta_sem_mexer_no_prompt_e_sem_nada_o_enter_tambem(self):
        self.semeia("algo")
        out = self.roda("""
let v = await abre(); tecla(ESC); await v.fim
const depoisDoEsc = tela.texto
tela.componente = null
v = await abre(); tecla("z", "z", "z")
const vazia = ve()
tecla(ENTER); await v.fim
console.log(JSON.stringify([depoisDoEsc, vazia.at(-1), tela.texto]))""")
        self.assertEqual(out, [None, "  nada encontrado", None])

    def test_sem_historico_nenhum_a_busca_diz_isso(self):
        out = self.roda("""
const { fim } = await abre()
const vazia = ve()
tecla(ESC); await fim
console.log(JSON.stringify(vazia.at(-1)))""")
        self.assertEqual(out, "  nada no histórico")

    def test_cada_linha_cabe_na_largura_e_a_marcada_fica_a_vista(self):
        self.semeia(*["prompt bem comprido número %d %s" % (i, "palavra " * 20) for i in range(30)])
        out = self.roda("""
const { fim } = await abre()
for (let i = 0; i < 25; i++) tecla(BAIXO)
const linhas = ve(40)
const larguras = [20, 40, 80].flatMap((l) => tela.componente.render(l).map((x) => tui.visibleWidth(x) <= l))
tecla(ESC); await fim
console.log(JSON.stringify([linhas, larguras.every(Boolean)]))""")
        linhas = out[0][2:]
        self.assertEqual(len(linhas), 10)
        self.assertEqual(len([l for l in linhas if l.startswith("→ ")]), 1)
        self.assertTrue(out[1])

    def test_o_comando_historico_abre_a_mesma_busca_e_fora_da_tela_nao_abre(self):
        self.semeia("algo")
        out = self.roda("""
await comandos.historico.handler("", { ...ctx, mode: "rpc" })
const emRpc = tela.componente
const fim = comandos.historico.handler("", ctx)
while (!tela.componente) await new Promise((r) => setTimeout(r, 5))
tecla(ENTER); await fim
console.log(JSON.stringify([emRpc, tela.texto]))""")
        self.assertEqual(out, [None, "algo"])


if __name__ == "__main__":
    unittest.main()
