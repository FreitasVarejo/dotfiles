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
from pi_instalado import modulos

PKG = Path(__file__).resolve().parents[1]
EXTENSAO = PKG / "pi" / "extensions" / "subagentes"
PI_RPC_FALSO = Path(__file__).resolve().parent / "pi_rpc_falso.py"
NODE = shutil.which("node")
PI = modulos()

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


AGENTES_JS = """
import { parseFrontmatter } from "%s"
import { argumentos, barrado, carregar, mapaDeModelos } from "%s"
import { needsTrust } from "%s"
const [cwd, home, sessao] = JSON.parse(process.argv[1])
const { agentes, avisos } = carregar(cwd, home, parseFrontmatter)
const out = {}
for (const [nome, def] of agentes) {
  const { args, modelo, hooks, avisos } = argumentos(def, { ...sessao, mapa: mapaDeModelos(process.env, home) }, cwd)
  out[nome] = { args, modelo, hooks, avisos, origem: def.origem, barrado: barrado(nome, cwd, home) ?? null }
}
const barrados = Object.fromEntries(["general-purpose", "claude"].map((n) => [n, barrado(n, cwd, home) ?? null]))
console.log(JSON.stringify({ agentes: out, avisos, barrados, confianca: needsTrust(cwd, home) }))
"""


def agente(nome, extra="", corpo="Corpo."):
    return "---\nname: %s\ndescription: Faz algo.\n%s---\n\n%s\n" % (nome, extra, corpo)


@unittest.skipUnless(NODE and PI, "node ou o pi instalado não encontrado: os agentes se leem com o parser dele")
class Agentes(unittest.TestCase):
    """`agentes.ts`: cada definição vira os argumentos do `pi` do subagente."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pi-agentes-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home, self.proj = self.tmp / "home", self.tmp / "home" / "proj"
        (self.proj / ".git").mkdir(parents=True)
        self.grava(".config/opencode/modelos.json",
                   json.dumps({"opus": "p/grande", "sonnet": "p/medio", "haiku": "p/pequeno"}))

    def grava(self, rel, text):
        path = self.home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def confia(self):
        self.grava(".pi/agent/confianca-claude.json", json.dumps({str(self.proj): True}))

    def carrega(self):
        frontmatter = (PI["agente"] / "dist" / "utils" / "frontmatter.js").as_uri()
        script = AGENTES_JS % (frontmatter, (EXTENSAO / "agentes.ts").as_uri(),
                               (EXTENSAO.parent / "travas" / "projeto.ts").as_uri())
        dados = json.dumps([str(self.proj), str(self.home), {"modelo": "p/da-sessao", "esforco": "medium"}])
        env = {"PATH": os.environ["PATH"], "HOME": str(self.home)}
        done = subprocess.run([NODE, "--no-warnings", "--input-type=module", "-e", script, dados],
                              capture_output=True, text=True, env=env, cwd=str(self.proj), timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def opcao(self, args, nome):
        return args[args.index(nome) + 1] if nome in args else None

    def test_os_do_pacote_com_modelo_ferramentas_e_hooks(self):
        saida = self.carrega()
        agentes = saida["agentes"]
        nomes = sorted(p.stem for p in (PKG / "subagents").glob("*.md"))
        self.assertEqual((sorted(agentes), saida["avisos"]), (nomes, []))
        auditor = agentes["auditor"]["args"]
        self.assertEqual(self.opcao(auditor, "--tools"), "read,grep,find,bash,kill_shell")
        self.assertIn("--no-mcp", auditor)
        self.assertEqual(self.opcao(auditor, "--model"), "p/grande")
        self.assertEqual(self.opcao(auditor, "--thinking"), "medium")
        self.assertIn("Você audita", self.opcao(auditor, "--append-system-prompt"))
        explore = agentes["Explore"]["args"]
        self.assertEqual(self.opcao(explore, "--tools"), "+grep,+find,+ls")
        self.assertEqual(self.opcao(explore, "--exclude-tools"), "edit,write")
        self.assertEqual(self.opcao(explore, "--model"), "p/pequeno")
        self.assertNotIn("--no-mcp", explore)
        self.assertEqual(self.opcao(agentes["implementador"]["args"], "--model"), "p/medio")
        (gancho,) = agentes["coletor-web"]["hooks"]["hooks"]["PreToolUse"]
        self.assertEqual((gancho["matcher"], gancho["hooks"][0]["command"]),
                         ("Bash", "agy-busca --valida-hook || exit 2"))
        self.assertEqual(agentes["coletor-web"]["hooks"]["raiz"], str(self.proj))
        self.assertIsNone(agentes["auditor"].get("hooks"))

    def test_os_do_projeto_so_em_pasta_confiavel(self):
        self.grava("proj/.claude/agents/sub/meu.md", agente("meu"))
        self.grava("proj/.claude/agents/auditor.md", agente("auditor", "tools: Read\n"))
        antes = self.carrega()
        self.assertNotIn("meu", antes["agentes"])
        self.assertEqual(antes["agentes"]["auditor"]["origem"], "pacote")
        self.assertIn("agentes (auditor, meu)", antes["confianca"])
        self.confia()
        depois = self.carrega()["agentes"]
        self.assertEqual(depois["meu"]["origem"], "projeto")
        self.assertEqual(self.opcao(depois["auditor"]["args"], "--tools"), "read")

    def test_o_que_o_frontmatter_pede(self):
        self.confia()
        casos = {
            "inteiro": "model: outro/modelo\neffort: max\n",
            "herda": "model: inherit\n",
            "nome-inteiro": "model: claude-haiku-4-5\n",
            "sem-traducao": "model: fable\neffort: muito\n",
            "so-mcp": "tools: mcp__a, mcp__b__c, Read\n",
            "nada": "tools: WebSearch, Task\n",
            "especificador": "tools: Read, Bash(git log:*)\ndisallowedTools: Edit(docs/**)\n",
            "todas": "tools: '*'\n",
        }
        for nome, extra in casos.items():
            self.grava("proj/.claude/agents/%s.md" % nome, agente(nome, extra, corpo=""))
        self.grava("proj/.claude/agents/torto.md", "---\nname: torto\ndescription: d\ntools: [a, b\n---\n")
        saida = self.carrega()
        a = {nome: saida["agentes"][nome] for nome in casos}
        self.assertEqual(a["inteiro"]["args"][-4:], ["--model", "outro/modelo", "--thinking", "max"])
        self.assertEqual(self.opcao(a["herda"]["args"], "--model"), "p/da-sessao")
        self.assertEqual(self.opcao(a["nome-inteiro"]["args"], "--model"), "p/pequeno")
        self.assertEqual(a["sem-traducao"]["args"][-4:], ["--model", "p/da-sessao", "--thinking", "medium"])
        self.assertIn("`fable`", a["sem-traducao"]["avisos"][0])
        self.assertEqual(self.opcao(a["so-mcp"]["args"], "--tools"), "mcp__a__*,mcp__b__c,read,codemode")
        self.assertNotIn("--no-mcp", a["so-mcp"]["args"])
        self.assertEqual(a["nada"]["args"][:2], ["--no-tools", "--no-mcp"])
        self.assertEqual(self.opcao(a["especificador"]["args"], "--tools"), "read")
        self.assertEqual(self.opcao(a["especificador"]["args"], "--exclude-tools"), "edit")
        self.assertEqual(self.opcao(a["todas"]["args"], "--tools"), "+grep,+find,+ls")
        self.assertTrue(any("torto.md" in aviso for aviso in saida["avisos"]))

    def test_a_descricao_com_dois_pontos_que_o_claude_code_aceita(self):
        self.confia()
        self.grava("proj/.claude/agents/frouxo.md", (
            "---\nname: frouxo\ndescription: Use este: revisa \"o diff\".\ntools: Read\n"
            "hooks:\n  PreToolUse:\n    - matcher: \"Bash\"\n      hooks:\n        - type: command\n"
            "          command: \"echo a: b\"\n---\n\nCorpo.\n"))
        saida = self.carrega()
        self.assertEqual(saida["avisos"], [])
        frouxo = saida["agentes"]["frouxo"]
        self.assertEqual(self.opcao(frouxo["args"], "--tools"), "read")
        (gancho,) = frouxo["hooks"]["hooks"]["PreToolUse"]
        self.assertEqual(gancho["hooks"][0]["command"], "echo a: b")

    def test_o_deny_e_o_agent_do_projeto_barram(self):
        self.grava("proj/.claude/settings.json", json.dumps({"permissions": {"deny": ["Agent(auditor)"]}}))
        antes = self.carrega()
        self.assertIn("deny.json", antes["barrados"]["general-purpose"])
        self.assertIn("deny.json", antes["barrados"]["claude"])
        self.assertIsNone(antes["agentes"]["auditor"]["barrado"])
        self.confia()
        self.assertIn("settings.json do projeto", self.carrega()["agentes"]["auditor"]["barrado"])


PAINEL_JS = """
import { Painel, entrada, linhas, visiveis } from "%s"
const base = { id: "auditor-1", tipo: "auditor", descricao: "Confere\\no diff", modelo: "glm-5.3", cwd: process.cwd(),
  estado: "rodando", perguntando: 0, inicio: Date.now() - 6 * 60_000, tokens: 48_200 }
const limpa = (l) => l.replace(/\\x1b\\[[0-9;]*m/g, "")
let agentes = [base, { ...base, id: "Explore-2", tipo: "Explore", perguntando: 1, tokens: undefined },
  { ...base, id: "implementador-3", tipo: "implementador", estado: "na fila" }, { ...base, id: "x-4", estado: "pronto" }]
const desenhos = []
const dorme = (ms) => new Promise((r) => setTimeout(r, ms))
const painel = new Painel(() => ({ agentes, cwd: process.cwd() }), (l) => desenhos.push(l))
await painel.atualiza()
const primeiro = desenhos.at(-1)
const sem_script = linhas("", visiveis(agentes))
await dorme(1500)
const sozinho = desenhos.length
agentes = agentes.map((a) => ({ ...a, estado: "pronto" }))
await painel.atualiza()
await painel.atualiza()
const depois = desenhos.length
await dorme(1300)
painel.para()
console.log(JSON.stringify({ cru: primeiro, linhas: primeiro.map(limpa), sem_script, sozinho,
  fim: desenhos.slice(sozinho), parado: desenhos.length === depois }))
"""


@unittest.skipUnless(NODE and shutil.which("jq"), "node ou jq não encontrado")
class Painel(unittest.TestCase):
    """`painel.ts` com o `claude-subagent-statusline` de verdade."""

    def test_uma_linha_por_subagente_com_a_cor_e_o_icone_do_claude_code(self):
        tmp = Path(tempfile.mkdtemp(prefix="pi-painel-")).resolve()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        # o que o setup liga: os agentes do pacote em ~/.claude/agents, de onde o script tira a cor
        (tmp / ".claude").mkdir()
        (tmp / ".claude" / "agents").symlink_to(PKG / "subagents")
        script = PAINEL_JS % (EXTENSAO / "painel.ts").as_uri()
        done = subprocess.run([NODE, "--no-warnings", "--input-type=module", "-e", script], capture_output=True,
                              text=True, timeout=60, cwd=str(tmp), env={"HOME": str(tmp), "PATH": os.environ["PATH"]})
        self.assertEqual(done.returncode, 0, done.stderr)
        saida = json.loads(done.stdout)
        self.assertEqual(saida["linhas"], [
            "\uf24e auditor · Confere o diff · glm-5.3 · 48.2k · 6m",
            "\uf002 Explore · Confere o diff · glm-5.3 · 6m · pede aprovação",
            "\uf040 implementador · Confere o diff · glm-5.3 · 48.2k · 6m · na fila",
        ])
        self.assertTrue(saida["cru"][0].startswith("\x1b[33m"), saida["cru"][0])
        self.assertEqual(saida["sem_script"][1:], ["Explore · Confere o diff · pede aprovação",
                                                   "implementador · Confere o diff · na fila"])
        # o tempo decorrido anda sozinho; sem subagente, o painel sai uma vez e o relógio para
        self.assertGreaterEqual(saida["sozinho"], 2)
        self.assertEqual(saida["fim"], [None])
        self.assertTrue(saida["parado"])


CORTA_JS = """
import { truncateToWidth, visibleWidth } from "%s"
import { corta } from "%s"
const linha = (fim) => "\\x1b[32mx implementador\\x1b[0m\\x1b[2m · " + "descrição ".repeat(9) + "· glm-5.3" + fim + "\\x1b[0m"
const limpa = (l) => [l.replace(/\\x1b\\[[0-9;]*m/g, ""), visibleWidth(l)]
const casos = [[" · pede aprovação", 80], [" · na fila", 40], ["", 40], [" · pede aprovação", 200], [" · pede aprovação", 10]]
console.log(JSON.stringify(casos.map(([fim, w]) => limpa(corta(linha(fim), w, truncateToWidth)))))
"""


@unittest.skipUnless(NODE, "node não encontrado")
class Pedir(unittest.TestCase):
    def test_sem_a_extensao_o_pedido_e_recusado(self):
        script = ('import { lancarSubagente } from "%s"\n'
                  'const pi = { events: { emit: () => {} } }\n'
                  'console.log(await lancarSubagente(pi, {}).catch((e) => e.message))') % (EXTENSAO / "pedir.ts").as_uri()
        done = subprocess.run([NODE, "--no-warnings", "--input-type=module", "-e", script], capture_output=True,
                              text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("não está carregada", done.stdout)


@unittest.skipUnless(NODE and PI, "node ou o pi instalado não encontrado")
class Largura(unittest.TestCase):
    def test_o_corte_na_largura_nao_leva_o_aviso_de_que_espera(self):
        script = CORTA_JS % ((PI["tui"] / "dist" / "index.js").as_uri(), (EXTENSAO / "painel.ts").as_uri())
        done = subprocess.run([NODE, "--no-warnings", "--input-type=module", "-e", script], capture_output=True,
                              text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        estreita, fila, sem, larga, minima = json.loads(done.stdout)
        self.assertEqual(minima[1], 10)
        self.assertTrue(estreita[0].endswith("... · pede aprovação"), estreita)
        self.assertTrue(fila[0].endswith("... · na fila"), fila)
        self.assertTrue(sem[0].endswith("..."), sem)
        self.assertEqual([estreita[1], fila[1], sem[1]], [80, 40, 40])
        self.assertTrue(larga[0].endswith("glm-5.3 · pede aprovação"), larga)


def primeiro_pedido(pedido):
    """O texto da primeira mensagem do dono (ou de quem lançou) na conversa deste pedido."""
    return next((textos([m], "user") for m in pedido["messages"] if m["role"] == "user"), "")


class ComSubagentes(PiFalso):
    """O `pi` real com `contexto`, `travas` e `subagentes`. O provedor falso responde pelo roteiro de quem pede: o
    do subagente começa por `FILHA`; o resto é a sessão principal."""

    extensoes = ("contexto", "travas", "subagentes", "web")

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

    def pede_agente(self, prompt="FILHA faça", tipo="implementador", **extra):
        return ("agent", dict({"subagent_type": tipo, "description": "tarefa", "prompt": prompt}, **extra))

    def ate(self, rpc, condicao, responde=lambda _: {"value": "Yes"}):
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
        self.principal = [self.pede_agente(tipo="auditor", run_in_background=True), "esperando",
                          "li o relatorio", ("send_message", {"to": "auditor-1", "message": "SEGUNDA"}), "mandei"]
        # sem remoto, quem responde ao push aprovado é o próprio git
        self.filha = [("bash", {"command": "git push"}), "PRIMEIRO-RELATORIO", "SEGUNDO-RELATORIO"]
        rpc = self.rpc()
        rpc.manda("prompt", message="lance")
        entregue = lambda texto: any(texto in textos(p["messages"], "user") for p in self.da_principal())
        dialogos = self.ate(rpc, lambda: entregue("PRIMEIRO-RELATORIO"))
        (dialogo,) = dialogos
        self.assertEqual(dialogo["method"], "select")
        self.assertIn("auditor-1 pede aprovação", dialogo["title"])
        self.assertIn("git push", dialogo["title"])
        self.assertIn("fatal:", self.lidos(self.da_filha()[1]))
        antes = self.de_pe("auditor-1")
        self.assertEqual(len(antes), 2, "o vigia e o pi do subagente continuam de pé")

        rpc.manda("prompt", message="mais uma")
        self.ate(rpc, lambda: entregue("SEGUNDO-RELATORIO"))
        ultima = self.da_filha()[-1]
        self.assertIn("SEGUNDA", textos(ultima["messages"], "user"))
        self.assertIn("PRIMEIRO-RELATORIO", textos(ultima["messages"], "assistant"))
        self.assertEqual(self.de_pe("auditor-1"), antes)

    def test_o_painel_abaixo_do_prompt_diz_quem_pede_aprovacao_e_some_no_fim(self):
        self.principal = [self.pede_agente(run_in_background=True), "esperando", "li"]
        self.filha = [("bash", {"command": "git push"}), "RELATORIO"]
        rpc = self.rpc()
        rpc.manda("prompt", message="lance")
        paineis, dialogo = [], None
        for line in rpc.proc.stdout:
            data = json.loads(line)
            if data.get("method") == "setWidget":
                self.assertEqual((data["widgetKey"], data["widgetPlacement"]), ("subagentes", "belowEditor"))
                paineis.append(data.get("widgetLines"))
                if dialogo and paineis[-1] and "pede aprovação" in paineis[-1][0]:
                    resposta = {"type": "extension_ui_response", "id": dialogo, "value": "No"}
                    rpc.proc.stdin.write(json.dumps(resposta) + "\n")
                    rpc.proc.stdin.flush()
                    dialogo = "respondido"
                elif dialogo == "respondido" and paineis[-1] is None:
                    break
            elif data.get("method") == "select":
                dialogo = data["id"]
        self.assertIn("\uf040 implementador\x1b[2m · tarefa · m · ", paineis[0][0])
        self.assertTrue(any(p and "pede aprovação" in p[0] for p in paineis), paineis)
        self.assertIsNone(paineis[-1])

    def test_o_nao_do_dono_recusa_no_subagente(self):
        self.principal = [self.pede_agente()]
        self.filha = [("bash", {"command": "git push"}), "fim"]
        self.rpc().conversa("lance", lambda _: {"value": "No"})
        self.assertIn("O dono não aprovou", self.lidos(self.da_filha()[-1]))

    def test_a_aprovacao_do_subagente_abre_no_nao_e_so_o_yes_aprova(self):
        # a primeira opção é a que o pi abre marcada, e a que o Enter escolhe
        rpc = self.rpc()
        respostas = (lambda d: {"value": d["options"][0]}, lambda _: {"cancelled": True},
                     lambda _: {"value": "Sim"}, lambda _: {"confirmed": True})
        for numero, responde in enumerate(respostas):
            with self.subTest(numero=numero):
                self.principal = [self.pede_agente()]
                self.filha = [("bash", {"command": "git push"}), "fim"]
                (dialogo,) = rpc.conversa("lance", responde)
                self.assertEqual((dialogo["method"], dialogo["options"]), ("select", ["No", "Yes"]))
                self.assertIn("O dono não aprovou", self.lidos(self.da_filha()[-1]))

    def test_abortar_a_sessao_para_o_subagente_em_primeiro_plano(self):
        self.principal = [self.pede_agente()]
        self.filha = [("bash", {"command": "sleep 300"})]
        rpc = self.rpc()
        rpc.manda("prompt", message="lance")
        dormindo = lambda: [p for p, linha in processos(self.tmp) if linha == "sleep 300"]
        self.assertTrue(espera_ate(dormindo), processos(self.tmp))
        rpc.manda("abort")
        self.assertEqual(espera_ate(lambda: not dormindo() and not self.de_pe("implementador-1")), True)

    def test_o_erro_do_subagente_chega_como_erro_e_o_custo_dele_fica_na_sessao(self):
        self.principal = [self.pede_agente(), self.pede_agente("FILHA outra")]
        self.filha = ["ok", ("bash", {"command": "kill -KILL $PPID"})]
        self.pi("-p", "lance")
        self.assertIn("Subagente implementador-2 não terminou", self.lidos(self.da_principal()[-1]))
        (sessao,) = (self.tmp / "agent" / "sessions").rglob("*.jsonl")
        linhas = [json.loads(line) for line in sessao.read_text().splitlines()]
        erros = [e["message"]["isError"] for e in linhas if e.get("message", {}).get("role") == "toolResult"]
        self.assertEqual(erros, [False, True])
        self.assertIn("implementador-1", [e.get("note") for e in linhas if e.get("kind") == "subagent"])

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
        rpc.conversa("lance", lambda _: {"value": "No"})
        self.assertEqual(list((self.tmp / "run" / "claude-travas").glob("prebash-*")), [])
        (self.proj / "a.sh").write_text("echo de-outra-sessao\n")
        rpc.conversa("e agora", lambda _: {"value": "No"})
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
            if data.get("type") == "extension_ui_request" and data.get("method") == "select":
                dialogo = data["id"]
            elif data.get("type") == "agent_settled":
                acabou = True
            if dialogo and acabou:
                break
        self.assertEqual((self.proj / "a.sh").read_text(), "echo a\n")
        rpc.proc.stdin.write(json.dumps({"type": "extension_ui_response", "id": dialogo, "value": "Yes"}) + "\n")
        rpc.proc.stdin.flush()
        self.ate(rpc, lambda: "/verificar" in textos(self.da_principal()[-1]["messages"], "user"))
        self.assertEqual((self.proj / "a.sh").read_text(), "echo b\n")

    def test_fechar_a_sessao_ou_ela_morrer_nao_deixa_subagente_vivo(self):
        for jeito in ("fecha o stdin", "SIGTERM", "SIGKILL"):
            with self.subTest(jeito):
                self.principal = [self.pede_agente(run_in_background=True), "esperando"]
                self.filha = [("bash", {"command": "sleep 300"})]
                rpc = self.rpc()
                rpc.conversa("lance", lambda _: {"value": "Yes"})
                dormindo = lambda: [p for p, linha in processos(self.tmp) if linha == "sleep 300"]
                self.assertTrue(espera_ate(dormindo), processos(self.tmp))
                if jeito == "fecha o stdin":
                    rpc.proc.stdin.close()
                else:
                    rpc.proc.send_signal(getattr(signal, jeito))
                rpc.proc.wait(timeout=30)
                self.assertEqual(espera_ate(lambda: not processos(self.tmp)) or processos(self.tmp), True)


class AgentesNoPi(ComSubagentes):
    """A ferramenta `agent` com as definições de agente, no `pi` real."""

    def confia(self):
        self.grava(self.agent / "confianca-claude.json", json.dumps({str(self.proj): True}))

    def sistema(self, pedido):
        return textos(pedido["messages"], "system", "developer")

    def ferramentas(self, pedido):
        return sorted(t["function"]["name"] for t in pedido.get("tools", []))

    def test_o_catalogo_vai_no_prompt_e_o_subagente_leva_ferramentas_corpo_e_modelo(self):
        self.grava(".config/opencode/modelos.json", json.dumps({"opus": "falso/outro"}))
        self.grava(self.agent / "models.json", json.dumps({"providers": {"falso": {
            "baseUrl": self.provedor.url, "apiKey": "nada", "api": "openai-completions",
            "models": [{"id": "m"}, {"id": "outro"}]}}}))
        self.principal = [self.pede_agente(tipo="auditor"), self.pede_agente(tipo="general-purpose"),
                          self.pede_agente(tipo="nao-existe")]
        self.filha = ["auditado"]
        self.pi("-p", "--no-session", "lance")
        principal = self.da_principal()
        self.assertIn("- coletor-web: ", self.sistema(principal[0]))
        self.assertNotIn("- general-purpose", self.sistema(principal[0]))
        (filha,) = self.da_filha()
        self.assertEqual(self.ferramentas(filha), ["bash", "find", "grep", "read"])
        self.assertIn("Você audita para quem te chamou decidir", self.sistema(filha))
        self.assertEqual(filha["model"], "outro")
        self.assertIn("Barrado pela regra Agent(general-purpose)", self.lidos(principal[2]))
        self.assertIn("não há agente nao-existe", self.lidos(principal[3]))

    def test_o_agente_do_projeto_roda_os_hooks_do_frontmatter_dele(self):
        hooks = (
            "hooks:\n"
            "  PreToolUse:\n"
            "    - matcher: Bash\n"
            "      hooks:\n"
            "        - type: command\n"
            "          command: 'echo SO-LEITURA >&2; exit 2'\n"
            "  SubagentStop:\n"
            "    - hooks:\n"
            "        - type: command\n"
            "          command: 'echo FALTA-O-RESUMO >&2; exit 2'\n")
        self.grava("proj/.claude/agents/revisor.md", agente("revisor", hooks))
        self.confia()
        self.principal = [self.pede_agente(tipo="revisor")]
        self.filha = [("bash", {"command": "echo rodou"}), "sem resumo", "com resumo"]
        self.pi("-p", "--no-session", "lance")
        self.assertIn("SO-LEITURA", self.lidos(self.da_filha()[1]))
        self.assertNotIn("rodou\n", self.lidos(self.da_filha()[1]))
        # o Stop dele pede mais um passo, uma vez só, e o relatório é o do fim
        self.assertEqual(len(self.da_filha()), 3)
        self.assertIn("FALTA-O-RESUMO", textos(self.da_filha()[-1]["messages"], "user"))
        self.assertIn("com resumo", self.lidos(self.da_principal()[-1]))

    def test_o_bash_do_coletor_web_so_roda_o_agy_busca(self):
        # o `--valida-hook` é o de verdade; a busca é um substituto, sem gastar cota
        real = PKG.parent / "bash" / ".local" / "bin" / "agy-busca"
        falso = self.tmp / "bin" / "agy-busca"
        falso.parent.mkdir()
        falso.write_text('#!/bin/sh\nif [ "$1" = --valida-hook ]; then exec python3 -I %s --valida-hook; fi\n'
                         'echo SUBSTITUTO-DA-BUSCA\n' % real)
        falso.chmod(0o755)
        self.env["PATH"] = str(falso.parent) + os.pathsep + self.env["PATH"]
        self.principal = [self.pede_agente(tipo="coletor-web")]
        self.filha = [("bash", {"command": "echo SOLTO-%s" % "x"}), ("bash", {"command": 'agy-busca "o que e"'}), "fim"]
        self.pi("-p", "--no-session", "lance")
        primeiro, segundo = self.da_filha()[1], self.da_filha()[2]
        self.assertNotIn("SOLTO-x\n", self.lidos(primeiro))
        self.assertIn("agy-busca", self.lidos(primeiro))
        self.assertIn("SUBSTITUTO-DA-BUSCA", self.lidos(segundo))
        self.assertNotIn("AVISO DO PI", self.lidos(self.da_principal()[-1]))

    def test_a_ferramenta_mcp_nomeada_no_agente_se_alcanca(self):
        falso = str(Path(__file__).resolve().parent / "mcp_falso.py")
        self.grava(self.agent / "mcp.json", json.dumps({"mcpServers": {"falso": {
            "type": "stdio", "command": sys.executable, "args": ["-I", falso]}}}))
        self.grava("proj/.claude/agents/navega.md", agente("navega", "tools: Read, mcp__falso__ping\n"))
        self.confia()
        self.principal = [self.pede_agente(tipo="navega")]
        self.filha = [("codemode", {"code": "return await tools.mcp__falso__ping({})"}), "fim"]
        self.pi("-p", "--no-session", "lance")
        self.assertIn("PONG-ping", self.lidos(self.da_filha()[-1]))
        self.assertEqual(espera_ate(lambda: not processos(self.tmp)) or processos(self.tmp), True)

    def test_o_coletor_web_avisa_quando_a_busca_nao_foi_feita(self):
        falso = self.tmp / "bin" / "agy-busca"
        falso.parent.mkdir()
        # o `--help` sai com 0 e não é busca, também entre aspas
        falso.write_text('#!/bin/sh\n[ "$1" = --valida-hook ] && exit 0\n[ "$1" = --help ] && exit 0\n'
                         'echo "use a busca do Claude" >&2\nexit 3\n')
        falso.chmod(0o755)
        self.env["PATH"] = str(falso.parent) + os.pathsep + self.env["PATH"]
        self.principal = [self.pede_agente(tipo="coletor-web")]
        self.filha = [("bash", {"command": 'agy-busca "--help"'}), ("bash", {"command": 'agy-busca "o que e"'}),
                      "O BOTAO E VERDE"]
        self.pi("-p", "--no-session", "lance")
        primeiro = self.da_filha()[0]
        self.assertEqual(self.ferramentas(primeiro), ["bash", "read", "web_fetch"])
        self.assertIn("Não há WebSearch", self.sistema(primeiro))
        relatorio = self.lidos(self.da_principal()[-1])
        self.assertIn("AVISO DO PI: a busca na web não foi feita nesta rodada; nada abaixo saiu da web", relatorio)
        self.assertIn("O BOTAO E VERDE", relatorio)

    def test_a_busca_que_falha_numa_rodada_seguinte_tambem_avisa(self):
        falso = self.tmp / "bin" / "agy-busca"
        falso.parent.mkdir()
        falso.write_text('#!/bin/sh\n[ "$1" = --valida-hook ] && exit 0\ncase "$1" in *segunda*) exit 3;; esac\n'
                         'echo achado\n')
        falso.chmod(0o755)
        self.env["PATH"] = str(falso.parent) + os.pathsep + self.env["PATH"]
        self.principal = [self.pede_agente(tipo="coletor-web"),
                          ("send_message", {"to": "coletor-web-1", "message": "e a segunda"}), "fim"]
        self.filha = [("bash", {"command": 'agy-busca "a primeira --help"'}), "PRIMEIRO",
                      ("bash", {"command": 'agy-busca "a segunda"'}), "SEGUNDO"]
        self.pi("-p", "--no-session", "lance")
        primeiro, segundo = self.lidos(self.da_principal()[1]), self.lidos(self.da_principal()[2])
        self.assertNotIn("AVISO DO PI", primeiro)
        self.assertIn("AVISO DO PI: a busca na web não foi feita nesta rodada; o que repete a busca de uma rodada "
                      "anterior vem dela; o resto não.", segundo)

    def test_outra_extensao_lanca_um_subagente_por_codigo(self):
        self.grava(".config/opencode/modelos.json", json.dumps({"opus": "falso/outro"}))
        self.grava(self.agent / "models.json", json.dumps({"providers": {"falso": {
            "baseUrl": self.provedor.url, "apiKey": "nada", "api": "openai-completions",
            "models": [{"id": "m"}, {"id": "outro"}]}}}))
        self.grava(self.agent / "extensions" / "chama" / "index.ts", """
            import { lancarSubagente } from "%s"
            export default function (pi) {
              pi.on("input", async (event, ctx) => {
                if (event.text !== "chama") return
                const base = { ctx, descricao: "por código" }
                const feito = await lancarSubagente(pi, { ...base, tarefa: "FILHA por codigo", modelo: "opus" })
                const nao = await lancarSubagente(pi, { ...base, tarefa: "x", agente: "general-purpose" })
                  .catch((error) => error.message)
                return { action: "transform", text: "RECEBI " + feito.texto + " / " + nao }
              })
            }
        """ % (EXTENSAO / "pedir.ts"))
        self.filha = ["RELATORIO-DO-CODIGO"]
        self.pi("-p", "--no-session", "chama")
        (filha,) = self.da_filha()
        self.assertEqual(filha["model"], "outro")
        recebido = textos(self.da_principal()[0]["messages"], "user")
        self.assertIn("RECEBI RELATORIO-DO-CODIGO / Barrado pela regra Agent(general-purpose)", recebido)

    def test_o_hook_que_nao_se_roda_recusa(self):
        self.grava("proj/.claude/agents/preso.md", agente("preso", (
            "hooks:\n  PreToolUse:\n    - hooks:\n        - type: command\n          command: 'exit 0'\n")))
        self.confia()
        copia = self.tmp / "repo" / "agents"
        shutil.copytree(PKG, copia, ignore=shutil.ignore_patterns("tests", "skills", "mods", "bateria", "__pycache__"))
        for nome in self.extensoes:
            link = self.agent / "extensions" / nome
            link.unlink()
            link.symlink_to(copia / "pi" / "extensions" / nome)
        (copia / "pi" / "extensions" / "travas" / "adaptador.py").write_text("raise SystemExit(1)\n")
        self.principal = [self.pede_agente(tipo="preso")]
        self.filha = [("write", {"path": "x.txt", "content": "x"}), "fim"]
        self.pi("-p", "--no-session", "lance")
        self.assertIn("O hook do agente não rodou", self.lidos(self.da_filha()[-1]))
        self.assertFalse((self.proj / "x.txt").exists())


if __name__ == "__main__":
    unittest.main()
