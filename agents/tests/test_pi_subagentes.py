"""A extensão `subagentes` do pi (agents/pi/extensions/subagentes/).

A central (`lancador.ts`) roda no Node com o `pi` falso de `pi_rpc_falso.py`, sob o `vigia.py` de verdade. A cola
(`index.ts`) e a extensão `travas` rodam no `pi` de verdade contra o provedor falso de `pi_falso.py`. Nenhum modelo
é chamado. O que se confere de processo se lê no /proc, pela pasta temporária do teste."""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
from pi_falso import PiFalso, textos

PKG = Path(__file__).resolve().parents[1]
EXTENSAO = PKG / "pi" / "extensions" / "subagentes"
PI_RPC_FALSO = Path(__file__).resolve().parent / "pi_rpc_falso.py"
NODE = shutil.which("node")

CENTRAL_JS = """
import { existsSync, readFileSync, writeFileSync } from "node:fs"
import { Central } from "%s"
const [roteiro, comando, dialogo] = JSON.parse(process.argv[1])
const out = [], dialogos = [], dorme = (ms) => new Promise((r) => setTimeout(r, ms))
const central = new Central({ pi: comando, prazo: 1, ganchos: {
  dialogo: async (agente, pedido, sinal) => {
    dialogos.push({ agente: agente.id, ...pedido })
    if (dialogo === "nunca") return new Promise((r) => sinal.addEventListener("abort", () => r({ cancelled: true })))
    return dialogo
  },
} })
const lanca = (tarefa) => central.lancar({ tipo: "auditor", descricao: "d", tarefa, cwd: process.cwd(), args: ["--x"],
                                          env: { PI_SUBAGENTE_DE: "principal" } })
const estados = () => central.lista().map((a) => [a.id, a.estado, a.perguntando])
for (const [op, a, b] of roteiro) {
  if (op === "lancar") lanca(a)
  else if (op === "enviar") central.enviar(a, b)
  else if (op === "interromper") central.interromper(a)
  else if (op === "espera") out.push(await central.get(a).fim)
  else if (op === "arquivo") { while (!existsSync(a)) await dorme(20) }
  else if (op === "cria") writeFileSync(a, "")
  else if (op === "recebidas") { while (!existsSync(a) || readFileSync(a, "utf8").split("\\n").length <= b) await dorme(20) }
  else if (op === "estados") out.push(estados())
  else if (op === "perguntando") { while (central.get(a).perguntando === 0) await dorme(20) }
  else if (op === "erro") { try { central.enviar(a, "x") } catch (e) { out.push(e.message) } }
  else if (op === "fechar") await central.fechar()
  else if (op === "para-sempre") { console.log("pronto"); await dorme(10 ** 8) }
}
console.log(JSON.stringify({ out, dialogos }))
"""


def processos(pasta):
    """Os pids vivos cuja pasta corrente ou linha de comando é desta pasta temporária, menos o próprio teste."""
    achados = []
    for nome in os.listdir("/proc"):
        if not nome.isdigit() or int(nome) == os.getpid():
            continue
        try:
            cwd = os.readlink("/proc/%s/cwd" % nome)
            linha = Path("/proc/%s/cmdline" % nome).read_bytes().decode(errors="replace")
        except OSError:
            continue
        if cwd.startswith(str(pasta)) or str(pasta) in linha:
            achados.append((int(nome), linha.replace("\0", " ").strip()))
    return achados


def espera_ate(condicao, prazo=20):
    limite = time.monotonic() + prazo
    while time.monotonic() < limite:
        valor = condicao()
        if valor:
            return valor
        time.sleep(0.05)
    return condicao()


def vivo(pid):
    try:
        estado = Path("/proc/%d/stat" % pid).read_text().rsplit(")", 1)[1].split()[0]
    except OSError:
        return False
    return estado != "Z"


@unittest.skipUnless(NODE, "node não encontrado: a central só se testa com ele")
class Central(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pi-central-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.log, self.temp, self.work = self.tmp / "log", self.tmp / "temp", self.tmp / "work"
        for pasta in (self.log, self.temp, self.work):
            pasta.mkdir()
        self.env = dict(os.environ, PI_RPC_FALSO=str(self.log), TMPDIR=str(self.temp))
        self.env.pop("PI_SUBAGENTE_DE", None)
        # o que sobrar de um teste que falhou: só o que nasceu na pasta dele
        self.addCleanup(self.mata_sobras)

    def mata_sobras(self):
        for pid, _ in processos(self.tmp):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def node(self, roteiro, dialogo=None):
        script = CENTRAL_JS % (EXTENSAO / "lancador.ts").as_uri()
        dados = json.dumps([roteiro, [sys.executable, str(PI_RPC_FALSO)], dialogo or {"confirmed": True}])
        return [NODE, "--no-warnings", "--input-type=module", "-e", script, dados]

    def roda(self, *roteiro, dialogo=None):
        done = subprocess.run(self.node(roteiro, dialogo), capture_output=True, text=True, env=self.env,
                              cwd=str(self.work), timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def mensagens(self, sessao):
        return [json.loads(line) for line in (self.log / (sessao + ".jsonl")).read_text().splitlines()]

    def processos_lancados(self):
        return [json.loads(p.read_text()) for p in self.log.glob("*.json")]

    def sem_sobra(self):
        self.assertEqual(espera_ate(lambda: not processos(self.tmp)) or processos(self.tmp), True)
        self.assertEqual(list(self.temp.iterdir()), [], "a pasta das sessões ficou")

    def test_o_relatorio_volta_e_a_segunda_mensagem_vai_ao_mesmo_processo(self):
        saida = self.roda(["lancar", "oi"], ["espera", "auditor-1"], ["enviar", "auditor-1", "de novo"],
                          ["espera", "auditor-1"], ["fechar"])
        self.assertEqual(saida["out"], [{"texto": "eco: oi"}, {"texto": "eco: de novo"}])
        primeira, segunda = self.mensagens("auditor-1")
        self.assertEqual(primeira["pid"], segunda["pid"])
        (processo,) = self.processos_lancados()
        argv = processo["argv"]
        self.assertEqual((argv[0:2], argv[-1]), (["--mode", "rpc"], "--x"))
        self.assertEqual(argv[argv.index("--session-id") + 1], "auditor-1")
        self.assertEqual((processo["pai"], processo["id"]), ("principal", "auditor-1"))
        self.sem_sobra()

    def test_a_mensagem_no_meio_da_rodada_entra_nela(self):
        solta = self.work / "solta"
        saida = self.roda(["lancar", "espera:%s" % solta], ["enviar", "auditor-1", "mais isto"],
                          ["recebidas", str(self.log / "auditor-1.jsonl"), 2], ["estados"], ["cria", str(solta)],
                          ["espera", "auditor-1"], ["fechar"])
        self.assertEqual(saida["out"], [[["auditor-1", "rodando", 0]],
                                        {"texto": "eco: espera:%s + mais isto" % solta}])

    def test_no_maximo_quatro_processos_e_o_quinto_espera_na_fila(self):
        solta = [self.work / ("solta%d" % n) for n in range(1, 7)]
        roteiro = [["lancar", "espera:%s" % p] for p in solta] + [["estados"]]
        roteiro += [["cria", str(p)] for p in solta] + [["espera", "auditor-%d" % n] for n in range(1, 7)]
        # os processos se contam antes de fechar: o roteiro para e o teste olha
        roteiro += [["para-sempre"]]
        proc = subprocess.Popen(self.node(roteiro), stdout=subprocess.PIPE, text=True, env=self.env,
                                cwd=str(self.work))
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        maior, fim = [0], threading.Event()

        def conta():
            while not fim.is_set():
                falsos = [linha for _, linha in processos(self.tmp) if "pi_rpc_falso.py --mode rpc" in linha
                          and "vigia.py" not in linha]
                maior[0] = max(maior[0], len(falsos))
                time.sleep(0.01)

        contador = threading.Thread(target=conta)
        contador.start()
        try:
            self.assertEqual(proc.stdout.readline().strip(), "pronto")
        finally:
            fim.set()
            contador.join()
        self.assertEqual(maior[0], 4)
        self.assertEqual(len(self.processos_lancados()), 6)

    def test_o_parado_cede_a_vaga_e_a_conversa_dele_se_retoma(self):
        roteiro = []
        for n in range(1, 6):
            roteiro += [["lancar", "t%d" % n], ["espera", "auditor-%d" % n]]
        roteiro += [["estados"], ["enviar", "auditor-1", "voltei"], ["espera", "auditor-1"], ["fechar"]]
        saida = self.roda(*roteiro)
        self.assertEqual([estado for _, estado, _ in saida["out"][5]], ["pronto"] * 5)
        self.assertEqual(saida["out"][-1], {"texto": "eco: voltei"})
        primeira, segunda = self.mensagens("auditor-1")
        # outro processo, com o mesmo `--session-id` e a mesma pasta: o pi retoma a sessão
        self.assertNotEqual(primeira["pid"], segunda["pid"])
        dela = [p["argv"] for p in self.processos_lancados() if p["sessao"] == "auditor-1"]
        self.assertEqual(len(dela), 2)
        self.assertEqual(dela[0], dela[1])
        self.sem_sobra()

    def test_o_dialogo_do_subagente_vai_a_tela_principal_e_a_resposta_volta(self):
        for resposta in ({"confirmed": True}, {"confirmed": False}, {"cancelled": True}):
            saida = self.roda(["lancar", "pergunta"], ["espera", "auditor-1"], ["fechar"], dialogo=resposta)
            self.assertEqual(json.loads(saida["out"][0]["texto"].split(": ", 1)[1]), resposta)
            (dialogo,) = saida["dialogos"]
            self.assertEqual((dialogo["agente"], dialogo["method"], dialogo["message"]),
                             ("auditor-1", "confirm", "git push"))

    def test_enquanto_pergunta_o_estado_diz_e_fechar_desiste_do_dialogo(self):
        saida = self.roda(["lancar", "pergunta"], ["perguntando", "auditor-1"], ["estados"], ["fechar"],
                          ["espera", "auditor-1"], dialogo="nunca")
        self.assertEqual(saida["out"], [[["auditor-1", "rodando", 1]], {"texto": "", "erro": "a sessão fechou"}])
        self.sem_sobra()

    def test_o_processo_que_morre_e_o_erro_do_modelo_viram_erro(self):
        saida = self.roda(["lancar", "morre"], ["espera", "auditor-1"], ["lancar", "falha"],
                          ["espera", "auditor-2"], ["erro", "auditor-9"], ["fechar"])
        morto, falho, desconhecido = saida["out"]
        self.assertIn("código 3", morto["erro"])
        self.assertIn("estourou a memória", morto["erro"])
        self.assertEqual(falho["erro"], "sem cota")
        self.assertIn("há: auditor-1, auditor-2", desconhecido)

    def test_interromper_fecha_o_processo_e_a_conversa_continua_depois(self):
        pid = self.work / "pid"
        saida = self.roda(["lancar", "filho:%s" % pid], ["arquivo", str(pid)], ["interromper", "auditor-1"],
                          ["espera", "auditor-1"], ["enviar", "auditor-1", "segue"], ["espera", "auditor-1"],
                          ["fechar"])
        self.assertEqual(saida["out"], [{"texto": "", "erro": "interrompido"}, {"texto": "eco: segue"}])
        self.assertFalse(vivo(int(pid.read_text())))
        self.sem_sobra()

    def test_fechar_nao_deixa_processo_nem_o_que_o_subagente_abriu_nem_o_teimoso(self):
        pids = [self.work / "filho", self.work / "solto"]
        self.roda(["lancar", "filho:%s" % pids[0]], ["lancar", "solto:%s" % pids[1]], ["lancar", "teimoso"],
                  ["arquivo", str(pids[0])], ["arquivo", str(pids[1])], ["fechar"])
        self.assertEqual([vivo(int(p.read_text())) for p in pids], [False, False])
        self.sem_sobra()

    def test_a_sessao_que_morre_sem_aviso_nao_deixa_processo(self):
        pids = [self.work / "filho", self.work / "solto"]
        roteiro = [["lancar", "filho:%s" % pids[0]], ["lancar", "solto:%s" % pids[1]], ["lancar", "teimoso"],
                   ["lancar", "parado"], ["espera", "auditor-4"], ["arquivo", str(pids[0])],
                   ["arquivo", str(pids[1])], ["para-sempre"]]
        for sinal in (signal.SIGKILL, signal.SIGTERM):
            with self.subTest(sinal=sinal.name):
                for p in pids:
                    p.unlink(missing_ok=True)
                proc = subprocess.Popen(self.node(roteiro), stdout=subprocess.PIPE, text=True, env=self.env,
                                        cwd=str(self.work))
                self.addCleanup(proc.stdout.close)
                self.addCleanup(proc.wait)
                self.addCleanup(proc.kill)
                self.assertEqual(proc.stdout.readline().strip(), "pronto")
                abertos = [int(p.read_text()) for p in pids]
                self.assertTrue(all(vivo(p) for p in abertos))
                proc.send_signal(sinal)
                proc.wait(timeout=10)
                self.sem_sobra()
                self.assertEqual([vivo(p) for p in abertos], [False, False])


def primeiro_pedido(pedido):
    """O texto da primeira mensagem do dono (ou de quem lançou) na conversa deste pedido."""
    return next((textos([m], "user") for m in pedido["messages"] if m["role"] == "user"), "")


class ComSubagentes(PiFalso):
    """O `pi` real com `contexto`, `travas` e `subagentes`. O provedor falso responde pelo roteiro de quem pede: o
    do subagente começa por `FILHA`; o resto é a sessão principal."""

    extensoes = ("contexto", "travas", "subagentes")

    def setUp(self):
        super().setUp()
        self.env["XDG_RUNTIME_DIR"] = str(self.tmp / "run")
        self.principal, self.filha = [], []
        self.provedor.escolhe = self.escolhe
        self.addCleanup(self.mata_sobras)

    mata_sobras = Central.mata_sobras

    def escolhe(self, pedido):
        roteiro = self.filha if primeiro_pedido(pedido).startswith("FILHA") else self.principal
        return roteiro.pop(0) if roteiro else "ok"

    def da_filha(self):
        return [p for p in self.provedor.pedidos if primeiro_pedido(p).startswith("FILHA")]

    def da_principal(self):
        return [p for p in self.provedor.pedidos if not primeiro_pedido(p).startswith("FILHA")]

    def de_pe(self, sessao):
        """O vigia daquela sessão e os filhos dele (o `pi` troca a própria linha de comando pelo nome)."""
        vigias = [pid for pid, linha in processos(self.tmp) if "vigia.py" in linha and sessao in linha]
        filhos = [int(p) for v in vigias for p in Path("/proc/%d/task/%d/children" % (v, v)).read_text().split()]
        return sorted(vigias + filhos)

    def lidos(self, pedido):
        """O texto dos resultados de ferramenta que o modelo lê neste pedido."""
        return textos(pedido["messages"], "tool")

    def pede_agente(self, prompt="FILHA faça", **extra):
        return ("agent", dict({"description": "tarefa", "prompt": prompt}, **extra))

    def ate(self, rpc, condicao, responde=lambda _: {"confirmed": True}):
        """Lê o `pi` em RPC, respondendo os diálogos, até um `agent_settled` com `condicao()` verdadeira."""
        dialogos = []
        for line in rpc.proc.stdout:
            data = json.loads(line)
            if data.get("type") == "extension_ui_request" and data.get("method") in ("confirm", "select", "input"):
                dialogos.append(data)
                answer = {"type": "extension_ui_response", "id": data["id"], **responde(data)}
                rpc.proc.stdin.write(json.dumps(answer) + "\n")
                rpc.proc.stdin.flush()
            elif data.get("type") == "agent_settled" and condicao():
                return dialogos
        raise AssertionError("o pi saiu antes da hora; pedidos: %d" % len(self.provedor.pedidos))


class SubagentesNoPi(ComSubagentes):
    def test_o_relatorio_volta_a_quem_lancou_tambem_sem_tela(self):
        self.principal = [self.pede_agente(run_in_background=True)]
        self.filha = ["RELATORIO-DA-FILHA"]
        self.pi("-p", "--no-session", "lance")
        self.assertIn("RELATORIO-DA-FILHA", self.lidos(self.da_principal()[-1]))
        (filha,) = self.da_filha()
        self.assertEqual(primeiro_pedido(filha), "FILHA faça")
        self.assertNotIn("lance", textos(filha["messages"], "user", "assistant"))
        nomes = [t["function"]["name"] for t in filha["tools"]]
        self.assertNotIn("agent", nomes)
        self.assertNotIn("send_message", nomes)
        self.assertEqual(espera_ate(lambda: not processos(self.tmp)), True)

    def test_sem_tela_o_que_o_subagente_perguntaria_e_recusado(self):
        self.principal = [self.pede_agente()]
        self.filha = [("bash", {"command": "git push"}), "fim"]
        self.pi("-p", "--no-session", "lance")
        self.assertIn("não há tela para perguntar", self.lidos(self.da_filha()[-1]))

    def test_o_deny_barra_no_subagente(self):
        self.grava(".bashrc.local", "SEGREDO-DE-MENTIRA\n")
        self.principal = [self.pede_agente()]
        self.filha = [("bash", {"command": "cat ~/.bashrc.local"}), "fim"]
        self.pi("-p", "--no-session", "lance")
        self.assertIn("Barrado pela regra", self.lidos(self.da_filha()[-1]))
        self.assertNotIn("SEGREDO-DE-MENTIRA", json.dumps(self.provedor.pedidos))

    def test_em_segundo_plano_pede_aprovacao_na_tela_e_recebe_outra_mensagem_sem_recomecar(self):
        self.principal = [self.pede_agente(run_in_background=True), "esperando",
                          "li o relatorio", ("send_message", {"to": "subagente-1", "message": "SEGUNDA"}), "mandei"]
        # sem remoto, quem responde ao push aprovado é o próprio git
        self.filha = [("bash", {"command": "git push"}), "PRIMEIRO-RELATORIO", "SEGUNDO-RELATORIO"]
        rpc = self.rpc()
        rpc.manda("prompt", message="lance")
        entregue = lambda texto: any(texto in textos(p["messages"], "user") for p in self.da_principal())
        dialogos = self.ate(rpc, lambda: entregue("PRIMEIRO-RELATORIO"))
        (dialogo,) = dialogos
        self.assertEqual(dialogo["method"], "confirm")
        self.assertIn("subagente-1 pede aprovação", dialogo["title"])
        self.assertIn("git push", dialogo["message"])
        self.assertIn("fatal:", self.lidos(self.da_filha()[1]))
        antes = self.de_pe("subagente-1")
        self.assertEqual(len(antes), 2, "o vigia e o pi do subagente continuam de pé")

        rpc.manda("prompt", message="mais uma")
        self.ate(rpc, lambda: entregue("SEGUNDO-RELATORIO"))
        ultima = self.da_filha()[-1]
        self.assertIn("SEGUNDA", textos(ultima["messages"], "user"))
        self.assertIn("PRIMEIRO-RELATORIO", textos(ultima["messages"], "assistant"))
        self.assertEqual(self.de_pe("subagente-1"), antes)

    def test_o_nao_do_dono_recusa_no_subagente(self):
        self.principal = [self.pede_agente()]
        self.filha = [("bash", {"command": "git push"}), "fim"]
        self.rpc().conversa("lance", lambda _: {"confirmed": False})
        self.assertIn("O dono não aprovou", self.lidos(self.da_filha()[-1]))

    def test_abortar_a_sessao_para_o_subagente_em_primeiro_plano(self):
        self.principal = [self.pede_agente()]
        self.filha = [("bash", {"command": "sleep 300"})]
        rpc = self.rpc()
        rpc.manda("prompt", message="lance")
        dormindo = lambda: [p for p, linha in processos(self.tmp) if linha == "sleep 300"]
        self.assertTrue(espera_ate(dormindo), processos(self.tmp))
        rpc.manda("abort")
        self.assertEqual(espera_ate(lambda: not dormindo() and not self.de_pe("subagente-1")), True)

    def test_o_erro_do_subagente_chega_como_erro_e_o_custo_dele_fica_na_sessao(self):
        self.principal = [self.pede_agente(), self.pede_agente("FILHA outra")]
        self.filha = ["ok", ("bash", {"command": "kill -KILL $PPID"})]
        self.pi("-p", "lance")
        self.assertIn("Subagente subagente-2 não terminou", self.lidos(self.da_principal()[-1]))
        (sessao,) = (self.tmp / "agent" / "sessions").rglob("*.jsonl")
        linhas = [json.loads(line) for line in sessao.read_text().splitlines()]
        erros = [e["message"]["isError"] for e in linhas if e.get("message", {}).get("role") == "toolResult"]
        self.assertEqual(erros, [False, True])
        self.assertIn("subagente-1", [e.get("note") for e in linhas if e.get("kind") == "subagent"])

    def repo_que_cobra(self):
        self.grava("proj/a.sh", "echo a\n")
        self.grava("proj/docs/agents/verificacao.md", "```portoes\n*  true\n```\n")
        shutil.rmtree(self.proj / ".git")
        for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "base"]):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=str(self.proj),
                           check=True, capture_output=True, env=dict(self.env, GIT_CONFIG_NOSYSTEM="1"))

    def test_o_que_o_subagente_suja_o_stop_da_sessao_principal_cobra(self):
        self.repo_que_cobra()
        self.principal = [self.pede_agente(), "pronto", "de novo"]
        self.filha = [("write", {"path": "a.sh", "content": "echo b\n"}), "mudei"]
        self.pi("-p", "--no-session", "lance")
        self.assertEqual((self.proj / "a.sh").read_text(), "echo b\n")
        # o subagente não é cobrado no fim dele; a principal é, uma vez
        self.assertEqual(len(self.da_filha()), 2)
        self.assertEqual(len(self.da_principal()), 3)
        self.assertIn("/verificar", textos(self.da_principal()[-1]["messages"], "user"))

    def test_o_bash_que_acaba_depois_do_turno_principal_ainda_e_cobrado(self):
        self.repo_que_cobra()
        comecou, solta = self.tmp / "comecou", self.tmp / "solta"
        comando = "touch %s; while [ ! -e %s ]; do sleep 0.05; done; echo 'echo b' > a.sh" % (comecou, solta)
        self.principal = [self.pede_agente(run_in_background=True), "esperando", "li", "verifiquei"]
        self.filha = [("bash", {"command": comando}), "RELATORIO"]
        # o turno principal só acaba com o Bash do subagente já rodando
        base = self.escolhe

        def escolhe(pedido):
            if not primeiro_pedido(pedido).startswith("FILHA") and len(self.da_principal()) == 2:
                espera_ate(comecou.exists)
            return base(pedido)

        self.provedor.escolhe = escolhe
        rpc = self.rpc()
        rpc.manda("prompt", message="lance")
        self.ate(rpc, lambda: True)
        solta.touch()
        self.ate(rpc, lambda: "/verificar" in textos(self.da_principal()[-1]["messages"], "user"))
        self.assertEqual((self.proj / "a.sh").read_text(), "echo b\n")

    def test_o_bash_recusado_nao_deixa_foto_que_cobre_o_que_outro_sujou(self):
        self.repo_que_cobra()
        self.principal = [self.pede_agente(), "pronto", "de novo", "nada"]
        self.filha = [("bash", {"command": "git push"}), "fim"]
        rpc = self.rpc()
        rpc.conversa("lance", lambda _: {"confirmed": False})
        self.assertEqual(list((self.tmp / "run" / "claude-travas").glob("prebash-*")), [])
        (self.proj / "a.sh").write_text("echo de-outra-sessao\n")
        rpc.conversa("e agora", lambda _: {"confirmed": False})
        self.assertNotIn("/verificar", textos(self.da_principal()[-1]["messages"], "user"))

    def test_a_escrita_aprovada_depois_do_turno_principal_ainda_e_cobrada(self):
        self.grava("proj/.claude/settings.json", json.dumps({"permissions": {"ask": ["Edit(a.sh)"]}}))
        self.repo_que_cobra()
        self.grava(self.agent / "confianca-claude.json", json.dumps({str(self.proj): True}))
        self.principal = [self.pede_agente(run_in_background=True), "esperando", "li", "verifiquei"]
        self.filha = [("write", {"path": "a.sh", "content": "echo b\n"}), "RELATORIO"]
        # o turno principal só acaba depois de o arquivo ser anotado: é esse Stop que o tira da lista
        listas = self.tmp / "run" / "claude-travas"
        anotado = lambda: any("a.sh" in p.read_text() for p in listas.glob("verif-*"))
        base = self.escolhe

        def escolhe(pedido):
            if not primeiro_pedido(pedido).startswith("FILHA") and len(self.da_principal()) == 2:
                espera_ate(anotado)
            return base(pedido)

        self.provedor.escolhe = escolhe
        rpc = self.rpc()
        rpc.manda("prompt", message="lance")
        dialogo, acabou = None, False
        for line in rpc.proc.stdout:
            data = json.loads(line)
            if data.get("type") == "extension_ui_request" and data.get("method") == "confirm":
                dialogo = data["id"]
            elif data.get("type") == "agent_settled":
                acabou = True
            if dialogo and acabou:
                break
        self.assertEqual((self.proj / "a.sh").read_text(), "echo a\n")
        rpc.proc.stdin.write(json.dumps({"type": "extension_ui_response", "id": dialogo, "confirmed": True}) + "\n")
        rpc.proc.stdin.flush()
        self.ate(rpc, lambda: "/verificar" in textos(self.da_principal()[-1]["messages"], "user"))
        self.assertEqual((self.proj / "a.sh").read_text(), "echo b\n")

    def test_fechar_a_sessao_ou_ela_morrer_nao_deixa_subagente_vivo(self):
        for jeito in ("fecha o stdin", "SIGTERM", "SIGKILL"):
            with self.subTest(jeito):
                self.principal = [self.pede_agente(run_in_background=True), "esperando"]
                self.filha = [("bash", {"command": "sleep 300"})]
                rpc = self.rpc()
                rpc.conversa("lance", lambda _: {"confirmed": True})
                dormindo = lambda: [p for p, linha in processos(self.tmp) if linha == "sleep 300"]
                self.assertTrue(espera_ate(dormindo), processos(self.tmp))
                if jeito == "fecha o stdin":
                    rpc.proc.stdin.close()
                else:
                    rpc.proc.send_signal(getattr(signal, jeito))
                rpc.proc.wait(timeout=30)
                self.assertEqual(espera_ate(lambda: not processos(self.tmp)) or processos(self.tmp), True)


if __name__ == "__main__":
    unittest.main()
