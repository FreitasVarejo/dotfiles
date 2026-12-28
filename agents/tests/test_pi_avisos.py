"""A extensão agents/pi/extensions/avisos/ num `pi` falso, no Node: a hora da última resposta e a faixa do que o
Stop cobra, com as travas de verdade num repo, vault e runtime temporários (o ambiente do teste do `claude-ui`).
A hora e a faixa em si são de `comum/`, que `test_opencode_claude_ui.py` cobre."""

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
import pi_instalado
from test_opencode_claude_ui import NODE, SESSAO, Ambiente

PKG = Path(__file__).resolve().parents[1]
EXT = PKG / "pi" / "extensions" / "avisos" / "index.ts"

FALSO = """
import { registerHooks } from "node:module"
registerHooks({ resolve: (nome, ctx, proximo) => nome === "@earendil-works/pi-tui"
  ? { url: "%s", shortCircuit: true } : proximo(nome, ctx) })
const tui = await import("@earendil-works/pi-tui")
const m = await import("%s")
const ganchos = {}
m.default({ on: (n, f) => (ganchos[n] = f) })
let widget = null, lugar = null, desenhos = 0
const ramo = []
const resposta = (hora) => ({ type: "message", timestamp: "2026-11-18T" + hora + ":00.000Z", message: { role: "assistant" } })
const ctx = { mode: "tui", sessionManager: { getSessionId: () => "%s", getBranch: () => ramo },
  ui: { setWidget: (k, f, o) => { lugar = [k, o.placement]; widget = f({ requestRender: () => desenhos++ }, { fg: (cor, t) => cor + "|" + t }) } } }
const ve = (largura = 200) => widget.render(largura).map((l) => l.trimEnd())
const ate = async (cond) => { for (let i = 0; i < 1500 && !cond(); i++) await new Promise((r) => setTimeout(r, 10)); return cond() }
const fim = () => ganchos.session_shutdown({}, ctx)
"""


@unittest.skipUnless(pi_instalado.modulos(), "o pi instalado não encontrado")
class Avisos(Ambiente):
    def roda(self, corpo, ext=EXT):
        tui = (pi_instalado.modulos()["tui"] / "dist" / "index.js").as_uri()
        script = FALSO % (tui, ext.as_uri(), SESSAO) + corpo
        done = subprocess.run([NODE, "--no-warnings", "--input-type=module", "-e", script], capture_output=True,
                              text=True, env={**self.env, "TZ": "UTC"}, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_sessao_nova_sem_nada_pendente_nao_mostra_nada(self):
        out = self.roda("""
ganchos.session_start({}, ctx)
await new Promise((r) => setTimeout(r, 1000))
console.log(JSON.stringify([lugar, ve()])); fim()""")
        self.assertEqual(out, [["avisos", "aboveEditor"], []])

    def test_a_hora_da_ultima_resposta_some_enquanto_o_agente_responde(self):
        out = self.roda("""
ramo.push(resposta("09:05"), { type: "message", message: { role: "user" } }, resposta("14:32"))
ganchos.session_start({}, ctx)
const parado = ve()
ganchos.agent_start({}, ctx)
const rodando = ve()
ramo.push(resposta("14:40"))
ganchos.agent_settled({}, ctx)
console.log(JSON.stringify([parado, rodando, ve()])); fim()""")
        self.assertEqual(out, [["dim|respondeu às 14:32"], [], ["dim|respondeu às 14:40"]])

    def test_a_faixa_vem_depois_da_hora_e_some_quando_o_carimbo_chega(self):
        self.edita("a.txt", "dois\n")
        carimba = [sys.executable, "-I", str(PKG / "travas" / "verificacao-no-stop"), "carimba", str(self.repo)]
        out = self.roda("""
const { execFileSync } = await import("node:child_process")
ramo.push(resposta("10:00"))
ganchos.session_start({}, ctx)
await ate(() => ve().length === 2)
const antes = ve()
ganchos.agent_start({}, ctx)
const rodando = ve()
ganchos.agent_settled({}, ctx)
execFileSync(%s, %s)
ganchos.tool_execution_end({}, ctx)
await ate(() => ve().length === 1)
console.log(JSON.stringify([antes, rodando, ve()])); fim()""" % (json.dumps(carimba[0]), json.dumps(carimba[1:])))
        cobra = "o Stop cobra: /verificar em %s (1 arquivo)" % self.repo
        self.assertEqual(out[0], ["dim|respondeu às 10:00", "warning|" + cobra])
        self.assertEqual(out[1], ["muted|" + cobra])
        self.assertEqual(out[2], ["dim|respondeu às 10:00"])

    def test_numa_tela_estreita_a_faixa_quebra_em_linhas_e_nada_se_perde(self):
        self.edita("a.txt", "dois\n")
        out = self.roda("""
ganchos.session_start({}, ctx)
await ate(() => ve().length > 0)
const linhas = ve(30)
console.log(JSON.stringify([linhas, linhas.every((l) => tui.visibleWidth(l) <= 30)])); fim()""")
        self.assertGreater(len(out[0]), 1)
        self.assertTrue(out[1])
        self.assertIn("(1arquivo)", "".join(out[0]).replace(" ", ""))

    def test_as_travas_que_somem_com_o_pi_aberto_nao_o_derrubam(self):
        copia = self.tmp / "agents"
        shutil.copytree(PKG / "comum", copia / "comum")
        shutil.copytree(EXT.parent, copia / "pi" / "extensions" / "avisos")
        out = self.roda("""
const { rmSync } = await import("node:fs")
rmSync(%s)
ganchos.session_start({}, ctx)
await new Promise((r) => setTimeout(r, 1000))
console.log(JSON.stringify(ve())); fim()""" % json.dumps(str(copia / "comum" / "pendentes.ts")),
                        ext=copia / "pi" / "extensions" / "avisos" / "index.ts")
        self.assertEqual(out, [])

    def test_fora_da_tela_nao_ha_widget_nem_consulta(self):
        # Travas de mentira ao lado de uma cópia do pacote, que anotam cada chamada.
        copia = self.tmp / "agents"
        shutil.copytree(PKG / "comum", copia / "comum")
        shutil.copytree(EXT.parent, copia / "pi" / "extensions" / "avisos")
        chamadas = self.tmp / "chamadas"
        (copia / "travas").mkdir()
        for nome in ("verificacao-no-stop", "doctor-no-stop"):
            (copia / "travas" / nome).write_text('#!/bin/sh\necho %s >>"%s"\n' % (nome, chamadas))
            (copia / "travas" / nome).chmod(0o755)
        corpo = """
ganchos.session_start({}, { ...ctx, mode: "%s" })
ganchos.agent_start({}, ctx); ganchos.turn_end({}, ctx); ganchos.tool_execution_end({}, ctx)
await new Promise((r) => setTimeout(r, 1500))
console.log(JSON.stringify([widget === null, desenhos > 0])); fim()"""
        ext = copia / "pi" / "extensions" / "avisos" / "index.ts"
        self.assertEqual(self.roda(corpo % "rpc", ext=ext), [True, False])
        self.assertFalse(chamadas.exists())
        # O controle: na tela, a mesma sequência chama as duas travas.
        self.assertEqual(self.roda(corpo % "tui", ext=ext), [False, True])
        self.assertEqual(sorted(set(chamadas.read_text().split())), ["doctor-no-stop", "verificacao-no-stop"])

if __name__ == "__main__":
    unittest.main()
