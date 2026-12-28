"""A extensão `apelidos` do pi (agents/pi/extensions/apelidos/): `/nome` de skill e os nomes do Claude Code.

A lógica (`apelidos.ts`) roda no Node. Os ganchos rodam no `pi` de verdade, com as skills do repo, contra o
provedor falso de `pi_falso.py`."""

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
from pi_falso import PiFalso, textos

PKG = Path(__file__).resolve().parents[1]
MODULO = PKG / "pi" / "extensions" / "apelidos" / "apelidos.ts"
SKILLS = sorted(p.parent.name for p in (PKG / "skills").glob("*/SKILL.md"))
# A `description` dela tem `: ` sem aspas: o Claude Code aceita, o YAML do pi recusa e a skill não carrega.
# Corrigida a skill, o teste abaixo falha até ela sair daqui.
NAO_CARREGAM = {"research"}
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "node não encontrado: a lógica só se testa com ele")
class Logica(unittest.TestCase):
    def js(self, expr):
        script = 'import * as m from "%s"\nconsole.log(JSON.stringify(%s))' % (MODULO.as_uri(), expr)
        done = subprocess.run([NODE, "--no-warnings", "--input-type=module", "-e", script], capture_output=True,
                              text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_so_o_nome_de_uma_skill_vira_skill(self):
        commands = [{"name": "skill:verificar", "source": "skill"}, {"name": "skill:fechar", "source": "skill"},
                    {"name": "fechar", "source": "prompt"}]
        casos = {"/verificar": "/skill:verificar", "/verificar a b": "/skill:verificar a b",
                 "/verificar\nlinha um\nlinha dois": "/skill:verificar linha um\nlinha dois",
                 "/verificar ": "/skill:verificar",
                 # de um comando de verdade, desconhecido, no meio do texto, um caminho
                 "/fechar": None, "/nada": None, "rode /verificar": None, "/verificar/x": None}
        for texto, esperado in casos.items():
            with self.subTest(texto=texto):
                out = self.js("m.skillAlias(%s, %s) ?? null" % (json.dumps(texto), json.dumps(commands)))
                self.assertEqual(out, esperado)

    def test_o_uso_soma_por_modelo_o_que_o_session_do_pi_soma(self):
        u = lambda n, c: {"input": n, "output": 1, "cacheRead": 0, "cacheWrite": 0, "cost": {"total": c}}
        entries = [
            {"type": "message", "message": {"role": "user"}},
            {"type": "message", "message": {"role": "assistant", "provider": "p", "model": "m", "usage": u(1000, 0.5)}},
            {"type": "message", "message": {"role": "assistant", "provider": "p", "model": "m", "usage": u(500, 0.25)}},
            {"type": "message", "message": {"role": "toolResult", "usage": u(10, 0.01)}},
            {"type": "compaction", "usage": u(20, 0.02)},
            {"type": "usage", "provider": "p", "model": "outro", "usage": u(30, 0.03)},
        ]
        linhas = self.js("m.usageReport(%s)" % json.dumps(entries)).split("\n")
        self.assertEqual(linhas[0], "Uso desta sessão: US$ 0,8100")
        self.assertIn("entrada 1.560, saída 5", linhas[1])
        self.assertEqual([linha.split(":")[0].strip() for linha in linhas[2:]],
                         ["p/m", "ferramentas e resumos", "p/outro"])
        self.assertIn("US$ 0,7500; entrada 1.500", linhas[2])
        self.assertIn("nenhuma chamada", self.js("m.usageReport([])"))

    def test_o_contexto_diz_o_que_o_pi_sabe(self):
        casos = [("{ tokens: 12345, contextWindow: 200000 }", "12.345 de 200.000 tokens (6,2%)"),
                 ("{ tokens: null, contextWindow: 200000 }", "sem medida"), ("undefined", "não sabe a janela")]
        for usage, trecho in casos:
            self.assertIn(trecho, self.js("m.contextReport(%s)" % usage), usage)


class NoPi(PiFalso):
    extensoes = ("apelidos",)

    def setUp(self):
        super().setUp()
        self.grava(self.agent / "settings.json", json.dumps({"skills": [str(PKG / "skills")]}))

    def test_o_pi_acha_cada_skill_do_repo_e_os_quatro_comandos(self):
        resposta, _ = self.rpc().pede("get_commands")
        comandos = {c["name"]: c["source"] for c in resposta["data"]["commands"]}
        achadas = sorted(n[len("skill:"):] for n, s in comandos.items() if s == "skill")
        self.assertEqual(achadas, [s for s in SKILLS if s not in NAO_CARREGAM])
        for name in ("clear", "exit", "usage", "context"):
            self.assertEqual(comandos.get(name), "extension", name)

    def test_barra_nome_leva_o_texto_da_skill_ao_modelo(self):
        self.pi("-p", "--no-session", "/verificar ARGUMENTO-DO-DONO")
        usuario = textos(self.provedor.pedidos[0]["messages"], "user")
        self.assertIn('<skill name="verificar"', usuario)
        self.assertIn("</skill>\n\nARGUMENTO-DO-DONO", usuario)

    def avisa(self, rpc, comando):
        resposta, antes = rpc.pede("prompt", message=comando)
        self.assertTrue(resposta["success"], resposta)
        return "\n".join(l["message"] for l in antes if l.get("method") == "notify")

    def test_usage_e_context_respondem_sem_chamar_o_modelo(self):
        rpc = self.rpc()
        self.assertIn("nenhuma chamada", self.avisa(rpc, "/usage"))
        self.assertIn("Contexto:", self.avisa(rpc, "/context"))
        self.assertEqual(self.provedor.pedidos, [])
        rpc.pede("prompt", message="oi")
        for _ in iter(lambda: json.loads(rpc.proc.stdout.readline())["type"], "agent_end"):
            pass
        uso = self.avisa(rpc, "/usage")
        self.assertIn("falso/m", uso)
        self.assertIn("entrada 1.000, saída 200", uso)

    def test_clear_comeca_outra_sessao(self):
        rpc = self.rpc()
        antes = rpc.pede("get_state")[0]["data"]["sessionId"]
        self.avisa(rpc, "/clear")
        self.assertNotEqual(rpc.pede("get_state")[0]["data"]["sessionId"], antes)
        self.assertEqual(self.provedor.pedidos, [])

    def test_exit_encerra_o_pi_com_a_entrada_ainda_aberta(self):
        rpc = self.rpc()
        rpc.pede("get_state")
        rpc.manda("prompt", message="/exit")
        self.assertEqual(rpc.proc.wait(timeout=30), 0)

if __name__ == "__main__":
    unittest.main()
