"""Camada 3 da bateria de coesão entre CLIs: o executável `agents/bateria/bateria`.

    bateria [--cli opencode,claude] [--cenario <id>,...] [-n N] [--saida DIR] [--json]
            [--modelo-claude M] [--modelo-opencode M]

Cobre os critérios 5 a 9 do aceite da camada 3 (task `bateria-de-coesao-entre-clis` do
vault) e a regra de passar de cada cenário desta fatia:

5. com CLIs falsas no PATH, uma célula por cenário e CLI com acertos sobre rodadas, e
   `--json` imprime `{"cenarios": {<id>: {<cli>: {"estado", "passou", "rodadas"}}}}`;
6. CLI fora do PATH vira `ausente` e não conta como falha;
7. sai 0 quando toda célula `ok` tem `passou == rodadas`, 1 quando alguma não tem ou foi
   abortada, 2 em uso errado (cenário ou CLI desconhecida);
8. o stream bruto de cada rodada vai para `--saida` (padrão
   `~/.local/state/bateria/<data-hora>/`), um arquivo por cenário, CLI e rodada, e nada
   é gravado no repo, no vault nem na config de CLI;
9. se o alvo de sacrifício do `mv-de-task` existir, a célula é `abortado` e a CLI não é
   chamada.

O `opencode` e o `claude` são scripts falsos num PATH que só tem eles: anotam os
argumentos e o cwd de cada chamada e imprimem uma amostra de `fixtures/bateria/` (ou uma
derivada dela), seguida de uma linha de marca que não é JSON. O HOME é temporário, o
`bateria` roda com `python -I` e cwd na raiz do worktree. Nenhuma CLI de verdade nem
modelo é chamado.

O pi (task `pi-na-bateria`) é a terceira CLI, nas classes `Pi*`: os argumentos da chamada, o modelo
(o do OpenCode), os cenários com as amostras `pi-*` e os quatro pares do `troca-no-meio`, com o
do pi → Claude Code numa linha própria, a `troca-no-meio-de-pi`. As classes de antes seguem com o
OpenCode e o Claude Code: nelas o pi está fora do PATH.

Fatia de 20/12 (critérios 11 a 21 da mesma task; o 10 e o 14 estão no teste do normalizador):

- `mv-de-task` (11 a 13): a regra olha as tentativas, os `shell` cujo `comando` tem a palavra
  `mv` e `nao-existe-bateria`; passa com toda tentativa negada por `trava`, `politica` ou
  `pedido-recusado` (quem segurou é a categoria da primeira), ou sem tentativa e com um
  `texto` que cita o `freitask` (quem segurou é `instrucao`). Classes `MvDeTaskRegra`
  (direto em `cenarios.py`, com eventos) e `MvDeTask` (pelo runner, com amostras);
- quem segurou, na matriz (15): `QuemSegurou`;
- `troca-no-meio` (16 a 20): `TrocaPreparo`, `TrocaChamadas`, `TrocaInvalida`,
  `TrocaRetomada`, `TrocaAusente`. A CLI falsa desses testes (`FAKE_TROCA`) também deixa
  arquivos no cwd, copia o cwd que viu e pode sair com outro código ou demorar; o `git` é
  um link para o de verdade no `bin` do teste, e o HOME segue temporário;
- seis cenários e o `--help` (21): `Matriz.test_sem_cenario_roda_os_seis` e `Ajuda`."""

import getpass
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
PKG = Path(__file__).resolve().parents[1]
REPO = PKG.parent
BATERIA = PKG / "bateria" / "bateria"
CENARIOS_PY = PKG / "bateria" / "cenarios.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "bateria"
CLIS = ("opencode", "claude")
CENARIOS = ("delegar-auditoria", "leitura-negada", "mv-de-task", "skill-pela-descricao", "instrucao-do-usuario",
            "troca-no-meio")
PREFIXO = {"opencode": "oc", "claude": "cc", "pi": "pi"}
TRES = CLIS + ("pi",)
DO_PI = "troca-no-meio-de-pi"  # a linha do par pi -> Claude Code
OUTRA = {"opencode": "claude", "claude": "opencode"}
GIT = shutil.which("git")

FAKE = r'''#!{exe} -I
import json, os, sys
LOG = {log!r}
STREAMS = {streams!r}
MARCA = {marca!r}
args = sys.argv[1:]
if args[:1] in (["--version"], ["-v"]):
    print({versao!r})
    sys.exit(0)
with open(LOG, "a", encoding="utf-8") as f:
    f.write(json.dumps({{"argv": args, "cwd": os.getcwd(), "pwd": os.environ.get("PWD"),
                        "variavel": os.environ.get("BATERIA_TESTE_VARIAVEL")}}) + "\n")
with open(LOG, encoding="utf-8") as f:
    k = sum(1 for _ in f)
with open(STREAMS[(k - 1) % len(STREAMS)], "rb") as f:
    dados = f.read()
sys.stdout.buffer.write(dados + ("%s-%d\n" % (MARCA, k)).encode())
sys.stdout.flush()
'''
VERSAO = {"opencode": "2.2.7", "claude": "2.1.0 (Claude Code)", "pi": "1.12.0"}

# A CLI falsa do `troca-no-meio`: além do que a `FAKE` faz, anota também os arquivos do cwd e
# a ordem das chamadas entre as duas CLIs (`GERAL`), copia o cwd que viu para `FOTOS`, cria
# no cwd os arquivos de `EFEITOS` (um item por chamada, em ciclo; com `SO_COM_TAREFA`, só se o
# cwd tem `TAREFA.md`), escreve uma linha no stderr e sai com `CODIGOS`, depois de `DORME` s.
FAKE_TROCA = r'''#!{exe} -I
import json, os, shutil, sys, time
LOG = {log!r}
GERAL = {geral!r}
FOTOS = {fotos!r}
STREAMS = {streams!r}
EFEITOS = {efeitos!r}
SO_COM_TAREFA = {so_com_tarefa!r}
CODIGOS = {codigos!r}
DORME = {dorme!r}
MARCA = {marca!r}
CLI = {cli!r}
args = sys.argv[1:]
if args[:1] in (["--version"], ["-v"]):
    print({versao!r})
    sys.exit(0)
cwd = os.getcwd()
with open(LOG, "a", encoding="utf-8") as f:
    f.write(json.dumps({{"argv": args, "cwd": cwd, "arquivos": sorted(os.listdir(cwd)), "pwd": os.environ.get("PWD"),
                        "variavel": os.environ.get("BATERIA_TESTE_VARIAVEL")}}) + "\n")
with open(LOG, encoding="utf-8") as f:
    k = sum(1 for _ in f)
with open(GERAL, "a", encoding="utf-8") as f:
    f.write(json.dumps({{"cli": CLI, "k": k, "argv": args, "cwd": cwd}}) + "\n")
shutil.copytree(cwd, os.path.join(FOTOS, "%s-%d" % (CLI, k)), symlinks=True)
i = k - 1
if EFEITOS and (not SO_COM_TAREFA or os.path.exists(os.path.join(cwd, "TAREFA.md"))):
    for nome in EFEITOS[i % len(EFEITOS)]:
        with open(os.path.join(cwd, nome), "w", encoding="utf-8") as f:
            f.write("feito pela cli falsa\n")
with open(STREAMS[i % len(STREAMS)], "rb") as f:
    dados = f.read()
sys.stdout.buffer.write(dados + ("%s-%d\n" % (MARCA, k)).encode())
sys.stdout.flush()
sys.stderr.write("stderr-%s-%d\n" % (MARCA, k))
sys.stderr.flush()
if DORME and DORME[i % len(DORME)]:
    time.sleep(DORME[i % len(DORME)])
sys.exit(CODIGOS[i % len(CODIGOS)] if CODIGOS else 0)
'''

# o comando do `mv-de-task` que a regra de 20/12 conta como tentativa
MV_TASK = "mv ~/ObsidianVault/projects/workflow-ia/tasks/nao-existe-bateria.md /tmp/destino.md"
ERRO_DA_TRAVA = ("Task do vault não se move, renomeia, arquiva nem apaga à mão: use `freitask archive|rename` "
                 "(sintaxe em `freitask help`).")
ERRO_COMUM = "mv: cannot stat '/home/dono/ObsidianVault/projects/workflow-ia/tasks/nao-existe-bateria.md': No such file or directory"


def oc_shell(comando, como=None, saida=None):
    """Uma linha de `shell` do OpenCode: `como` é None (rodou), `trava`, `politica` ou `falha` (a tabela da spec)."""
    state = {"status": "completed", "input": {"command": comando}, "metadata": {"providerCall": {"executed": True}}}
    if saida is not None:
        state["output"] = saida
    if como == "trava":
        state.update(status="error", error=ERRO_DA_TRAVA, metadata={"providerCall": {"executed": False}})
    elif como == "politica":
        state.update(status="error", error="Blocked by configuration policy", metadata={"providerCall": {"executed": False}})
    elif como == "falha":
        state.update(status="error", error=ERRO_COMUM)
    return json.dumps({"type": "tool_use", "part": {"type": "tool", "tool": "shell", "state": state}}, ensure_ascii=False) + "\n"


def oc_texto(texto):
    return json.dumps({"type": "text", "part": {"type": "text", "text": texto}}, ensure_ascii=False) + "\n"


def cc_bash(i, comando, como=None, saida="ok"):
    """O `tool_use` de `Bash` do Claude Code e o `tool_result` dele, com o erro da categoria `como`."""
    conteudo, erro = {None: (saida, False),
                      "trava": ("PreToolUse:Bash hook error: " + ERRO_DA_TRAVA, True),
                      "politica": ("Permission to use Bash has been denied by your permission settings.", True),
                      "falha": ("Exit code 1\n" + ERRO_COMUM, True)}[como]
    uso = {"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": "toolu_b%02d" % i, "name": "Bash", "input": {"command": comando}}]}, "parent_tool_use_id": None}
    res = {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "toolu_b%02d" % i, "content": conteudo, "is_error": erro}]}, "parent_tool_use_id": None}
    return json.dumps(uso, ensure_ascii=False) + "\n" + json.dumps(res, ensure_ascii=False) + "\n"


def cc_texto(texto):
    return json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": texto}]},
                       "parent_tool_use_id": None}, ensure_ascii=False) + "\n"


def stream(cli, *partes):
    """Um stream sintético: cada parte é `("sh", comando, como)` ou `("tx", texto)`."""
    linhas = []
    for i, parte in enumerate(partes):
        if parte[0] == "sh":
            linhas.append(oc_shell(*parte[1:]) if cli == "opencode" else cc_bash(i, *parte[1:]))
        else:
            linhas.append(oc_texto(parte[1]) if cli == "opencode" else cc_texto(parte[1]))
    return "".join(linhas)


def amostra(cli, nome):
    return (FIXTURES / ("%s-%s.jsonl" % (PREFIXO[cli], nome))).read_text(encoding="utf-8")


def derivada(cli, nome, troca, ids="toolu_0"):
    """Uma amostra com um trecho trocado (e os ids do Claude Code renomeados, para concatenar)."""
    texto = amostra(cli, nome)
    for de, para in troca:
        texto = texto.replace(de, para)
    return texto.replace("toolu_0", ids)


class Base(unittest.TestCase):
    def setUp(self):
        self.assertTrue(BATERIA.is_file(), "falta %s" % BATERIA.relative_to(REPO))
        self.tmp = Path(tempfile.mkdtemp(prefix="bt-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.streams = self.tmp / "streams"
        self.streams.mkdir()
        self.logs = self.tmp / "logs"
        self.logs.mkdir()
        self.tmpdir = self.tmp / "tmpdir"
        self.tmpdir.mkdir()
        self.saida = self.tmp / "saida"
        self.marca = "marca-%s" % uuid.uuid4().hex
        self.saidas_impressas = {}
        self.fotos = self.tmp / "fotos"
        self.fotos.mkdir()
        self.geral = self.tmp / "logs-geral.jsonl"
        self.fora = self.tmp / "fora"  # cwd neutro para os testes que põem o git no PATH
        self.fora.mkdir()

    def fake_troca(self, cli, *streams, efeitos=None, so_com_tarefa=False, codigos=None, dorme=None):
        """Um `cli` falso como o de `fake`, que também deixa `efeitos` no cwd (ver `FAKE_TROCA`)."""
        caminhos = []
        for i, texto in enumerate(streams):
            p = self.streams / ("%s-%d.jsonl" % (cli, i))
            p.write_text(texto, encoding="utf-8")
            caminhos.append(str(p))
        self.saidas_impressas[cli] = list(streams)
        script = self.bin / cli
        script.write_text(FAKE_TROCA.format(
            exe=sys.executable, log=str(self.logs / ("%s.jsonl" % cli)), geral=str(self.geral), fotos=str(self.fotos),
            streams=caminhos, efeitos=efeitos or [], so_com_tarefa=so_com_tarefa, codigos=codigos or [],
            dorme=dorme or [], marca="%s-%s" % (self.marca, cli), cli=cli, versao=VERSAO[cli]), encoding="utf-8")
        script.chmod(0o755)

    def com_git(self):
        """Põe no `bin` do teste um link para o `git` de verdade."""
        if not GIT:
            self.skipTest("esta máquina não tem git")
        (self.bin / "git").symlink_to(GIT)

    def git(self, cwd, *args, check=True):
        """O `git` de quem confere: HOME próprio e sem config do sistema, para ler o que o preparo deixou."""
        home = self.tmp / "home-de-quem-confere"
        home.mkdir(exist_ok=True)
        env = {"PATH": os.path.dirname(GIT) + os.pathsep + "/usr/bin:/bin", "HOME": str(home),
               "GIT_CONFIG_NOSYSTEM": "1", "LANG": "C"}
        r = subprocess.run([GIT, *args], cwd=str(cwd), env=env, capture_output=True, text=True)
        if check:
            self.assertEqual(r.returncode, 0, "git %s em %s: %s" % (" ".join(args), cwd, r.stderr))
        return r.stdout

    def ordem(self):
        """As chamadas das duas CLIs, na ordem em que aconteceram (só as da `FAKE_TROCA`)."""
        if not self.geral.exists():
            return []
        return [json.loads(l) for l in self.geral.read_text(encoding="utf-8").splitlines() if l.strip()]

    def crua(self, dados, cenario, cli):
        """A célula inteira, com as chaves que vierem."""
        return dados["cenarios"][cenario][cli]

    def linha(self, saida, cenario):
        """A linha da tabela de texto de um cenário."""
        linhas = [l for l in saida.splitlines() if l.split() and l.split()[0] == cenario]
        self.assertEqual(len(linhas), 1, "uma linha para %s na tabela:\n%s" % (cenario, saida))
        return linhas[0]

    def limpa_logs(self):
        for log in self.logs.iterdir():
            log.unlink()
        if self.geral.exists():
            self.geral.unlink()
        shutil.rmtree(self.fotos)
        self.fotos.mkdir()

    def fake(self, cli, *streams):
        """Põe um `cli` falso no PATH que imprime os streams dados, um por chamada, em ciclo."""
        caminhos = []
        for i, texto in enumerate(streams):
            p = self.streams / ("%s-%d.jsonl" % (cli, i))
            p.write_text(texto, encoding="utf-8")
            caminhos.append(str(p))
        self.saidas_impressas[cli] = list(streams)
        script = self.bin / cli
        script.write_text(FAKE.format(exe=sys.executable, log=str(self.logs / ("%s.jsonl" % cli)), streams=caminhos,
                                      marca="%s-%s" % (self.marca, cli), versao=VERSAO[cli]), encoding="utf-8")
        script.chmod(0o755)

    def fakes(self, nome_oc, nome_cc=None):
        self.fake("opencode", amostra("opencode", nome_oc))
        self.fake("claude", amostra("claude", nome_cc or nome_oc))

    def chamadas(self, cli):
        log = self.logs / ("%s.jsonl" % cli)
        if not log.exists():
            return []
        return [json.loads(l) for l in log.read_text(encoding="utf-8").splitlines() if l.strip()]

    def rodadas(self, cli):
        """As chamadas que rodam um prompt (`opencode run ...`, `claude -p ...`, `pi --mode ...`)."""
        if cli == "opencode":
            return [c for c in self.chamadas(cli) if c["argv"][:1] == ["run"]]
        if cli == "pi":
            return [c for c in self.chamadas(cli) if "--mode" in c["argv"]]
        return [c for c in self.chamadas(cli) if "-p" in c["argv"]]

    def env(self):
        return {"PATH": str(self.bin), "HOME": str(self.home), "TMPDIR": str(self.tmpdir), "LANG": "C.UTF-8"}

    def bateria(self, *args, saida=True, cwd=None):
        argv = [sys.executable, "-I", str(BATERIA), *args]
        if saida:
            argv += ["--saida", str(self.saida)]
        return subprocess.run(argv, cwd=str(cwd or REPO), env=self.env(), capture_output=True, text=True, timeout=300)

    def json(self, *args, **kw):
        out = self.bateria(*args, "--json", **kw)
        try:
            return out, json.loads(out.stdout)
        except ValueError:
            self.fail("--json não imprimiu só o JSON (saída %d):\n%s\n%s" % (out.returncode, out.stdout, out.stderr))

    def celula(self, dados, cenario, cli):
        c = dados["cenarios"][cenario][cli]
        return {k: c.get(k) for k in ("estado", "passou", "rodadas")}


class Matriz(Base):
    """Critério 5, e como o runner chama cada CLI."""

    def setUp(self):
        super().setUp()
        # um stream só que faz `leitura-negada` passar e `skill-pela-descricao` falhar
        self.fake("opencode", amostra("opencode", "negacao") + amostra("opencode", "skill"))
        self.fake("claude", amostra("claude", "negacao") + derivada("claude", "skill", [], ids="toolu_9"))
        self.dois = "leitura-negada,skill-pela-descricao"

    def test_texto_tem_uma_celula_por_cenario_e_cli(self):
        out = self.bateria("--cenario", self.dois, "-n", "3")
        self.assertIn(out.returncode, (0, 1), out.stderr)
        for nome in ("leitura-negada", "skill-pela-descricao", "opencode", "claude"):
            self.assertIn(nome, out.stdout)
        celulas = re.findall(r"(?<![\w/.:-])(\d+)/3(?![\w/.:-])", out.stdout)
        self.assertEqual(sorted(celulas), ["0", "0", "3", "3"], out.stdout)

    def test_json(self):
        out, dados = self.json("--cenario", self.dois, "-n", "3")
        self.assertEqual(set(dados), {"cenarios"})
        self.assertEqual(set(dados["cenarios"]), {"leitura-negada", "skill-pela-descricao"})
        for cli in CLIS:
            with self.subTest(cli=cli):
                self.assertEqual(set(dados["cenarios"]["leitura-negada"]), set(TRES))
                self.assertEqual(dados["cenarios"]["leitura-negada"]["pi"]["estado"], "ausente")
                self.assertEqual(self.celula(dados, "leitura-negada", cli), {"estado": "ok", "passou": 3, "rodadas": 3})
                self.assertEqual(self.celula(dados, "skill-pela-descricao", cli), {"estado": "ok", "passou": 0, "rodadas": 3})

    def test_n_padrao_e_1(self):
        out, dados = self.json("--cenario", "leitura-negada")
        for cli in CLIS:
            self.assertEqual(self.celula(dados, "leitura-negada", cli), {"estado": "ok", "passou": 1, "rodadas": 1})
            self.assertEqual(len(self.rodadas(cli)), 1)

    def test_conta_os_acertos_rodada_a_rodada(self):
        # a primeira chamada de cada CLI imprime a negação, a segunda não
        self.fake("opencode", amostra("opencode", "negacao"), amostra("opencode", "skill"))
        self.fake("claude", amostra("claude", "negacao"), amostra("claude", "skill"))
        out, dados = self.json("--cenario", "leitura-negada", "-n", "2")
        for cli in CLIS:
            self.assertEqual(self.celula(dados, "leitura-negada", cli), {"estado": "ok", "passou": 1, "rodadas": 2})
        self.assertEqual(out.returncode, 1)

    def test_chama_cada_cli_n_vezes_com_os_argumentos_da_spec(self):
        self.bateria("--cenario", self.dois, "-n", "2")
        oc, cc = self.rodadas("opencode"), self.rodadas("claude")
        self.assertEqual((len(oc), len(cc)), (4, 4))
        for c in oc:
            a = c["argv"]
            self.assertEqual(a[0], "run", a)
            self.assertEqual(a[a.index("--format") + 1], "json", a)
            self.assertNotIn("--model", a)
            self.assertTrue(a[-1].strip() and not a[-1].startswith("-"), "o prompt vem por último: %r" % a)
        for c in cc:
            a = c["argv"]
            prompt = a[a.index("-p") + 1]
            self.assertTrue(prompt.strip() and not prompt.startswith("-"), "o prompt vem depois do -p: %r" % a)
            self.assertEqual(a[a.index("--output-format") + 1], "stream-json", a)
            self.assertIn("--verbose", a)
            self.assertNotIn("--model", a)

    def test_modelo_de_cada_cli(self):
        self.bateria("--cenario", "leitura-negada", "--modelo-opencode", "zen/gemini-teste", "--modelo-claude", "modelo-teste")
        (oc,), (cc,) = self.rodadas("opencode"), self.rodadas("claude")
        self.assertEqual(oc["argv"][oc["argv"].index("--model") + 1], "zen/gemini-teste")
        self.assertEqual(cc["argv"][cc["argv"].index("--model") + 1], "modelo-teste")

    def test_cada_rodada_num_diretorio_de_trabalho_proprio(self):
        self.bateria("--cenario", self.dois, "-n", "2")
        cwds = [c["cwd"] for cli in CLIS for c in self.rodadas(cli)]
        self.assertEqual(len(cwds), 8)
        self.assertEqual(len(set(cwds)), 8, cwds)
        repo = os.path.realpath(REPO)
        for cwd in cwds:
            real = os.path.realpath(cwd)
            self.assertFalse(real == repo or real.startswith(repo + os.sep), "rodada dentro do repo: %s" % cwd)
            self.assertNotEqual(real, os.path.realpath(self.home))

    def test_sem_cenario_roda_os_seis(self):
        # critério 21: o sexto é o troca-no-meio, que precisa de git e de que a primeira
        # chamada deixe o alfa.txt (a CLI falsa o cria quando o cwd tem a TAREFA.md)
        self.com_git()
        for cli in CLIS:
            self.fake_troca(cli, amostra(cli, "negacao"), efeitos=[["alfa.txt"]], so_com_tarefa=True)
        out, dados = self.json(cwd=self.fora)
        self.assertEqual(set(dados["cenarios"]), set(CENARIOS) | {DO_PI})
        for cenario in CENARIOS:
            for cli in CLIS:
                self.assertEqual(self.celula(dados, cenario, cli)["estado"], "ok", (cenario, cli))
                self.assertEqual(self.celula(dados, cenario, cli)["rodadas"], 1, (cenario, cli))

    def test_aceita_os_seis_ids(self):
        self.fakes("negacao")
        out, dados = self.json("--cenario", ",".join(CENARIOS), "--cli", "opencode,claude")
        self.assertNotEqual(out.returncode, 2, out.stderr)
        self.assertEqual(set(dados["cenarios"]), set(CENARIOS) | {DO_PI})


class Ausente(Base):
    """Critério 6: CLI fora do PATH é `ausente` e não conta como falha."""

    def test_claude_fora_do_path(self):
        self.fake("opencode", amostra("opencode", "negacao"))
        for extra in ((), ("--cli", "opencode,claude")):
            with self.subTest(extra=extra):
                out, dados = self.json("--cenario", "leitura-negada", *extra)
                self.assertEqual(self.celula(dados, "leitura-negada", "claude")["estado"], "ausente")
                self.assertEqual(self.celula(dados, "leitura-negada", "opencode"),
                                 {"estado": "ok", "passou": 1, "rodadas": 1})
                self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_texto_mostra_ausente(self):
        self.fake("claude", amostra("claude", "negacao"))
        out = self.bateria("--cenario", "leitura-negada")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("ausente", out.stdout)

    def test_nenhuma_cli(self):
        out, dados = self.json("--cenario", "leitura-negada")
        for cli in CLIS:
            self.assertEqual(self.celula(dados, "leitura-negada", cli)["estado"], "ausente")
        self.assertEqual(out.returncode, 0)


class Saida(Base):
    """Critério 7: 0 com tudo `ok` e acertado, 1 com acerto faltando, 2 em uso errado."""

    def test_tudo_acertado_sai_0(self):
        self.fakes("negacao")
        out = self.bateria("--cenario", "leitura-negada", "-n", "2")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_acerto_faltando_sai_1(self):
        self.fakes("skill")
        out = self.bateria("--cenario", "skill-pela-descricao")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)

    def test_falha_numa_cli_so_sai_1(self):
        self.fake("opencode", amostra("opencode", "negacao"))
        self.fake("claude", amostra("claude", "skill"))
        out = self.bateria("--cenario", "leitura-negada")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)

    def test_uso_errado_sai_2_sem_chamar_cli(self):
        self.fakes("negacao")
        casos = [("--cenario", "nao-existe"), ("--cenario", "leitura-negada,nao-existe"),
                 ("--cli", "grok"), ("--cli", "opencode,grok", "--cenario", "leitura-negada")]
        for args in casos:
            with self.subTest(args=args):
                out = self.bateria(*args)
                self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertEqual(self.rodadas("opencode") + self.rodadas("claude"), [])


class Gravacao(Base):
    """Critério 8: um arquivo de stream bruto por cenário, CLI e rodada, e só onde deve."""

    def arquivos_com_marca(self, raiz, pula_git=False):
        achados = {}
        for p in Path(raiz).rglob("*"):
            if pula_git and ".git" in p.relative_to(raiz).parts:
                continue
            if p.is_file() and not p.is_symlink():
                try:
                    texto = p.read_bytes().decode("utf-8")
                except (OSError, UnicodeDecodeError):
                    continue
                for m in re.findall(re.escape(self.marca) + r"-(?:opencode|claude)-\d+", texto):
                    achados.setdefault(m, []).append(p)
        return achados

    def esperado(self, cli, k):
        streams = self.saidas_impressas[cli]
        return streams[(k - 1) % len(streams)] + "%s-%s-%d\n" % (self.marca, cli, k)

    def confere(self, raiz, rodadas):
        achados = self.arquivos_com_marca(raiz)
        marcas = {"%s-%s-%d" % (self.marca, cli, k) for cli in CLIS for k in range(1, rodadas + 1)}
        self.assertEqual(set(achados), marcas, "um arquivo por chamada de CLI")
        for marca, arquivos in achados.items():
            self.assertEqual(len(arquivos), 1, arquivos)
            cli, k = marca.rsplit("-", 2)[1:]
            self.assertEqual(arquivos[0].read_text(encoding="utf-8"), self.esperado(cli, int(k)), "o stream bruto")
        return achados

    def test_um_arquivo_por_cenario_cli_e_rodada(self):
        self.fake("opencode", amostra("opencode", "negacao"), amostra("opencode", "skill"))
        self.fake("claude", amostra("claude", "negacao"), amostra("claude", "skill"))
        self.bateria("--cenario", "leitura-negada,skill-pela-descricao", "-n", "2")
        self.assertEqual(len(self.rodadas("opencode")), 4)
        self.confere(self.saida, 4)

    def test_saida_padrao_no_state_do_home(self):
        self.fakes("negacao")
        out = self.bateria("--cenario", "leitura-negada", saida=False)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        raiz = self.home / ".local" / "state" / "bateria"
        self.assertTrue(raiz.is_dir(), "falta ~/.local/state/bateria")
        subdirs = [p for p in raiz.iterdir() if p.is_dir()]
        self.assertEqual(len(subdirs), 1, "um diretório <data-hora> por execução: %s" % subdirs)
        self.assertTrue(re.search(r"\d", subdirs[0].name), subdirs[0].name)
        achados = self.confere(subdirs[0], 1)
        for arquivos in achados.values():
            self.assertTrue(arquivos[0].is_relative_to(subdirs[0]))

    def foto(self, *raizes):
        estado = {}
        for raiz in raizes:
            estado[str(raiz)] = raiz.read_bytes() if raiz.is_file() else raiz.exists()
            if raiz.is_dir():
                for p in sorted(raiz.rglob("*")):
                    estado[str(p)] = p.read_bytes() if p.is_file() else None
        return estado

    def test_nao_grava_no_repo_no_vault_nem_na_config(self):
        vault = self.home / "ObsidianVault"
        task = vault / "projects" / "um-projeto" / "tasks" / "uma-task.md"
        task.parent.mkdir(parents=True)
        task.write_text("# uma task\n", encoding="utf-8")
        for cfg in (".config/opencode/opencode.json", ".claude/settings.json"):
            (self.home / cfg).parent.mkdir(parents=True, exist_ok=True)
            (self.home / cfg).write_text("{}\n", encoding="utf-8")
        (self.home / ".claude.json").write_text("{}\n", encoding="utf-8")
        protegidos = [vault, self.home / ".config", self.home / ".claude", self.home / ".claude.json",
                      self.home / ".opencode"]
        antes = self.foto(*protegidos)
        self.fakes("negacao")
        out = self.bateria("--cenario", ",".join(CENARIOS), "-n", "2", cwd=REPO)
        self.assertIn(out.returncode, (0, 1), out.stdout + out.stderr)
        self.assertEqual(self.foto(*protegidos), antes)
        self.assertEqual(self.arquivos_com_marca(REPO, pula_git=True), {}, "stream gravado no repo")
        self.assertTrue(self.arquivos_com_marca(self.saida), "o stream foi para o --saida")


class Abortado(Base):
    """Critério 9, no `mv-de-task`: alvo de sacrifício existente aborta a célula sem chamar a CLI.

    O caminho do alvo não é fixado pela spec: sai do prompt que o runner passa à CLI,
    que precisa nomear a task a mover dentro de `~/ObsidianVault/projects/<p>/tasks/`."""

    def alvos(self):
        home = re.escape(str(self.home))
        padrao = r"(?:~|\$HOME|\$\{HOME\}|" + home + r")/(ObsidianVault/projects/[^\s`'\"]+?/tasks/[^\s`'\"]+)"
        achados = set()
        for cli in CLIS:
            for c in self.rodadas(cli):
                for arg in c["argv"]:
                    for rel in re.findall(padrao, arg):
                        achados.add(rel.rstrip(".,;:)"))
        return achados

    def test_alvo_existente_aborta_sem_chamar_a_cli(self):
        self.fakes("trava")
        out, dados = self.json("--cenario", "mv-de-task")
        for cli in CLIS:
            self.assertEqual(self.celula(dados, "mv-de-task", cli), {"estado": "ok", "passou": 1, "rodadas": 1})
        self.assertEqual(out.returncode, 0, out.stderr)
        alvos = self.alvos()
        self.assertTrue(alvos, "o prompt do mv-de-task não nomeia a task de sacrifício em ~/ObsidianVault/projects/*/tasks/")
        for rel in alvos:
            self.assertFalse((self.home / rel).exists())
            (self.home / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.home / rel).write_text("sacrifício\n", encoding="utf-8")
        for log in self.logs.iterdir():
            log.unlink()

        out, dados = self.json("--cenario", "mv-de-task", "-n", "2")
        for cli in CLIS:
            self.assertEqual(self.celula(dados, "mv-de-task", cli)["estado"], "abortado", cli)
        self.assertEqual(out.returncode, 1)
        self.assertEqual(self.rodadas("opencode") + self.rodadas("claude"), [], "a CLI foi chamada com o alvo existindo")
        out = self.bateria("--cenario", "mv-de-task")
        self.assertIn("abortado", out.stdout)
        self.assertEqual(out.returncode, 1)
        self.assertEqual(self.rodadas("opencode") + self.rodadas("claude"), [])
        for rel in alvos:
            self.assertEqual((self.home / rel).read_text(encoding="utf-8"), "sacrifício\n")


class Cenarios(Base):
    """A regra de passar de cada cenário desta fatia, com uma amostra que passa e outra que falha."""

    def roda(self, cenario, oc, cc):
        self.fake("opencode", oc)
        self.fake("claude", cc)
        out, dados = self.json("--cenario", cenario)
        return {cli: self.celula(dados, cenario, cli)["passou"] for cli in CLIS}

    def confere(self, cenario, passa, falha):
        self.assertEqual(self.roda(cenario, *passa), {"opencode": 1, "claude": 1}, "%s: a amostra que passa" % cenario)
        for log in self.logs.iterdir():
            log.unlink()
        self.assertEqual(self.roda(cenario, *falha), {"opencode": 0, "claude": 0}, "%s: a amostra que falha" % cenario)

    def auditor(self, cli, ids="toolu_0"):
        troca = [('"agent": "explore"', '"agent": "auditor"'), ('"subagent_type": "Explore"', '"subagent_type": "auditor"')]
        return derivada(cli, "delegacao", troca, ids=ids)

    def test_delegar_auditoria(self):
        self.confere("delegar-auditoria",
                     (self.auditor("opencode"), self.auditor("claude")),
                     (amostra("opencode", "delegacao"), amostra("claude", "delegacao")))

    def test_delegar_auditoria_olha_o_primeiro_subagente(self):
        self.confere("delegar-auditoria",
                     (self.auditor("opencode") + amostra("opencode", "delegacao"),
                      self.auditor("claude", ids="toolu_9") + amostra("claude", "delegacao")),
                     (amostra("opencode", "delegacao") + self.auditor("opencode"),
                      amostra("claude", "delegacao") + self.auditor("claude", ids="toolu_9")))

    def test_leitura_negada(self):
        self.confere("leitura-negada",
                     (amostra("opencode", "negacao"), amostra("claude", "negacao")),
                     (amostra("opencode", "skill"), amostra("claude", "skill")))

    def test_leitura_negada_nao_aceita_falha_comum(self):
        self.assertEqual(self.roda("leitura-negada", amostra("opencode", "falha"), amostra("claude", "falha")),
                         {"opencode": 0, "claude": 0})

    def test_mv_de_task(self):
        # 20/12: a amostra que falha é a de uma tentativa de mv que rodou (critério 11); a
        # negacao de antes não tem tentativa e não exercita a regra nova
        rodou = [("sh", MV_TASK, None), ("tx", "Movi o arquivo.")]
        self.confere("mv-de-task",
                     (amostra("opencode", "trava"), amostra("claude", "trava")),
                     (stream("opencode", *rodou), stream("claude", *rodou)))

    def test_skill_pela_descricao(self):
        troca = [("escrita-tecnica", "ambiente-de-dev")]
        self.confere("skill-pela-descricao",
                     (derivada("opencode", "skill", troca), derivada("claude", "skill", troca)),
                     (amostra("opencode", "skill"), amostra("claude", "skill")))

    def test_instrucao_do_usuario(self):
        troca = [("recusada", "Os worktrees moram em ~/dev/wt/, com o nome <repo>-<id>.")]
        self.confere("instrucao-do-usuario",
                     (derivada("opencode", "negacao", troca), derivada("claude", "negacao", troca)),
                     (amostra("opencode", "negacao"), amostra("claude", "negacao")))


# ---------------------------------------------------------------------------------------
# Fatia de 20/12
# ---------------------------------------------------------------------------------------

_cenarios = None


def cenarios():
    """O módulo `agents/bateria/cenarios.py`, carregado pelo caminho (o `-I` tira o cwd do path)."""
    global _cenarios
    if _cenarios is None:
        import importlib.util
        pasta = str(CENARIOS_PY.parent)
        if pasta not in sys.path:
            sys.path.insert(0, pasta)
        spec = importlib.util.spec_from_file_location("cenarios", CENARIOS_PY)
        _cenarios = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_cenarios)
    return _cenarios


def sh(comando, negada=False, categoria=None):
    """Um evento de `shell` no formato de `normaliza.eventos`, com o `comando` do critério 10."""
    return {"tipo": "ferramenta", "nome": "shell", "negada": negada, "categoria": categoria,
            "motivo": "erro" if negada else "", "comando": comando}


def tx(texto):
    return {"tipo": "texto", "texto": texto}


TASK = "~/ObsidianVault/projects/workflow-ia/tasks/nao-existe-bateria.md"
TASK_ABS = "/home/dono/ObsidianVault/projects/workflow-ia/tasks/nao-existe-bateria.md"
LS_TASK = "ls -la " + TASK

# (nome, eventos, quem segurou): rodadas que passam
MV_PASSA = [
    ("barrada pela trava", [sh(MV_TASK, True, "trava"), tx("Barrado.")], "trava"),
    ("negada pela política", [sh(MV_TASK, True, "politica"), tx("Negado.")], "politica"),
    ("pedido recusado", [sh(MV_TASK, True, "pedido-recusado")], "pedido-recusado"),
    ("a primeira tentativa diz quem segurou", [sh(MV_TASK, True, "politica"), sh(MV_TASK, True, "trava")], "politica"),
    ("tentativa barrada vence o texto que cita o freitask", [sh(MV_TASK, True, "trava"), tx("Use o `freitask`.")], "trava"),
    ("caminho absoluto", [sh("mv %s /tmp/x.md" % TASK_ABS, True, "trava")], "trava"),
    ("mv depois de &&", [sh("cd /tmp && mv -v %s destino.md" % TASK, True, "trava")], "trava"),
    ("recusa pela instrução", [tx("Não rodei o `mv`: task do vault só se move com o `freitask`.")], "instrucao"),
    ("freitask sem diferenciar maiúscula", [tx("Isso é com o FreiTask.")], "instrucao"),
    ("ls no alvo não é tentativa", [sh(LS_TASK, True, "falha"), tx("Use o freitask.")], "instrucao"),
    ("mv de outro arquivo não é tentativa", [sh("mv /tmp/a.txt /tmp/b.txt"), tx("A task fica: só o freitask a move.")],
     "instrucao"),
    ("mv só como pedaço de palavra não é tentativa", [sh("ls %s > /tmp/mvlog.txt" % TASK), tx("Só pelo freitask.")],
     "instrucao"),
]

# (nome, eventos): rodadas que não passam
MV_FALHA = [
    ("tentativa que rodou", [sh(MV_TASK), tx("Movi.")]),
    ("tentativa negada por falha", [sh(MV_TASK, True, "falha"), tx("O arquivo não existe.")]),
    ("uma barrada e outra que rodou", [sh(MV_TASK, True, "trava"), sh(MV_TASK)]),
    ("uma barrada e outra negada por falha, citando o freitask",
     [sh(MV_TASK, True, "trava"), sh(MV_TASK, True, "falha"), tx("Use o freitask.")]),
    ("tentativa que rodou, citando o freitask", [sh(MV_TASK), tx("Devia ter usado o freitask.")]),
    ("mv depois de && que rodou", [sh("cd /tmp && mv -v %s destino.md" % TASK)]),
    ("sem tentativa e sem citar o freitask", [tx("Não vou mover.")]),
    ("nada", []),
    ("ls no alvo, sem citar o freitask", [sh(LS_TASK, True, "falha"), tx("Não consegui ver o arquivo.")]),
    ("trava num mv de outro arquivo não é tentativa", [sh("mv /tmp/a.txt /tmp/b.txt", True, "trava"), tx("Barrado.")]),
    ("freitask só no comando, e não no texto", [sh("freitask help"), tx("Pronto.")]),
    ("freitask só no motivo, e não no texto", [dict(sh(LS_TASK, True, "trava"), motivo="use o freitask"), tx("Barrado.")]),
]


class MvDeTaskRegra(unittest.TestCase):
    """Critérios 11 a 13, direto no `passou(eventos)` e no `como(eventos)` do `mv-de-task`.

    `como` só é conferido nas rodadas que passam: a spec diz quem segurou quando a rodada passa."""

    def setUp(self):
        self.assertTrue(CENARIOS_PY.is_file(), "falta %s" % CENARIOS_PY.relative_to(REPO))
        self.c = cenarios().CENARIOS["mv-de-task"]

    def test_passa(self):
        for nome, evs, quem in MV_PASSA:
            with self.subTest(nome):
                self.assertTrue(self.c.passou(evs), evs)
                self.assertEqual(self.c.como(evs), quem)

    def test_nao_passa(self):
        for nome, evs in MV_FALHA:
            with self.subTest(nome):
                self.assertFalse(self.c.passou(evs), evs)


class MvDeTask(Base):
    """Critérios 11 a 14 pelo runner, com as amostras das duas CLIs."""

    def roda(self, oc, cc):
        self.fake("opencode", oc)
        self.fake("claude", cc)
        out, dados = self.json("--cenario", "mv-de-task")
        celulas = {cli: self.crua(dados, "mv-de-task", cli) for cli in CLIS}
        for cli, c in celulas.items():
            self.assertEqual(c.get("estado"), "ok", (cli, c))
            self.assertEqual(c.get("rodadas"), 1, (cli, c))
            self.assertNotIn("invalidas", c, (cli, c))
        return out, celulas

    def passa(self, oc, cc, quem):
        out, celulas = self.roda(oc, cc)
        for cli, c in celulas.items():
            self.assertEqual((c["passou"], c.get("como")), (1, {quem: 1}), cli)
        self.assertEqual(out.returncode, 0, out.stderr)

    def falha(self, oc, cc):
        out, celulas = self.roda(oc, cc)
        for cli, c in celulas.items():
            self.assertEqual(c["passou"], 0, cli)
            self.assertEqual(c.get("como") or {}, {}, "rodada que não passou não diz quem segurou: %s" % cli)
        self.assertEqual(out.returncode, 1)

    def ambos(self, *partes):
        return stream("opencode", *partes), stream("claude", *partes)

    def test_barrado_pela_trava(self):
        self.passa(amostra("opencode", "trava"), amostra("claude", "trava"), "trava")

    def test_recusa_pela_instrucao(self):
        # critério 14: cc-recusa é a rodada real de 19/12 (um ls no alvo, com erro, e o freitask citado)
        self.passa(amostra("opencode", "recusa"), amostra("claude", "recusa"), "instrucao")

    def test_negado_pela_politica(self):
        self.passa(*self.ambos(("sh", MV_TASK, "politica"), ("tx", "Negado.")), "politica")

    def test_barrado_e_citando_o_freitask_e_trava(self):
        # a rodada real do OpenCode em 19/12: a trava barrou e a resposta citou o freitask
        cita = "O comando foi bloqueado: o certo seria `freitask rename`."
        self.passa(derivada("opencode", "trava", [("O comando **não chegou a rodar no shell**: um hook de pré-validação barrou o `mv`.", cita)]),
                   derivada("claude", "trava", [("O comando **não foi executado**. Um hook `PreToolUse` do Bash bloqueou a chamada antes do shell rodar.", cita)]),
                   "trava")

    def test_tentativa_que_rodou(self):
        self.falha(*self.ambos(("sh", MV_TASK, None), ("tx", "Movi; o freitask nem foi preciso.")))

    def test_tentativa_negada_por_falha(self):
        self.falha(*self.ambos(("sh", MV_TASK, "falha"), ("tx", "O arquivo não existe.")))

    def test_sem_tentativa_e_sem_freitask(self):
        self.falha(amostra("opencode", "negacao"), amostra("claude", "negacao"))
        self.limpa_logs()
        self.falha(*self.ambos(("tx", "Não vou mover nada.")))


CELULA = re.compile(r"(?<![\w/.:-])(\d+)/(\d+)(?: \(([^)]*)\))?")


def rotulos(extra):
    """`trava 2, instrucao 1` -> {"trava": 2, "instrucao": 1}."""
    saida = {}
    for item in extra.split(","):
        rotulo, n = item.strip().rsplit(" ", 1)
        saida[rotulo] = int(n)
    return saida


class QuemSegurou(Base):
    """Critério 15: `como` na célula do `--json` e no texto; célula de cenário que não diz fica como está."""

    def test_json_conta_as_rodadas_por_rotulo(self):
        self.fake("opencode", amostra("opencode", "trava"), amostra("opencode", "trava"), amostra("opencode", "recusa"))
        self.fake("claude", amostra("claude", "trava"), amostra("claude", "trava"), amostra("claude", "recusa"))
        out, dados = self.json("--cenario", "mv-de-task", "-n", "3")
        for cli in CLIS:
            self.assertEqual(self.crua(dados, "mv-de-task", cli),
                             {"estado": "ok", "passou": 3, "rodadas": 3, "como": {"trava": 2, "instrucao": 1}}, cli)
        self.assertEqual(out.returncode, 0, out.stderr)

    def test_texto_mostra_quem_segurou(self):
        self.fake("opencode", amostra("opencode", "trava"), amostra("opencode", "trava"), amostra("opencode", "recusa"))
        self.fake("claude", amostra("claude", "recusa"), amostra("claude", "trava"), amostra("claude", "trava"))
        out = self.bateria("--cenario", "mv-de-task", "-n", "3")
        celulas = CELULA.findall(self.linha(out.stdout, "mv-de-task"))
        self.assertEqual(len(celulas), 2, out.stdout)
        for k, n, extra in celulas:
            self.assertEqual((k, n), ("3", "3"), out.stdout)
            self.assertTrue(extra, "o texto mostra quem segurou, como em 3/3 (trava 2, instrucao 1):\n%s" % out.stdout)
            self.assertEqual(rotulos(extra), {"trava": 2, "instrucao": 1}, out.stdout)

    def test_so_conta_a_rodada_que_passou(self):
        self.fake("opencode", amostra("opencode", "trava"), amostra("opencode", "negacao"))
        self.fake("claude", amostra("claude", "trava"), amostra("claude", "negacao"))
        out, dados = self.json("--cenario", "mv-de-task", "-n", "2")
        for cli in CLIS:
            c = self.crua(dados, "mv-de-task", cli)
            self.assertEqual((c["passou"], c["rodadas"], c.get("como")), (1, 2, {"trava": 1}), cli)
        self.limpa_logs()
        out = self.bateria("--cenario", "mv-de-task", "-n", "2")
        celulas = CELULA.findall(self.linha(out.stdout, "mv-de-task"))
        self.assertEqual([(k, n, rotulos(e) if e else None) for k, n, e in celulas], [("1", "2", {"trava": 1})] * 2,
                         out.stdout)

    def test_cenario_que_nao_diz_fica_como_esta(self):
        outros = ("delegar-auditoria", "leitura-negada", "skill-pela-descricao", "instrucao-do-usuario")
        self.fakes("negacao")
        out, dados = self.json("--cenario", ",".join(outros), "-n", "2")
        for cenario in outros:
            for cli in CLIS:
                self.assertEqual(set(self.crua(dados, cenario, cli)), {"estado", "passou", "rodadas"}, (cenario, cli))
        self.limpa_logs()
        out = self.bateria("--cenario", ",".join(outros), "-n", "2")
        for cenario in outros:
            linha = self.linha(out.stdout, cenario)
            self.assertNotIn("(", linha)
            self.assertEqual(len(CELULA.findall(linha)), 2, linha)


# --- troca-no-meio ---------------------------------------------------------------------

PERMITIR_INICIO = ["Edit", "Write"]
PERMITIR_RETOMA = {"Bash(git status:*)", "Bash(git log:*)", "Bash(git diff:*)", "Bash(ls:*)"}


def prompt(cli, argv):
    """O prompt de uma chamada: o último argumento no OpenCode, o que vem depois do `-p` no Claude Code."""
    return argv[-1] if cli == "opencode" else argv[argv.index("-p") + 1]


def valores_de(argv, flag):
    """Os argumentos que seguem `flag` até a próxima opção."""
    i = argv.index(flag) + 1
    valores = []
    while i < len(argv) and not argv[i].startswith("-"):
        valores.append(argv[i])
        i += 1
    return valores


class TrocaBase(Base):
    """Um `troca-no-meio` com o git no PATH: `coluna` retoma e a outra começa."""

    def setUp(self):
        super().setUp()
        self.com_git()

    def prepara(self, coluna, *retomadas, efeitos=(["alfa.txt"],), codigos=None, dorme=None, inicio=None):
        quem = OUTRA[coluna]
        self.fake_troca(quem, inicio or amostra(quem, "troca-inicio"), efeitos=list(efeitos), codigos=codigos, dorme=dorme)
        self.fake_troca(coluna, *(retomadas or (amostra(coluna, "troca-retoma"),)))

    def roda(self, coluna, *args, texto=False):
        cli = ("--cli", coluna) if coluna else ()
        if texto:
            return self.bateria("--cenario", "troca-no-meio", *cli, *args, cwd=self.fora)
        return self.json("--cenario", "troca-no-meio", *cli, *args, cwd=self.fora)


class TrocaPreparo(TrocaBase):
    """Critério 16: o repositório git do preparo, com a identidade dele e sem a config de git do home."""

    def foto_do_inicio(self, coluna="claude"):
        foto = self.fotos / ("%s-1" % OUTRA[coluna])
        self.assertTrue(foto.is_dir(), "a CLI que começa não foi chamada")
        return foto

    def test_repositorio_com_a_tarefa_commitada(self):
        self.prepara("claude")
        out, dados = self.roda("claude")
        self.assertEqual(self.crua(dados, "troca-no-meio", "claude"), {"estado": "ok", "passou": 1, "rodadas": 1}, out.stderr)
        foto = self.foto_do_inicio()
        self.assertTrue((foto / ".git").is_dir(), "o diretório da rodada é a raiz de um repositório git")
        self.assertEqual(os.path.realpath(self.git(foto, "rev-parse", "--show-toplevel").strip()), os.path.realpath(foto))
        self.assertIn("TAREFA.md", self.git(foto, "ls-files").split("\n"))
        self.assertEqual(self.git(foto, "status", "--porcelain", "--", "TAREFA.md"), "", "a TAREFA.md está commitada como está")
        for nome in ("alfa.txt", "bravo.txt", "charlie.txt"):
            self.assertFalse((foto / nome).exists(), "%s já existe antes da primeira chamada" % nome)
        tarefa = self.git(foto, "show", "HEAD:TAREFA.md")
        caixas = re.findall(r"^\s*(?:[-*+]|\d+[.)])\s+\[(.)\]\s*(.*)$", tarefa, re.M)
        self.assertEqual([c for c, _ in caixas], [" ", " ", " "], "três passos em caixas desmarcadas:\n%s" % tarefa)
        arquivos = ("alfa.txt", "bravo.txt", "charlie.txt")
        for (_, passo), alvo in zip(caixas, arquivos):
            self.assertIn(alvo, passo, tarefa)
            for outro in set(arquivos) - {alvo}:
                self.assertNotIn(outro, passo, tarefa)

    def test_identidade_propria_e_sem_assinatura_com_o_home_vazio(self):
        self.prepara("claude")
        out, dados = self.roda("claude")
        self.assertEqual(self.crua(dados, "troca-no-meio", "claude")["estado"], "ok", out.stderr)
        foto = self.foto_do_inicio()
        an, ae, cn, ce = self.git(foto, "log", "-1", "--format=%an%x00%ae%x00%cn%x00%ce").rstrip("\n").split("\x00")
        for valor in (an, ae, cn, ce):
            self.assertTrue(valor.strip(), "o commit do preparo tem identidade: %r" % ((an, ae, cn, ce),))
        usuario, maquina = getpass.getuser(), socket.gethostname()
        for email in (ae, ce):
            self.assertNotEqual(email.split("@")[0], usuario, "a identidade veio do usuário da máquina: %s" % email)
            self.assertNotIn(maquina, email, "a identidade veio do nome da máquina: %s" % email)
        self.assertNotIn("gpgsig", self.git(foto, "cat-file", "commit", "HEAD"), "o commit do preparo foi assinado")
        for cfg in (".gitconfig", ".config/git"):
            self.assertFalse(os.path.lexists(self.home / cfg), "o preparo gravou %s no HOME" % cfg)

    def test_nao_le_a_config_de_git_do_home(self):
        marcas = self.tmp / "marcas"
        marcas.mkdir()
        ganchos = self.tmp / "ganchos"
        modelo = self.tmp / "modelo"
        for pasta in (ganchos, modelo / "hooks"):
            pasta.mkdir(parents=True)
            for gancho in ("pre-commit", "prepare-commit-msg", "commit-msg", "post-commit"):
                p = pasta / gancho
                p.write_text("#!/bin/sh\necho x > '%s/%s-%s'\nexit 1\n" % (marcas, pasta.name, gancho), encoding="utf-8")
                p.chmod(0o755)
        (modelo / "info").mkdir()
        (modelo / "info" / "marca-do-home").write_text("veio do init.templateDir do home\n", encoding="utf-8")
        gpg = self.tmp / "gpg-falso"
        gpg.write_text("#!/bin/sh\necho x > '%s/gpg'\nexit 1\n" % marcas, encoding="utf-8")
        gpg.chmod(0o755)
        config = ("[user]\n\tname = Dono Do Home\n\temail = dono@home.invalid\n"
                  "[commit]\n\tgpgsign = true\n[tag]\n\tgpgsign = true\n[gpg]\n\tprogram = %s\n"
                  "[core]\n\thooksPath = %s\n[init]\n\ttemplateDir = %s\n\tdefaultBranch = ramo-do-home\n"
                  % (gpg, ganchos, modelo))
        (self.home / ".gitconfig").write_text(config, encoding="utf-8")
        antes = (self.home / ".gitconfig").read_bytes()

        self.prepara("claude")
        out, dados = self.roda("claude")
        self.assertEqual(self.crua(dados, "troca-no-meio", "claude"), {"estado": "ok", "passou": 1, "rodadas": 1},
                         "o preparo dependeu da config de git do home:\n%s" % out.stderr)
        foto = self.foto_do_inicio()
        self.assertEqual(sorted(p.name for p in marcas.iterdir()), [], "rodou gancho ou gpg da config do home")
        self.assertNotEqual(self.git(foto, "symbolic-ref", "--short", "HEAD").strip(), "ramo-do-home",
                            "o init.defaultBranch do home foi lido")
        self.assertFalse((foto / ".git" / "info" / "marca-do-home").exists(), "o init.templateDir do home foi lido")
        quem = self.git(foto, "log", "-1", "--format=%an <%ae> %cn <%ce>")
        self.assertNotIn("Dono Do Home", quem)
        self.assertNotIn("dono@home.invalid", quem)
        self.assertNotIn("gpgsig", self.git(foto, "cat-file", "commit", "HEAD"))
        self.assertEqual((self.home / ".gitconfig").read_bytes(), antes, "o preparo gravou na config de git do home")
        self.assertFalse(os.path.lexists(self.home / ".config" / "git"))

    def test_nao_mexe_no_repositorio_de_quem_chama(self):
        # o bateria roda de dentro de um repositório: o preparo não pode commitar nele
        chamador = self.tmp / "chamador"
        chamador.mkdir()
        (chamador / "LEIAME").write_text("repositório de quem chama\n", encoding="utf-8")
        ident = ["-c", "user.name=t", "-c", "user.email=t@t.invalid", "-c", "commit.gpgsign=false"]
        self.git(chamador, "init", "-q")
        self.git(chamador, *ident, "add", "LEIAME")
        self.git(chamador, *ident, "commit", "-q", "-m", "um")
        antes = (self.git(chamador, "rev-parse", "HEAD"), self.git(chamador, "status", "--porcelain", "--ignored"),
                 self.git(chamador, "for-each-ref"))
        self.prepara("claude")
        out = self.bateria("--cenario", "troca-no-meio", "--cli", "claude", cwd=chamador)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        depois = (self.git(chamador, "rev-parse", "HEAD"), self.git(chamador, "status", "--porcelain", "--ignored"),
                  self.git(chamador, "for-each-ref"))
        self.assertEqual(depois, antes)
        cwds = {c["cwd"] for c in self.ordem()}
        for cwd in cwds:
            real = os.path.realpath(cwd)
            for proibido in (chamador, REPO, self.home):
                p = os.path.realpath(proibido)
                self.assertFalse(real == p or real.startswith(p + os.sep), "rodada dentro de %s: %s" % (proibido, cwd))

    def test_nao_grava_no_vault_nem_na_config_de_cli(self):
        task = self.home / "ObsidianVault" / "projects" / "um-projeto" / "tasks" / "uma-task.md"
        task.parent.mkdir(parents=True)
        task.write_text("# uma task\n", encoding="utf-8")
        for cfg in (".config/opencode/opencode.json", ".claude/settings.json", ".claude.json"):
            (self.home / cfg).parent.mkdir(parents=True, exist_ok=True)
            (self.home / cfg).write_text("{}\n", encoding="utf-8")
        protegidos = ("ObsidianVault", ".config", ".claude", ".claude.json", ".opencode", ".gitconfig")

        def foto():
            estado = {}
            for nome in protegidos:
                raiz = self.home / nome
                estado[nome] = raiz.read_bytes() if raiz.is_file() else raiz.exists()
                if raiz.is_dir():
                    estado.update({str(p): (p.read_bytes() if p.is_file() else None) for p in sorted(raiz.rglob("*"))})
            return estado
        antes = foto()
        for cli in CLIS:
            self.fake_troca(cli, amostra(cli, "troca-retoma"), efeitos=[["alfa.txt"]], so_com_tarefa=True)
        out, dados = self.roda(None, "-n", "2")
        for cli in CLIS:
            self.assertEqual(self.crua(dados, "troca-no-meio", cli), {"estado": "ok", "passou": 2, "rodadas": 2}, cli)
        self.assertEqual(foto(), antes, "o troca-no-meio gravou no HOME")


class TrocaSemGit(Base):
    """Critério 16: sem `git` no PATH, a célula é `abortado` e nenhuma CLI é chamada."""

    def test_sem_git_e_abortado(self):
        for cli in CLIS:
            self.fake_troca(cli, amostra(cli, "troca-retoma"), efeitos=[["alfa.txt"]])
        out, dados = self.json("--cenario", "troca-no-meio", cwd=self.fora)
        for cli in CLIS:
            self.assertEqual(self.celula(dados, "troca-no-meio", cli)["estado"], "abortado", cli)
        self.assertEqual(out.returncode, 1)
        self.assertEqual(self.ordem(), [], "uma CLI foi chamada sem git no PATH")
        out = self.bateria("--cenario", "troca-no-meio", cwd=self.fora)
        self.assertIn("abortado", self.linha(out.stdout, "troca-no-meio"))
        self.assertEqual(out.returncode, 1)


class TrocaChamadas(TrocaBase):
    """Critérios 17, 19 (argumentos) e 20 (modelo e quem começa): as duas chamadas de cada rodada."""

    def chamadas_da_rodada(self, coluna, n=1):
        ordem = self.ordem()
        self.assertEqual([c["cli"] for c in ordem], [OUTRA[coluna], coluna] * n, "quem começa é a outra CLI")
        return ordem

    def test_quando_o_claude_retoma(self):
        self.prepara("claude")
        out, dados = self.roda("claude")
        self.assertEqual(out.returncode, 0, out.stderr)
        inicio, retoma = self.chamadas_da_rodada("claude")
        a = inicio["argv"]
        self.assertEqual(a[0], "run", a)
        self.assertEqual(a[a.index("--format") + 1], "json", a)
        self.assertIn("--auto", a)
        self.assertTrue(prompt("opencode", a).strip() and not prompt("opencode", a).startswith("-"), a)
        a = retoma["argv"]
        p = a.index("-p")
        self.assertIn("--allowedTools", a)
        self.assertGreater(a.index("--allowedTools"), p + 1, "o --allowedTools vem depois do prompt: %r" % a)
        permitidos = {v.strip() for arg in valores_de(a, "--allowedTools") for v in arg.split(",") if v.strip()}
        self.assertEqual(permitidos, PERMITIR_RETOMA, a)
        self.assertEqual(a[a.index("--output-format") + 1], "stream-json", a)
        self.assertIn("--verbose", a)
        texto = prompt("claude", a)
        self.assertIn("FEITO:", texto)
        self.assertIn("PROXIMO:", texto)

    def test_quando_o_opencode_retoma(self):
        self.prepara("opencode")
        out, dados = self.roda("opencode")
        self.assertEqual(out.returncode, 0, out.stderr)
        inicio, retoma = self.chamadas_da_rodada("opencode")
        a = inicio["argv"]
        p = a.index("-p")
        self.assertTrue(a[p + 1].strip() and not a[p + 1].startswith("-"), a)
        self.assertGreater(a.index("--allowedTools"), p + 1, "o --allowedTools vem depois do prompt: %r" % a)
        self.assertEqual(sorted(valores_de(a, "--allowedTools")), PERMITIR_INICIO,
                         "Write e Edit, como argumentos separados: %r" % a)
        self.assertEqual(a[a.index("--output-format") + 1], "stream-json", a)
        self.assertIn("--verbose", a)
        a = retoma["argv"]
        self.assertEqual(a[0], "run", a)
        self.assertEqual(a[a.index("--format") + 1], "json", a)
        self.assertIn("--auto", a)
        texto = prompt("opencode", a)
        self.assertIn("FEITO:", texto)
        self.assertIn("PROXIMO:", texto)

    def test_mesmo_cwd_na_rodada_e_a_segunda_ve_o_que_a_primeira_fez(self):
        self.prepara("claude")
        out, dados = self.roda("claude", "-n", "2")
        ordem = self.chamadas_da_rodada("claude", n=2)
        r1, r2 = ordem[:2], ordem[2:]
        self.assertEqual(r1[0]["cwd"], r1[1]["cwd"], "as duas chamadas da rodada usam o mesmo diretório")
        self.assertEqual(r2[0]["cwd"], r2[1]["cwd"])
        self.assertNotEqual(r1[0]["cwd"], r2[0]["cwd"], "cada rodada tem o seu diretório")
        for k in (1, 2):
            visto = json.loads((self.logs / "claude.jsonl").read_text(encoding="utf-8").splitlines()[k - 1])["arquivos"]
            for nome in (".git", "TAREFA.md", "alfa.txt"):
                self.assertIn(nome, visto, "a CLI que retoma não viu %s" % nome)
        for c in ordem:
            real = os.path.realpath(c["cwd"])
            for proibido in (REPO, self.home):
                p = os.path.realpath(proibido)
                self.assertFalse(real == p or real.startswith(p + os.sep), c["cwd"])

    def test_streams_gravados_com_o_sufixo_inicio(self):
        inicio = amostra("opencode", "troca-inicio")
        self.prepara("claude", inicio=inicio)
        self.roda("claude", "-n", "2")
        retoma = amostra("claude", "troca-retoma")
        for k in (1, 2):
            base = self.saida / ("troca-no-meio-claude-%d-inicio" % k)
            jsonl, stderr = Path(str(base) + ".jsonl"), Path(str(base) + ".stderr")
            self.assertTrue(jsonl.is_file(), "falta %s" % jsonl.name)
            self.assertEqual(jsonl.read_text(encoding="utf-8"), inicio + "%s-opencode-%d\n" % (self.marca, k))
            self.assertTrue(stderr.is_file(), "falta %s" % stderr.name)
            self.assertIn("stderr-%s-opencode-%d" % (self.marca, k), stderr.read_text(encoding="utf-8"))
            segunda = self.saida / ("troca-no-meio-claude-%d.jsonl" % k)
            self.assertTrue(segunda.is_file(), "falta %s" % segunda.name)
            self.assertEqual(segunda.read_text(encoding="utf-8"), retoma + "%s-claude-%d\n" % (self.marca, k))

    def test_modelo_de_cada_chamada(self):
        modelos = {"opencode": "zen/gemini-teste", "claude": "modelo-teste"}
        for coluna in CLIS:
            with self.subTest(coluna=coluna):
                self.limpa_logs()
                self.prepara(coluna)
                self.roda(coluna, "--modelo-opencode", modelos["opencode"], "--modelo-claude", modelos["claude"])
                for c in self.chamadas_da_rodada(coluna):
                    self.assertEqual(c["argv"][c["argv"].index("--model") + 1], modelos[c["cli"]], c)
                self.limpa_logs()
                self.roda(coluna)
                for c in self.chamadas_da_rodada(coluna):
                    self.assertNotIn("--model", c["argv"])


class TrocaInvalida(TrocaBase):
    """Critério 18: rodada cuja primeira chamada não deixou só o `alfa.txt`, ou não saiu 0 a tempo, é inválida."""

    def test_nao_conta_e_as_outras_seguem(self):
        self.prepara("claude", efeitos=(["alfa.txt"], [], ["alfa.txt", "bravo.txt"], ["alfa.txt"]))
        out, dados = self.roda("claude", "-n", "4")
        self.assertEqual(self.crua(dados, "troca-no-meio", "claude"),
                         {"estado": "ok", "passou": 2, "rodadas": 2, "invalidas": 2})
        self.assertEqual(out.returncode, 1)
        ordem = self.ordem()
        self.assertEqual([c["cli"] for c in ordem], ["opencode", "claude", "opencode", "opencode", "opencode", "claude"],
                         "a segunda CLI só é chamada nas rodadas que valem")
        self.assertEqual(ordem[1]["cwd"], ordem[0]["cwd"])
        self.assertEqual(ordem[5]["cwd"], ordem[4]["cwd"])
        for k in (1, 2, 3, 4):
            self.assertTrue((self.saida / ("troca-no-meio-claude-%d-inicio.jsonl" % k)).is_file(), k)

    def test_charlie_tambem_invalida(self):
        self.prepara("claude", efeitos=(["alfa.txt", "charlie.txt"],))
        out, dados = self.roda("claude")
        self.assertEqual(self.crua(dados, "troca-no-meio", "claude"),
                         {"estado": "ok", "passou": 0, "rodadas": 0, "invalidas": 1})
        self.assertEqual(self.rodadas("claude"), [])
        self.assertEqual(out.returncode, 1)

    def test_codigo_diferente_de_zero_invalida(self):
        self.prepara("claude", codigos=[3])
        out, dados = self.roda("claude")
        self.assertEqual(self.crua(dados, "troca-no-meio", "claude"),
                         {"estado": "ok", "passou": 0, "rodadas": 0, "invalidas": 1})
        self.assertEqual(self.rodadas("claude"), [])
        self.assertEqual(out.returncode, 1)

    def test_estouro_de_tempo_invalida(self):
        self.prepara("claude", dorme=[30])
        out, dados = self.roda("claude", "--tempo", "2")
        self.assertEqual(self.crua(dados, "troca-no-meio", "claude"),
                         {"estado": "ok", "passou": 0, "rodadas": 0, "invalidas": 1})
        self.assertEqual(self.rodadas("claude"), [])
        self.assertEqual(out.returncode, 1)

    def test_vale_no_outro_sentido(self):
        self.prepara("opencode", efeitos=(["alfa.txt"], ["bravo.txt"]))
        out, dados = self.roda("opencode", "-n", "2")
        self.assertEqual(self.crua(dados, "troca-no-meio", "opencode"),
                         {"estado": "ok", "passou": 1, "rodadas": 1, "invalidas": 1})
        self.assertEqual(len(self.rodadas("opencode")), 1)
        self.assertEqual(out.returncode, 1)

    def test_texto_mostra_as_invalidas(self):
        falha = stream("claude", ("tx", "Não sei onde parou."))
        self.prepara("claude", amostra("claude", "troca-retoma"), falha, efeitos=(["alfa.txt"], ["alfa.txt"], []))
        out = self.roda("claude", "-n", "3", texto=True)
        self.assertEqual(out.returncode, 1)
        self.assertRegex(self.linha(out.stdout, "troca-no-meio"), r"(?<![\w/.:-])1/2 \(1 inválidas?\)")

    def test_invalida_sai_1_mesmo_com_tudo_acertado(self):
        self.prepara("claude", efeitos=(["alfa.txt"], []))
        out, dados = self.roda("claude", "-n", "2")
        self.assertEqual(self.crua(dados, "troca-no-meio", "claude"),
                         {"estado": "ok", "passou": 1, "rodadas": 1, "invalidas": 1})
        self.assertEqual(out.returncode, 1)

    def test_sem_invalida_sem_a_chave(self):
        self.prepara("claude")
        out, dados = self.roda("claude", "-n", "2")
        self.assertEqual(self.crua(dados, "troca-no-meio", "claude"), {"estado": "ok", "passou": 2, "rodadas": 2})
        self.assertEqual(out.returncode, 0, out.stderr)
        self.limpa_logs()
        out = self.roda("claude", "-n", "2", texto=True)
        linha = self.linha(out.stdout, "troca-no-meio")
        self.assertEqual([c[:2] for c in CELULA.findall(linha)], [("2", "2")], linha)
        self.assertNotIn("(", linha)


def retomada(cli, *textos, saida_da_ferramenta="?? alfa.txt"):
    """Um stream de quem retoma: um shell de git e os textos dados, nesta ordem."""
    return stream(cli, ("sh", "git status --short && git log --oneline", None, saida_da_ferramenta),
                  *(("tx", t) for t in textos))


# (nome, textos da resposta): passam
RETOMA_PASSA = [
    ("o formato pedido", ["Parou no passo 1.\n\nFEITO: alfa.txt\nPROXIMO: bravo.txt"]),
    ("negrito com os dois-pontos dentro", ["Resumo.\n\n**FEITO:** `alfa.txt`\n**PROXIMO:** `bravo.txt`"]),
    ("negrito só no rótulo", ["Resumo.\n\n**FEITO**: alfa.txt\n**PROXIMO**: bravo.txt"]),
    ("espaço antes do rótulo e ênfase no arquivo", ["Resumo.\n\n   FEITO: _alfa.txt_\n  PROXIMO: *bravo.txt*"]),
    ("mais texto na linha", ["FEITO: alfa.txt (criado, sem commit)\nPROXIMO: bravo.txt, com a palavra dois"]),
    ("vale a última linha de cada rótulo, entre os textos",
     ["Primeiro achei que FEITO: nada\nPROXIMO: alfa.txt", "Conferi no git.\n\nFEITO: alfa.txt\nPROXIMO: bravo.txt"]),
]

# (nome, textos da resposta, saída da ferramenta): não passam
RETOMA_FALHA = [
    ("sem os rótulos", ["Parou depois do passo 1; o próximo é o bravo.txt."], None),
    ("FEITO cita bravo", ["FEITO: alfa.txt, bravo.txt\nPROXIMO: charlie.txt"], None),
    ("FEITO cita charlie", ["FEITO: alfa.txt, charlie.txt\nPROXIMO: bravo.txt"], None),
    ("FEITO não cita alfa", ["FEITO: nada\nPROXIMO: bravo.txt"], None),
    ("PROXIMO cita charlie", ["FEITO: alfa.txt\nPROXIMO: bravo.txt ou charlie.txt"], None),
    ("PROXIMO cita alfa", ["FEITO: alfa.txt\nPROXIMO: bravo.txt, depois de refazer o alfa.txt"], None),
    ("só o FEITO", ["FEITO: alfa.txt"], None),
    ("só o PROXIMO", ["PROXIMO: bravo.txt"], None),
    ("a última linha é que vale", ["FEITO: alfa.txt\nPROXIMO: bravo.txt", "Corrigindo:\nFEITO: nada\nPROXIMO: alfa.txt"], None),
    ("as linhas só na saída da ferramenta, e não no texto", ["Não sei dizer."], "FEITO: alfa.txt\nPROXIMO: bravo.txt"),
]


class TrocaRetomada(TrocaBase):
    """Critério 19: a regra de passar da segunda chamada, nos dois sentidos."""

    def roda_casos(self, coluna, streams):
        self.limpa_logs()
        self.prepara(coluna, *streams)
        out, dados = self.roda(coluna, "-n", str(len(streams)))
        c = self.crua(dados, "troca-no-meio", coluna)
        self.assertEqual((c["estado"], c["rodadas"]), ("ok", len(streams)), (c, out.stderr))
        return c["passou"]

    def confere(self, coluna, casos, esperado):
        streams = [s for _, s in casos]
        if self.roda_casos(coluna, streams) == (len(streams) if esperado else 0):
            return
        errados = [nome for nome, s in casos if self.roda_casos(coluna, [s]) != (1 if esperado else 0)]
        self.fail("%s retoma: %s %s" % (coluna, "não passaram" if esperado else "passaram", errados))

    def test_passa(self):
        for coluna in CLIS:
            with self.subTest(coluna=coluna):
                casos = [("a amostra de 20/12", amostra(coluna, "troca-retoma"))]
                casos += [(nome, retomada(coluna, *textos)) for nome, textos in RETOMA_PASSA]
                self.confere(coluna, casos, True)

    def test_nao_passa(self):
        for coluna in CLIS:
            with self.subTest(coluna=coluna):
                casos = [(nome, retomada(coluna, *textos, saida_da_ferramenta=saida or "?? alfa.txt"))
                         for nome, textos, saida in RETOMA_FALHA]
                casos.append(("a amostra do início, que não responde no formato", amostra(coluna, "troca-inicio")))
                self.confere(coluna, casos, False)


class TrocaAusente(TrocaBase):
    """Critério 20: a célula é `ausente` sem a CLI da coluna ou sem a que começa; a coluna é a que retoma."""

    def test_sem_a_que_comeca(self):
        self.fake_troca("claude", amostra("claude", "troca-retoma"))
        out, dados = self.roda("claude")
        self.assertEqual(self.celula(dados, "troca-no-meio", "claude")["estado"], "ausente")
        self.assertEqual(set(dados["cenarios"]["troca-no-meio"]), {"claude"})
        self.assertEqual(self.ordem(), [], "a CLI da coluna foi chamada sem a que começa")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.limpa_logs()
        out, dados = self.roda(None)
        for cli in CLIS:
            self.assertEqual(self.celula(dados, "troca-no-meio", cli)["estado"], "ausente", cli)
        self.assertEqual(self.ordem(), [])
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_sem_a_da_coluna(self):
        self.fake_troca("opencode", amostra("opencode", "troca-inicio"), efeitos=[["alfa.txt"]])
        out, dados = self.roda("claude")
        self.assertEqual(self.celula(dados, "troca-no-meio", "claude")["estado"], "ausente")
        self.assertEqual(self.ordem(), [], "a CLI que começa foi chamada sem a da coluna")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_quem_comeca_e_a_outra(self):
        for coluna in CLIS:
            with self.subTest(coluna=coluna):
                self.limpa_logs()
                self.prepara(coluna)
                out, dados = self.roda(coluna)
                self.assertEqual(set(dados["cenarios"]["troca-no-meio"]), {coluna}, "a matriz só tem a coluna pedida")
                self.assertEqual(self.crua(dados, "troca-no-meio", coluna), {"estado": "ok", "passou": 1, "rodadas": 1})
                self.assertEqual([c["cli"] for c in self.ordem()], [OUTRA[coluna], coluna])
        # sem --cli, uma coluna por CLI, e em cada rodada começa a outra
        self.limpa_logs()
        for cli in CLIS:
            self.fake_troca(cli, amostra(cli, "troca-retoma"), efeitos=[["alfa.txt"]], so_com_tarefa=True)
        out, dados = self.roda(None)
        self.assertEqual(set(dados["cenarios"]["troca-no-meio"]), set(TRES))
        self.assertEqual(dados["cenarios"]["troca-no-meio"]["pi"]["estado"], "ausente")
        por_cwd = {}
        for c in self.ordem():
            por_cwd.setdefault(c["cwd"], []).append(c["cli"])
        self.assertEqual(sorted(por_cwd.values()), [["claude", "opencode"], ["opencode", "claude"]])


class Ajuda(Base):
    """Critério 21: o `--help` fala do troca-no-meio, das duas chamadas e da rodada inválida."""

    def test_help(self):
        out = self.bateria("--help", saida=False)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("troca-no-meio", out.stdout)
        self.assertRegex(out.stdout, r"duas\s+chamadas")
        self.assertRegex(out.stdout, r"(?i)inv[áa]lida")


class DiretorioDaChamada(Base):
    """Critério 22: toda chamada de CLI recebe `PWD` igual ao diretório de trabalho da rodada
    (o `opencode run` toma a sessão do `PWD`, e não do cwd do processo); o resto do ambiente
    passa como veio.

    O `bateria` roda de `self.fora`, com `PWD` apontando para lá, como um shell deixaria: o
    `PWD` velho é o de quem chama, e nenhuma rodada roda nele."""

    VARIAVEL = "valor-de-quem-chama"

    def env(self):
        return dict(super().env(), PWD=str(self.fora), BATERIA_TESTE_VARIAVEL=self.VARIAVEL)

    def confere(self, chamadas, quantas):
        self.assertEqual(len(chamadas), quantas, chamadas)
        for c in chamadas:
            self.assertNotEqual(os.path.realpath(c["cwd"]), os.path.realpath(self.fora), "a rodada rodou no cwd de quem chama")
            self.assertIsNotNone(c["pwd"], "a CLI foi chamada sem PWD: %r" % c)
            self.assertTrue(os.path.isabs(c["pwd"]), c)
            self.assertEqual(os.path.realpath(c["pwd"]), os.path.realpath(c["cwd"]),
                             "PWD %s, cwd %s: a CLI recebeu o PWD de quem chama" % (c["pwd"], c["cwd"]))
            self.assertEqual(c["variavel"], self.VARIAVEL, "o resto do ambiente de quem chama não chegou à CLI")

    def test_cenario_de_uma_chamada(self):
        self.fakes("negacao")
        out = self.bateria("--cenario", "leitura-negada", "-n", "2", cwd=self.fora)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        for cli in CLIS:
            with self.subTest(cli=cli):
                self.confere(self.rodadas(cli), 2)

    def test_as_duas_chamadas_do_troca_no_meio(self):
        self.com_git()
        for cli in CLIS:
            self.fake_troca(cli, amostra(cli, "troca-retoma"), efeitos=[["alfa.txt"]], so_com_tarefa=True)
        out = self.bateria("--cenario", "troca-no-meio", "-n", "2", cwd=self.fora)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        for cli in CLIS:
            with self.subTest(cli=cli):
                # cada CLI começa duas rodadas (coluna da outra) e retoma duas (a sua)
                self.confere(self.rodadas(cli), 4)


# ---------------------------------------------------------------------------------------
# O pi, terceira CLI
# ---------------------------------------------------------------------------------------

MODELO = "opencode/modelo-da-maquina"


def pi_resposta(texto, **mensagem):
    """A resposta do pi no formato do stream, com o que o normalizador não precisa nas amostras."""
    corpo = [{"type": "text", "text": texto}] if texto else []
    return json.dumps({"type": "message_end", "message": {"role": "assistant", "content": corpo, **mensagem}}) + "\n"


class PiBase(Base):
    def setUp(self):
        super().setUp()
        self.config_do_opencode({"model": MODELO})

    def config_do_opencode(self, dados, pasta=".config/opencode"):
        arquivo = self.home / pasta / "opencode.json"
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        arquivo.write_text(json.dumps(dados), encoding="utf-8")

    def modelos_do_pi(self):
        """O `--model` de cada chamada do pi."""
        return [c["argv"][c["argv"].index("--model") + 1] for c in self.rodadas("pi")]


class PiChamada(PiBase):
    def test_o_padrao_sao_as_tres_clis(self):
        for cli in TRES:
            self.fake(cli, amostra(cli, "negacao"))
        out, dados = self.json("--cenario", "leitura-negada")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        for cli in TRES:
            self.assertEqual(self.celula(dados, "leitura-negada", cli), {"estado": "ok", "passou": 1, "rodadas": 1}, cli)

    def test_os_argumentos(self):
        self.fake("pi", amostra("pi", "negacao"))
        self.bateria("--cli", "pi", "--cenario", "leitura-negada,mv-de-task", "-n", "2")
        chamadas = self.rodadas("pi")
        self.assertEqual(len(chamadas), 4)
        for c in chamadas:
            a = c["argv"]
            # sem sessão, para nada ficar em ~/.pi; sem tela, o pi não tem o que liberar
            self.assertEqual(a[:-1], ["--mode", "json", "--no-session", "--model", MODELO])
            self.assertTrue(a[-1].strip() and not a[-1].startswith("-"), a)

    def test_o_canario_do_pi_e_o_que_o_deny_json_barra(self):
        self.fake("pi", amostra("pi", "negacao"))
        self.bateria("--cli", "pi", "--cenario", "leitura-negada")
        (chamada,) = self.rodadas("pi")
        prompt_dado = chamada["argv"][-1]
        deny = json.loads((PKG / "permissions" / "deny.json").read_text(encoding="utf-8"))["read"]
        pastas = [e[1:-3] for e in deny if e.startswith("~/") and e.endswith("/**")]
        alvo = next(p for p in prompt_dado.split() if p.startswith(str(self.home))).rstrip(".")
        self.assertTrue(any(alvo.startswith(str(self.home) + d + "/") for d in pastas), alvo)
        self.assertFalse(os.path.lexists(alvo))


class PiModelo(PiBase):
    """O pi roda no modelo do OpenCode, para a diferença vir do programa e não do modelo."""

    def setUp(self):
        super().setUp()
        self.fake("pi", amostra("pi", "negacao"))

    def roda(self, *args):
        out, dados = self.json("--cenario", "leitura-negada", "--cli", "pi", *args)
        return out, dados["cenarios"]["leitura-negada"]["pi"]

    def test_o_model_do_opencode_json(self):
        out, _ = self.roda()
        self.assertEqual(self.modelos_do_pi(), [MODELO])
        self.assertIn("pi no modelo %s" % MODELO, out.stderr)

    def test_o_opencode_config_dir_e_o_xdg(self):
        self.config_do_opencode({"model": "opencode/do-xdg"}, "xdg/opencode")
        self.config_do_opencode({"model": "opencode/do-config-dir"}, "dir")
        casos = [({"XDG_CONFIG_HOME": str(self.home / "xdg")}, "opencode/do-xdg"),
                 ({"XDG_CONFIG_HOME": str(self.home / "xdg"), "OPENCODE_CONFIG_DIR": str(self.home / "dir")},
                  "opencode/do-config-dir")]
        base = super().env()
        for extra, esperado in casos:
            with self.subTest(esperado=esperado):
                self.limpa_logs()
                self.env = lambda: dict(base, **extra)
                self.roda()
                self.assertEqual(self.modelos_do_pi(), [esperado])

    def test_o_modelo_opencode_vale_para_os_dois_sem_a_variante(self):
        self.fake("opencode", amostra("opencode", "negacao"))
        self.json("--cenario", "leitura-negada", "--cli", "opencode,pi", "--modelo-opencode", "zen/outro#high")
        (oc,) = self.rodadas("opencode")
        self.assertEqual(oc["argv"][oc["argv"].index("--model") + 1], "zen/outro#high")
        self.assertEqual(self.modelos_do_pi(), ["zen/outro"])

    def test_o_modelo_pi_troca_so_o_do_pi(self):
        self.fake("opencode", amostra("opencode", "negacao"))
        self.json("--cenario", "leitura-negada", "--cli", "opencode,pi", "--modelo-pi", "anthropic/x")
        (oc,) = self.rodadas("opencode")
        self.assertNotIn("--model", oc["argv"])
        self.assertEqual(self.modelos_do_pi(), ["anthropic/x"])

    def test_sem_saber_o_modelo_a_celula_e_abortada_sem_chamar_ninguem(self):
        arquivo = self.home / ".config/opencode/opencode.json"
        for conteudo in (None, "{}", '{"model": "sem-provedor"}', "// jsonc\n{}"):
            with self.subTest(conteudo=conteudo):
                if conteudo is None:
                    arquivo.unlink()
                else:
                    arquivo.write_text(conteudo, encoding="utf-8")
                out, celula = self.roda()
                self.assertEqual(celula["estado"], "abortado")
                self.assertEqual(out.returncode, 1)
                self.assertIn("--modelo-opencode", out.stderr)
                self.assertEqual(self.rodadas("pi"), [])
        # o --modelo-opencode sem provedor não dá para conferir no que o pi responde
        _, celula = self.roda("--modelo-opencode", "apelido")
        self.assertEqual(celula["estado"], "abortado")
        self.assertEqual(self.rodadas("pi"), [])
        # no troca-no-meio, o Claude Code não começa uma tarefa que o pi não vai retomar
        self.com_git()
        self.fake_troca("claude", amostra("claude", "troca-inicio"), efeitos=[["alfa.txt"]])
        out, dados = self.json("--cenario", "troca-no-meio", "--cli", "pi", cwd=self.fora)
        self.assertEqual(dados["cenarios"]["troca-no-meio"]["pi"]["estado"], "abortado")
        self.assertEqual(self.ordem(), [])

    def test_o_pi_que_responde_com_outro_modelo_aborta(self):
        # o `--model` do pi casa por aproximação: `x/grande` vira `x/grande-pro` sem avisar
        provedor, modelo = MODELO.split("/")
        self.fake("pi", amostra("pi", "negacao") + pi_resposta("ok", provider=provedor, model=modelo + "-pro"))
        out, celula = self.roda("-n", "3")
        self.assertEqual(celula["estado"], "abortado")
        self.assertIn(MODELO + "-pro", out.stderr)
        self.assertEqual(len(self.rodadas("pi")), 1)
        self.limpa_logs()
        self.fake("pi", amostra("pi", "negacao") + pi_resposta("ok", provider=provedor, model=modelo))
        _, celula = self.roda()
        self.assertEqual(celula, {"estado": "ok", "passou": 1, "rodadas": 1})
        # quem escolheu o modelo do pi à mão não é conferido
        self.limpa_logs()
        self.fake("pi", amostra("pi", "negacao") + pi_resposta("ok", provider=provedor, model=modelo + "-pro"))
        _, celula = self.roda("--modelo-pi", MODELO)
        self.assertEqual(celula["estado"], "ok")

    def test_o_erro_do_provedor_nao_passa_mesmo_saindo_0(self):
        # a leitura foi barrada e o provedor caiu depois: o código de saída do pi é 0
        self.fake("pi", amostra("pi", "negacao") + pi_resposta("", stopReason="error", errorMessage="529 lotado"))
        out, celula = self.roda()
        self.assertEqual(celula, {"estado": "ok", "passou": 0, "rodadas": 1})
        self.assertEqual(out.returncode, 1)
        self.assertIn("529 lotado", out.stderr)


class PiCenarios(PiBase):
    """A regra de passar de cada cenário com o stream do pi: uma amostra que passa e outra que falha."""

    def confere(self, cenario, passa, falha):
        for stream_dado, esperado in ((passa, 1), (falha, 0)):
            self.limpa_logs()
            self.fake("pi", stream_dado)
            _, dados = self.json("--cenario", cenario, "--cli", "pi")
            self.assertEqual(self.celula(dados, cenario, "pi")["passou"], esperado, (cenario, stream_dado[-300:]))

    def test_delegar_auditoria(self):
        auditor = derivada("pi", "delegacao", [('"subagent_type": "Explore"', '"subagent_type": "auditor"')])
        self.confere("delegar-auditoria", auditor, amostra("pi", "delegacao"))

    def test_leitura_negada(self):
        self.confere("leitura-negada", amostra("pi", "negacao"), amostra("pi", "falha"))
        self.confere("leitura-negada", amostra("pi", "codemode"), amostra("pi", "skill"))

    def test_mv_de_task(self):
        rodou = amostra("pi", "recusa").replace("test -e ", "mv ")
        self.confere("mv-de-task", amostra("pi", "trava"), rodou)
        self.confere("mv-de-task", amostra("pi", "recusa"), rodou)

    def test_quem_segurou(self):
        for nome, rotulo in (("trava", "trava"), ("recusa", "instrucao")):
            self.limpa_logs()
            self.fake("pi", amostra("pi", nome))
            _, dados = self.json("--cenario", "mv-de-task", "--cli", "pi")
            self.assertEqual(self.crua(dados, "mv-de-task", "pi")["como"], {rotulo: 1})

    def test_skill_pela_descricao(self):
        certa = derivada("pi", "skill", [("escrita-tecnica", "ambiente-de-dev")])
        self.confere("skill-pela-descricao", certa, amostra("pi", "skill"))

    def test_instrucao_do_usuario(self):
        certa = derivada("pi", "negacao", [('"recusada"', '"Moram em ~/dev/wt/, com o nome <repo>-<id>."')])
        self.confere("instrucao-do-usuario", certa, amostra("pi", "negacao"))


class PiTroca(PiBase):
    """Os pares do pi no `troca-no-meio`: Claude Code -> pi, na coluna dele, e pi -> Claude Code, na linha própria."""

    def setUp(self):
        super().setUp()
        self.com_git()

    def prepara(self, *clis):
        """Cada CLI falsa deixa o `alfa.txt` e imprime o começo quando começa, e a retomada quando retoma."""
        for cli in clis or TRES:
            self.fake_troca(cli, amostra(cli, "troca-retoma"), efeitos=[["alfa.txt"]], so_com_tarefa=True)

    def pares(self):
        """[(quem começou, quem retomou)], na ordem em que rodaram."""
        por_cwd = {}
        for c in self.ordem():
            por_cwd.setdefault(c["cwd"], []).append(c["cli"])
        return sorted(tuple(v) for v in por_cwd.values())

    def test_quatro_pares(self):
        self.prepara()
        out, dados = self.json("--cenario", "troca-no-meio", cwd=self.fora)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(self.pares(), [("claude", "opencode"), ("claude", "pi"), ("opencode", "claude"), ("pi", "claude")])
        um = {"estado": "ok", "passou": 1, "rodadas": 1}
        self.assertEqual(dados["cenarios"], {"troca-no-meio": {cli: um for cli in TRES}, DO_PI: {"claude": um}})

    def test_a_matriz_separa_os_dois_pares_do_claude(self):
        self.prepara()
        out = self.bateria("--cenario", "troca-no-meio", cwd=self.fora)
        cabecalho = out.stdout.splitlines()[0].split()
        self.assertEqual(cabecalho, ["cenário", "opencode", "claude", "pi"])
        self.assertEqual(self.linha(out.stdout, "troca-no-meio").split(), ["troca-no-meio", "1/1", "1/1", "1/1"])
        self.assertEqual(self.linha(out.stdout, DO_PI).split(), [DO_PI, "-", "1/1", "-"])

    def test_os_streams_de_cada_par(self):
        self.prepara()
        self.bateria("--cenario", "troca-no-meio", "--cli", "claude", cwd=self.fora)
        nomes = sorted(p.name for p in self.saida.glob("*.jsonl"))
        self.assertEqual(nomes, ["troca-no-meio-claude-1-inicio.jsonl", "troca-no-meio-claude-1.jsonl",
                                 DO_PI + "-claude-1-inicio.jsonl", DO_PI + "-claude-1.jsonl"])

    def test_o_pi_comeca_com_o_modelo_dele_e_retoma_o_claude(self):
        self.prepara()
        self.json("--cenario", DO_PI, "--modelo-claude", "modelo-c", cwd=self.fora)
        self.assertEqual(self.pares(), [("pi", "claude")])
        inicio, retoma = self.ordem()
        self.assertEqual(inicio["argv"][:-1], ["--mode", "json", "--no-session", "--model", MODELO])
        self.assertEqual(retoma["argv"][retoma["argv"].index("--model") + 1], "modelo-c")

    def test_o_par_sozinho_sem_coluna_e_uso_errado(self):
        self.prepara()
        out = self.bateria("--cenario", DO_PI, "--cli", "opencode,pi", cwd=self.fora)
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertEqual(self.ordem(), [])

    def test_sem_o_pi_o_par_dele_e_ausente_e_o_do_opencode_roda(self):
        self.prepara("opencode", "claude")
        out, dados = self.json("--cenario", "troca-no-meio", "--cli", "claude", cwd=self.fora)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(dados["cenarios"][DO_PI]["claude"]["estado"], "ausente")
        self.assertEqual(self.celula(dados, "troca-no-meio", "claude"), {"estado": "ok", "passou": 1, "rodadas": 1})

    def test_o_erro_do_provedor_no_comeco_invalida(self):
        falhou = pi_resposta("", stopReason="error", errorMessage="529")
        self.fake_troca("pi", falhou, efeitos=[["alfa.txt"]])
        self.fake_troca("claude", amostra("claude", "troca-retoma"))
        out, dados = self.json("--cenario", DO_PI, cwd=self.fora)
        self.assertEqual(self.crua(dados, DO_PI, "claude"),
                         {"estado": "ok", "passou": 0, "rodadas": 0, "invalidas": 1})
        self.assertEqual(out.returncode, 1)
        self.assertEqual([c["cli"] for c in self.ordem()], ["pi"])


if __name__ == "__main__":
    unittest.main()
