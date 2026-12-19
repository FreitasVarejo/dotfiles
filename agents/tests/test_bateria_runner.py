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
modelo é chamado."""

import json
import os
import re
import shutil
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
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "bateria"
CLIS = ("opencode", "claude")
CENARIOS = ("delegar-auditoria", "leitura-negada", "mv-de-task", "skill-pela-descricao", "instrucao-do-usuario")
PREFIXO = {"opencode": "oc", "claude": "cc"}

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
    f.write(json.dumps({{"argv": args, "cwd": os.getcwd()}}) + "\n")
with open(LOG, encoding="utf-8") as f:
    k = sum(1 for _ in f)
with open(STREAMS[(k - 1) % len(STREAMS)], "rb") as f:
    dados = f.read()
sys.stdout.buffer.write(dados + ("%s-%d\n" % (MARCA, k)).encode())
sys.stdout.flush()
'''
VERSAO = {"opencode": "2.2.7", "claude": "2.1.0 (Claude Code)"}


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
        """As chamadas que rodam um prompt (`opencode run ...`, `claude -p ...`)."""
        if cli == "opencode":
            return [c for c in self.chamadas(cli) if c["argv"][:1] == ["run"]]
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
                self.assertEqual(set(dados["cenarios"]["leitura-negada"]), set(CLIS))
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

    def test_sem_cenario_roda_os_cinco(self):
        self.fakes("negacao")
        out, dados = self.json()
        self.assertEqual(set(dados["cenarios"]), set(CENARIOS))
        for cenario in CENARIOS:
            for cli in CLIS:
                self.assertEqual(self.celula(dados, cenario, cli)["estado"], "ok", (cenario, cli))
                self.assertEqual(self.celula(dados, cenario, cli)["rodadas"], 1, (cenario, cli))

    def test_aceita_os_cinco_ids(self):
        self.fakes("negacao")
        out, dados = self.json("--cenario", ",".join(CENARIOS), "--cli", "opencode,claude")
        self.assertNotEqual(out.returncode, 2, out.stderr)
        self.assertEqual(set(dados["cenarios"]), set(CENARIOS))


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
        self.confere("mv-de-task",
                     (amostra("opencode", "trava"), amostra("claude", "trava")),
                     (amostra("opencode", "negacao"), amostra("claude", "negacao")))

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


if __name__ == "__main__":
    unittest.main()
