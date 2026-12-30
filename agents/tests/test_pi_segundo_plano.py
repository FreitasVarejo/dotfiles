"""O `bash` em segundo plano do pi (agents/pi/extensions/segundo-plano/): a saída num arquivo, o aviso no fim, o
`kill_shell`, e nenhum processo sobrando quando quem lançou fecha ou morre.

`comandos.ts` roda no Node. A extensão roda no `pi` de verdade em modo RPC contra o provedor falso de `pi_falso.py`;
os processos se conferem no `/proc`, pelos pids que os próprios comandos gravam."""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
import test_pi_skills as skills
import test_pi_subagentes as subagentes
from pi_falso import PiFalso, Rpc, textos
from test_pi_travas import git

PKG = Path(__file__).resolve().parents[1]
EXTENSAO = PKG / "pi" / "extensions" / "segundo-plano"
NODE = shutil.which("node")

# Um comando que grava o pid dele e o de um neto que se solta com `setsid`, e não acaba sozinho.
PRESO = ("echo $$ > {pasta}/pid; setsid sh -c 'echo $$ > {pasta}/solto; exec sleep 300' > /dev/null 2>&1 & "
         "exec sleep 300")


def pids(pasta):
    """Os dois pids do `PRESO`, depois de gravados."""
    arquivos = [Path(pasta) / nome for nome in ("pid", "solto")]
    subagentes.espera_ate(lambda: all(a.exists() and a.read_text().endswith("\n") for a in arquivos))
    return [int(a.read_text()) for a in arquivos]


def mortos(lista):
    return subagentes.espera_ate(lambda: not any(subagentes.vivo(pid) for pid in lista))


def mata(pasta):
    """O que sobrar de um teste que falhou: só o que nasceu na pasta dele."""
    for pid, _ in subagentes.processos(pasta):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


@unittest.skipUnless(NODE, "node não encontrado")
class Comandos(unittest.TestCase):
    """`comandos.ts`, sem o pi."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pi-comandos-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.temp = self.tmp / "temp"
        self.temp.mkdir()
        self.addCleanup(mata, self.tmp)

    def node(self, corpo):
        script = """
import { SegundoPlano } from "%s"
import { readFileSync, statSync } from "node:fs"
import { dirname } from "node:path"
const fundo = new SegundoPlano()
const lanca = (comando, extra = {}) =>
  fundo.lancar({ comando, argv: ["bash", "-c", comando], cwd: %s, env: process.env, ...extra })
const conta = async (c) => {
  await c.fim
  return { codigo: c.codigo, porque: c.porque, saida: readFileSync(c.arquivo, "utf8"), arquivo: c.arquivo,
    modo: statSync(c.arquivo).mode & 0o777, pasta: statSync(dirname(c.arquivo)).mode & 0o777 }
}
%s
""" % ((EXTENSAO / "comandos.ts").as_uri(), json.dumps(str(self.tmp)), corpo)
        return [NODE, "--no-warnings", "--input-type=module", "-e", script]

    def roda(self, corpo, codigo=0):
        done = subprocess.run(self.node(corpo), capture_output=True, text=True, timeout=60,
                              env=dict(os.environ, TMPDIR=str(self.temp)))
        self.assertEqual(done.returncode, codigo, done.stderr)
        return done.stdout

    def test_a_saida_vai_para_um_arquivo_so_do_dono_que_some_na_saida(self):
        saida = json.loads(self.roda(
            'console.log(JSON.stringify(await conta(lanca("echo um; echo dois >&2; echo tres; exit 3"))))'))
        self.assertEqual((saida["codigo"], saida.get("porque")), (3, None))
        self.assertEqual(saida["saida"], "um\ndois\ntres\n")
        self.assertEqual((saida["modo"], saida["pasta"]), (0o600, 0o700))
        self.assertTrue(saida["arquivo"].startswith(str(self.temp)))
        self.assertEqual(list(self.temp.iterdir()), [])

    def test_o_codigo_de_quem_morre_por_sinal(self):
        saida = json.loads(self.roda('console.log(JSON.stringify(await conta(lanca("kill -9 $$"))))'))
        self.assertEqual(saida["codigo"], 137)

    def test_o_timeout_e_o_pedido_param_tambem_o_neto_solto(self):
        for extra, depois, porque in (("{ timeout: 1 }", "", "prazo"),
                                      ("{}", 'await new Promise((r) => setTimeout(r, 1500)); '
                                             'await fundo.encerrar(c.id, "pedido")', "pedido")):
            with self.subTest(porque=porque):
                for nome in ("pid", "solto"):
                    (self.tmp / nome).unlink(missing_ok=True)
                saida = json.loads(self.roda("const c = lanca(%s, %s); %s\nconsole.log(JSON.stringify(await conta(c)))"
                                             % (json.dumps(PRESO.format(pasta=self.tmp)), extra, depois)))
                self.assertEqual(saida["porque"], porque)
                self.assertTrue(mortos(pids(self.tmp)))

    def test_o_que_o_comando_deixa_rodando_morre_quando_ele_acaba(self):
        self.roda('await conta(lanca(%s))' % json.dumps(
            "setsid sh -c 'echo $$ > %s/solto; exec sleep 300' > /dev/null 2>&1 & sleep 1" % self.tmp))
        self.assertTrue(mortos([int((self.tmp / "solto").read_text())]))

    def test_o_kill_9_de_quem_lancou_leva_tudo_e_apaga_as_saidas(self):
        corpo = ('import { existsSync } from "node:fs"\nlanca(%s)\n'
                 'const t = setInterval(() => existsSync(%s) && process.kill(process.pid, "SIGKILL"), 100)'
                 % (json.dumps(PRESO.format(pasta=self.tmp)), json.dumps(str(self.tmp / "solto"))))
        self.roda(corpo, codigo=-signal.SIGKILL)
        self.assertTrue(mortos(pids(self.tmp)))
        self.assertTrue(subagentes.espera_ate(lambda: not list(self.temp.iterdir())), "a pasta das saídas ficou")

    def test_o_que_nao_se_pode_lancar(self):
        saida = self.roda("""
for (const extra of [{ timeout: 0 }, { timeout: Infinity }, { cwd: "/nao/existe" }]) {
  try { lanca("true", extra) } catch (e) { console.log(e.message) }
}
await fundo.fechar()
try { lanca("true") } catch (e) { console.log(e.message) }
""")
        self.assertEqual(saida.count("Invalid timeout"), 2)
        self.assertIn("Working directory does not exist: /nao/existe", saida)
        self.assertIn("a sessão está fechando", saida)


class ComSegundoPlano(PiFalso):
    extensoes = ("contexto", "plano", "segundo-plano", "travas")

    def setUp(self):
        super().setUp()
        self.env["XDG_RUNTIME_DIR"] = str(self.tmp / "run")
        self.addCleanup(mata, self.tmp)

    def pede(self, rpc, *roteiro, responde=lambda _: {"confirmed": True}):
        """Um pedido do dono; devolve o que o modelo falso leu de cada chamada e os diálogos."""
        self.provedor.respostas = list(roteiro) + ["feito"]
        antes = len(self.provedor.pedidos)
        dialogos = rpc.conversa("faça", responde)
        return [textos(p["messages"][-1:], "tool") for p in self.provedor.pedidos[antes + 1:]], dialogos

    def assenta(self, rpc):
        """Lê até o próximo `agent_settled`: o turno que o aviso abriu."""
        for line in rpc.proc.stdout:
            if json.loads(line).get("type") == "agent_settled":
                return
        self.fail("o pi saiu")

    def conversa_toda(self):
        return textos(self.provedor.pedidos[-1]["messages"], "user", "tool", "system", "developer")

    def fotos(self):
        return sorted(p.name for p in (self.tmp / "run" / "claude-travas").glob("prebash-*"))


def shell(comando, **args):
    return ("bash", {"command": comando, "run_in_background": True, **args})


def arquivo_de(lido):
    return Path(lido.split("vai para ", 1)[1].split(".log", 1)[0] + ".log")


# Espera o teste criar `../solta`, fora do projeto.
ESPERA = "while [ ! -e ../solta ]; do sleep 0.05; done; "


class SegundoPlanoNoPi(ComSegundoPlano):
    def solta(self):
        (self.home / "solta").write_text("")

    def test_volta_na_hora_e_o_modelo_e_avisado_no_fim_com_o_codigo_e_o_caminho(self):
        rpc = self.rpc()
        lidos, dialogos = self.pede(rpc, shell(ESPERA + "echo FEITO-NO-FUNDO; exit 3"))
        self.assertEqual(dialogos, [])
        self.assertIn("Rodando em segundo plano com o id bash-1", lidos[0])
        saida = arquivo_de(lidos[0])
        self.assertFalse(str(saida).startswith(str(self.proj)))
        self.assertEqual(saida.stat().st_mode & 0o777, 0o600)
        chamadas = len(self.provedor.pedidos)
        self.solta()
        self.assenta(rpc)
        self.assertEqual(len(self.provedor.pedidos), chamadas + 1, "o aviso abre um turno")
        aviso = self.conversa_toda()
        self.assertIn("`bash-1` terminou com o código 3", aviso)
        self.assertIn("Saída: " + str(saida), aviso)
        self.assertEqual(saida.read_text(), "FEITO-NO-FUNDO\n")
        self.assertEqual(self.fotos(), [])

    def test_o_timeout_vale_e_o_aviso_o_diz(self):
        rpc = self.rpc()
        self.pede(rpc, shell("sleep 300", timeout=1))
        if "estourou" not in self.conversa_toda():
            self.assenta(rpc)
        self.assertIn("`bash-1` estourou o timeout de 1 s e foi parado", self.conversa_toda())

    def test_o_kill_shell_para_o_comando_e_o_neto_sem_outro_aviso(self):
        rpc = self.rpc()
        self.pede(rpc, shell(PRESO.format(pasta=self.tmp)))
        lista = pids(self.tmp)
        self.assertTrue(all(subagentes.vivo(pid) for pid in lista))
        chamadas = len(self.provedor.pedidos)
        lidos, _ = self.pede(rpc, ("kill_shell", {"shell_id": "bash-1"}), ("kill_shell", {"shell_id": "bash-9"}))
        self.assertIn("O bash-1 foi parado", lidos[0])
        self.assertIn("não há comando bash-9 nesta sessão (há: bash-1)", lidos[1])
        self.assertTrue(mortos(lista))
        time.sleep(0.5)
        self.assertEqual(len(self.provedor.pedidos), chamadas + 3)
        self.assertEqual(self.fotos(), [])

    def test_nada_sobra_ao_fechar_ao_matar_e_ao_trocar_de_sessao(self):
        jeitos = {
            "fim da entrada": lambda rpc: (rpc.proc.stdin.close(), rpc.proc.wait(30)),
            "SIGTERM": lambda rpc: (rpc.proc.send_signal(signal.SIGTERM), rpc.proc.wait(30)),
            "kill -9": lambda rpc: (rpc.proc.kill(), rpc.proc.wait(30)),
            "/new": lambda rpc: rpc.pede("new_session"),
        }
        for jeito, fecha in jeitos.items():
            with self.subTest(jeito=jeito):
                for nome in ("pid", "solto"):
                    (self.tmp / nome).unlink(missing_ok=True)
                rpc = self.rpc()
                lidos, _ = self.pede(rpc, shell(PRESO.format(pasta=self.tmp)))
                lista = pids(self.tmp)
                self.assertTrue(all(subagentes.vivo(pid) for pid in lista))
                fecha(rpc)
                self.assertTrue(mortos(lista), "sobrou processo")
                pasta = arquivo_de(lidos[0]).parent
                if jeito != "/new":
                    self.assertTrue(subagentes.espera_ate(lambda: not pasta.exists()), "a pasta das saídas ficou")
                # Nem o vigia.
                self.assertTrue(subagentes.espera_ate(
                    lambda: not [c for _, c in subagentes.processos(self.tmp) if "vigia.py" in c]))

    def test_o_reload_encerra_e_conta_ao_modelo(self):
        self.grava(self.agent / "extensions" / "recarrega.ts", """
            export default function (pi) {
              pi.registerCommand("recarrega", { handler: async (_args, ctx) => { await ctx.reload() } })
            }
        """)
        rpc = self.rpc()
        self.pede(rpc, shell(PRESO.format(pasta=self.tmp)))
        lista = pids(self.tmp)
        rpc.pede("prompt", message="/recarrega")
        self.assertTrue(mortos(lista))
        self.pede(rpc)
        self.assertIn("O /reload encerrou o que rodava em segundo plano: bash-1.", self.conversa_toda())

    def test_sem_a_opcao_o_bash_e_o_do_pi_com_os_settings_do_shell_nos_dois(self):
        meu = self.grava("meubash", '#!/bin/sh\nexport DO_SHELL=sim\nexec /bin/bash "$@"\n')
        meu.chmod(0o755)
        self.grava(self.agent / "settings.json",
                   json.dumps({"shellPath": "~/meubash", "shellCommandPrefix": "export DO_PREFIXO=sim"}))
        rpc = self.rpc()
        comando = "echo $DO_SHELL $DO_PREFIXO ${PI_SESSION_ID:+sessao} $PI_MODEL"
        lidos, _ = self.pede(rpc, ("bash", {"command": comando}), shell(comando), ("bash", {"command": "seq 5000"}),
                             ("bash", {"command": "echo erro; exit 2"}))
        self.assertEqual(lidos[0].strip(), "sim sim sessao m")
        fundo = arquivo_de(lidos[1])
        self.assertTrue(subagentes.espera_ate(lambda: fundo.read_text().strip() == "sim sim sessao m"),
                        fundo.read_text())
        self.assertIn("Full output:", lidos[2])
        self.assertIn("Command exited with code 2", lidos[3])
        (ferramenta,) = [t["function"] for t in self.provedor.pedidos[0]["tools"] if t["function"]["name"] == "bash"]
        self.assertEqual(sorted(ferramenta["parameters"]["properties"]), ["command", "run_in_background", "timeout"])
        self.assertEqual(ferramenta["parameters"]["required"], ["command"])
        self.assertIn("Output is truncated", ferramenta["description"])
        sistema = textos(self.provedor.pedidos[0]["messages"], "system", "developer")
        self.assertIn("Execute bash commands", sistema)
        self.assertIn("PI_* environment variables", sistema)

    def test_o_deny_json_as_perguntas_e_o_modo_plano_valem_no_segundo_plano(self):
        self.grava(".config/gh/hosts.yml", "SEGREDO-DE-MENTIRA\n")
        self.grava("proj/a.txt", "um\n")
        rpc = self.rpc()
        lidos, dialogos = self.pede(rpc, shell("cat ~/.config/gh/hosts.yml"), shell("git push; touch empurrou"),
                                    responde=lambda _: {"confirmed": False})
        self.assertIn("Barrado pela regra Read(~/.config/gh/hosts.yml) (deny.json)", lidos[0])
        self.assertEqual(len(dialogos), 1)
        self.assertIn("O dono não aprovou", lidos[1])
        self.assertFalse((self.proj / "empurrou").exists())
        rpc.pede("prompt", message="/plan")
        lidos, _ = self.pede(rpc, shell("touch b"), shell("cat a.txt"), ("kill_shell", {"shell_id": "bash-1"}))
        self.assertIn("Modo plano ligado", lidos[0])
        self.assertIn("Rodando em segundo plano", lidos[1])
        self.assertIn("O bash-1", lidos[2])
        self.assertFalse((self.proj / "b").exists())

    def test_sem_tela_nem_rpc_nao_ha_segundo_plano(self):
        self.provedor.respostas = [shell("touch rodou"), "feito"]
        self.pi("-p", "faça")
        self.assertIn("Não há segundo plano no `pi -p`", textos(self.provedor.pedidos[-1]["messages"], "tool"))
        self.assertFalse((self.proj / "rodou").exists())

    def test_o_turno_abortado_antes_de_lancar_nao_deixa_foto(self):
        self.repo_que_cobra()
        rpc = self.rpc()
        self.provedor.respostas = [[shell("touch lancado"), ("bash", {"command": "git push"})]]
        rpc.manda("prompt", message="faça")
        for line in rpc.proc.stdout:
            data = json.loads(line)
            if data.get("type") == "extension_ui_request" and data.get("method") == "confirm":
                rpc.manda("abort")
            elif data.get("type") == "agent_settled":
                break
        self.assertFalse((self.proj / "lancado").exists())
        # O Stop do pedido seguinte assenta e apaga a foto do `bash` comum; a do segundo plano já não está.
        self.pede(rpc)
        self.assertEqual(self.fotos(), [])

    def repo_que_cobra(self):
        """O projeto vira um repo que a trava da verificação cobra."""
        shutil.rmtree(self.proj / ".git")
        self.grava("proj/docs/agents/verificacao.md", "```portoes\n*  true\n```\n")
        git(self.proj, "init", "-q")
        git(self.proj, "add", "-A")
        git(self.proj, "commit", "-qm", "c")

    def test_o_que_o_comando_escreve_depois_de_voltar_o_stop_cobra(self):
        self.repo_que_cobra()
        rpc = self.rpc()
        cobranca = "mudou código sem verificação"
        self.pede(rpc, shell(ESPERA + "echo x > escrito-depois.py"))
        self.assertNotIn(cobranca, self.conversa_toda())
        self.assertEqual(len(self.fotos()), 1, "a foto espera o fim do comando")
        self.solta()
        # O turno do aviso, e o que o Stop pede no fim dele.
        self.assenta(rpc)
        self.assertIn(cobranca, self.conversa_toda())
        self.assertEqual(self.fotos(), [])


class SubagenteComSegundoPlano(ComSegundoPlano):
    extensoes = ("contexto", "segundo-plano", "subagentes", "travas")

    def setUp(self):
        super().setUp()
        self.principal, self.filha = [], []
        self.provedor.escolhe = lambda pedido: (lambda r: r.pop(0) if r else "ok")(
            self.filha if subagentes.primeiro_pedido(pedido).startswith("FILHA") else self.principal)

    def test_o_subagente_de_lista_fechada_com_bash_tambem_para_o_comando(self):
        rpc = self.rpc()
        self.principal = [("agent", {"subagent_type": "auditor", "description": "d", "prompt": "FILHA faça"})]
        self.filha = [shell("sleep 300"), ("kill_shell", {"shell_id": "bash-1"}), "relatório"]
        rpc.conversa("faça", lambda _: {"confirmed": True})
        lidos = [textos(p["messages"][-1:], "tool") for p in self.provedor.pedidos
                 if subagentes.primeiro_pedido(p).startswith("FILHA")]
        self.assertIn("O bash-1 foi parado", lidos[2])

    def test_o_que_o_subagente_deixou_rodando_morre_quando_ele_entrega(self):
        rpc = self.rpc()
        self.principal = [("agent", {"subagent_type": "implementador", "description": "d", "prompt": "FILHA faça"})]
        # O primeiro `sleep` dá tempo de o comando gravar os pids antes de o subagente entregar.
        self.filha = [shell(PRESO.format(pasta=self.tmp)), ("bash", {"command": "sleep 2"}), "relatório"]
        rpc.conversa("faça", lambda _: {"confirmed": True})
        lista = pids(self.tmp)
        self.assertTrue(mortos(lista))
        self.assertIsNone(rpc.proc.poll())
        lidos = [textos(p["messages"], "tool") for p in self.provedor.pedidos
                 if subagentes.primeiro_pedido(p).startswith("FILHA")]
        self.assertIn("Você é um subagente", lidos[1])
        self.assertIn("relatório", textos(self.provedor.pedidos[-1]["messages"], "tool"))


if __name__ == "__main__":
    unittest.main()
