"""Aceite da legenda por campos e da afirmação por captura de API na skill `evidencias-de-pr`
(agents/skills/evidencias-de-pr/scripts/evidencias.mjs).

A spec, em quatro regras:

1. A legenda troca o `mostra` por campos. Em cada item de `rotas`, `loki` e `paineis` (e no lugar de
   `mostraChamadas`): `legenda` (a Afirmação, uma linha, obrigatória), `onde` (Onde conferir, uma linha,
   obrigatório; ausente ou vazio é erro de uso que nomeia o item), `naoProva` (uma linha, opcional). `mostra` e
   `mostraChamadas` saem: presentes no roteiro, são erro de uso que aponta o `onde`. O script não escreve mais
   texto de legenda: some o `mostra` gerado e o `mostra_gerada` do manifest. Ele confere presença e forma, não o
   conteúdo.
2. `afirmacoesApi`: lista de `{ legenda, onde, naoProva?, chamadas }`, cada uma com a própria captura de terminal e
   a própria evidência (`terminal-<n>`, na ordem da lista). A forma curta `chamadas` + `legendaChamadas` +
   `ondeChamadas` continua valendo como um grupo só. As duas formas juntas: erro de uso. O `chamada: <n>` do
   `loki` conta as chamadas na ordem global, grupo a grupo, a partir de 1.
3. A seção: `### N. <afirmação>`, `- [ ] **Onde conferir:** <onde>`, `**Não prova:** <naoProva>` só quando há, o
   print e a transcrição recolhida.
4. Contexto e Integridade: `sha256` do print principal em cada evidência; `executor` no manifest (o `user.name` do
   git do repo de trabalho, ou `$USER` sem ele); na seção, uma linha de contexto por evidência com ambiente,
   commit curto, hora ISO 8601 com fuso, executor e os 12 primeiros caracteres do `sha256`.

A validação se testa pela linha de comando (`capturar` para no erro de uso antes de abrir navegador, e um roteiro
válido só para na falta do playwright). A seção e o manifest se testam numa captura de verdade com um playwright
falso (um módulo que grava um PNG falso onde o script pede um print) e a tela delegada a um comando falso em Python;
a captura de API usa o tmux, o xh, o fx e o freeze de verdade contra um servidor HTTP local, e pula sem eles. Nada
vai à rede externa. Grafana (Loki e painéis) não tem teste de captura: só a validação."""

import hashlib
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True
SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "evidencias-de-pr" / "scripts" / "evidencias.mjs"
NODE = shutil.which("node")
GIT = shutil.which("git")
BIN_REAL = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "evidencias" / "bin"
PATH_COM_BIN = os.pathsep.join([os.environ.get("PATH", ""), str(BIN_REAL)])
FERRAMENTAS = all(shutil.which(b, path=PATH_COM_BIN) for b in ("tmux", "xh", "fx", "freeze"))

# Os campos novos: a linha que só reclama que um deles é chave desconhecida não é a regra nova, é o código velho.
NOVAS = ("onde", "naoProva", "ondeChamadas", "afirmacoesApi")
VELHAS_DESCONHECIDAS = tuple(f'chave desconhecida "{k}"' for k in NOVAS)

ONDE = "o campo Início do formulário: espero 20:00; 8:00 PM provaria o contrário"
NAO_PROVA = "o horário de quem está em outro fuso"

ALVO_COMPLETO = {
    "nome": "completo",
    "repos": ["owner/repo"],
    "descricao": "ambiente de exemplo",
    "frontend": {"url": "http://localhost:5173", "rotasPermitidas": ["/", "/tela"]},
    "api": {"base": "http://localhost:5180", "metodosPermitidos": ["GET"], "caminhosPermitidos": ["/api/health", "/api/lista"]},
    "grafana": {
        "url": "http://127.0.0.1:1",
        "loki": {"datasourceUid": "loki", "query": '{app="x"} |= "{trace_id}"'},
        "prometheus": {"dashboardUid": "abc", "datasourceUid": "prom"},
    },
}
ALVO_COM_CORRELACAO = {**ALVO_COMPLETO, "nome": "com-correlacao", "api": {**ALVO_COMPLETO["api"], "correlacao": "x-correlation-id"}}


def rota(**kw):
    return {"rota": "/tela", "legenda": "A tela mostra o horário em 24 h", "onde": ONDE, **kw}


def consulta_loki(**kw):
    return {"query": '{app="x"} |= "erro"', "legenda": "O log registra a chamada", "onde": "a linha com level=info: espero o caminho /api/health", **kw}


def painel(**kw):
    return {"promql": "sum(rate(x_total[5m]))", "legenda": "A taxa não caiu", "onde": "a série req/s: espero acima de zero; zero provaria o contrário", **kw}


def grupo(*caminhos, **kw):
    return {"legenda": "A API devolve a lista", "onde": "o status na linha HTTP: espero 200; 401 provaria o contrário",
            "chamadas": [{"caminho": c} for c in caminhos], **kw}


def linhas_com(texto, *trechos):
    """As linhas de `texto` que têm todos os `trechos`, fora as que só dizem que um campo novo é chave desconhecida."""
    return [l for l in texto.splitlines() if all(t in l for t in trechos) and not any(v in l for v in VELHAS_DESCONHECIDAS)]


@unittest.skipUnless(NODE, "node não encontrado: o script só se testa com ele")
class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="evid-legenda-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home, self.config, self.state, self.data = (self.tmp / d for d in ("home", "config", "state", "data"))
        for d in (self.home, self.config, self.state, self.data):
            d.mkdir()
        self.alvos = self.config / "evidencias" / "alvos"
        self.alvos.mkdir(parents=True)
        self.out = self.tmp / "saida"

    def alvo(self, nome, conteudo):
        (self.alvos / f"{nome}.json").write_text(json.dumps(conteudo), encoding="utf-8")

    def roteiro(self, conteudo):
        arq = self.tmp / "roteiro.json"
        arq.write_text(json.dumps(conteudo), encoding="utf-8")
        return str(arq)

    def rodar(self, *args, cwd=None, **env_extra):
        env = dict(os.environ, HOME=str(self.home), XDG_CONFIG_HOME=str(self.config), XDG_STATE_HOME=str(self.state), XDG_DATA_HOME=str(self.data))
        env.update(env_extra)
        return subprocess.run([NODE, "--no-warnings", str(SCRIPT), *args], capture_output=True, text=True, env=env, cwd=cwd, timeout=180)


class UsoBase(Base):
    def setUp(self):
        super().setUp()
        self.alvo("completo", ALVO_COMPLETO)
        self.alvo("com-correlacao", ALVO_COM_CORRELACAO)

    def capturar(self, roteiro, alvo):
        return self.rodar("capturar", "--alvo", alvo, "--out", str(self.out), "--roteiro", self.roteiro(roteiro))

    def uso(self, roteiro, *linha, alvo="completo"):
        """Erro de uso (exit 1, nada criado) com uma linha da mensagem que tem todos os trechos de `linha`."""
        done = self.capturar(roteiro, alvo)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertEqual(done.stdout, "")
        self.assertIn("erro de uso", done.stderr)
        self.assertFalse(self.out.exists(), "criou a pasta de saída")
        if linha:
            self.assertTrue(linhas_com(done.stderr, *linha), f"nenhuma linha do erro tem {linha}:\n{done.stderr}")
        return done.stderr

    def passa(self, roteiro, alvo="completo"):
        """Sem erro de uso: o que sobra é só a falta do playwright (a pasta de dados deste teste é vazia)."""
        done = self.capturar(roteiro, alvo)
        self.assertNotIn("erro de uso", done.stderr, done.stderr)
        self.assertIn("playwright não encontrado", done.stderr)
        self.assertEqual(done.returncode, 1, done.stderr)


ITENS = {
    "rotas": rota,
    "loki": consulta_loki,
    "paineis": painel,
}


class OndeConferirNosItens(UsoBase):
    """Regra 1 nos itens de `rotas`, `loki` e `paineis`: `onde` obrigatório, `naoProva` opcional, os dois de uma linha."""

    def roteiro_com(self, chave, segundo):
        """Um item válido em [0] e `segundo` em [1]: o erro tem de nomear o item [1], não a lista."""
        return {chave: [ITENS[chave](), segundo]}

    def test_itens_com_onde_e_nao_prova_passam_da_validacao(self):
        self.passa({"rotas": [rota(naoProva=NAO_PROVA), rota(rota="/")], "loki": [consulta_loki(naoProva=NAO_PROVA)],
                    "paineis": [painel(), {"id": 3, "legenda": "O painel 3 não caiu", "onde": "a série do painel: espero acima de zero"}]})

    def test_nao_prova_e_opcional(self):
        for chave, fazer in ITENS.items():
            self.passa({chave: [fazer()]})

    def test_o_conteudo_nao_e_julgado(self):
        """O script confere presença e forma: um `onde` curto, sem valor esperado, passa."""
        self.passa({"rotas": [rota(onde="x", legenda="y")]})

    def test_onde_ausente_e_erro_que_nomeia_o_item(self):
        for chave, fazer in ITENS.items():
            item = fazer()
            del item["onde"]
            self.uso(self.roteiro_com(chave, item), f"roteiro.{chave}[1]", "onde")

    def test_onde_vazio_e_erro_que_nomeia_o_item(self):
        for chave, fazer in ITENS.items():
            for vazio in ("", "   "):
                self.uso(self.roteiro_com(chave, fazer(onde=vazio)), f"roteiro.{chave}[1]", "onde")

    def test_onde_com_quebra_de_linha_ou_que_nao_e_texto(self):
        for chave, fazer in ITENS.items():
            for ruim in ("a\nb", 3, ["x"], None):
                self.uso(self.roteiro_com(chave, fazer(onde=ruim)), f"roteiro.{chave}[1]", "onde")

    def test_nao_prova_com_quebra_de_linha_ou_que_nao_e_texto(self):
        for chave, fazer in ITENS.items():
            for ruim in ("a\nb", 3):
                self.uso(self.roteiro_com(chave, fazer(naoProva=ruim)), f"roteiro.{chave}[1]", "naoProva")

    def test_mostra_saiu_e_o_erro_aponta_o_onde(self):
        for chave, fazer in ITENS.items():
            self.uso(self.roteiro_com(chave, fazer(mostra="O print mostra o horário")), f"roteiro.{chave}[1]", "mostra", "onde")

    def test_lista_todos_os_problemas_de_uma_vez(self):
        sem_onde = rota()
        del sem_onde["onde"]
        err = self.uso({"rotas": [sem_onde], "loki": [consulta_loki(mostra="x")], "paineis": [painel(naoProva="a\nb")]})
        self.assertTrue(linhas_com(err, "roteiro.rotas[0]", "onde"), err)
        self.assertTrue(linhas_com(err, "roteiro.loki[0]", "mostra", "onde"), err)
        self.assertTrue(linhas_com(err, "roteiro.paineis[0]", "naoProva"), err)


class AfirmacaoObrigatoria(UsoBase):
    """Regra 1: a `legenda` (a Afirmação) é obrigatória em todo item que leva `onde`."""

    def test_item_sem_legenda_e_erro_que_nomeia_o_item(self):
        for chave in ("rotas", "paineis"):
            item = ITENS[chave]()
            del item["legenda"]
            self.uso({chave: [ITENS[chave](), item]}, f"roteiro.{chave}[1]", "legenda")

    def test_grupo_de_api_sem_legenda(self):
        g = grupo("/api/lista")
        del g["legenda"]
        self.uso({"afirmacoesApi": [grupo("/api/health"), g]}, "roteiro.afirmacoesApi[1]", "legenda")

    def test_forma_curta_sem_legenda_chamadas(self):
        self.uso({"chamadas": [{"caminho": "/api/health"}], "ondeChamadas": ONDE}, "legendaChamadas")


class FormaCurtaDasChamadas(UsoBase):
    """Regra 2: `chamadas` + `legendaChamadas` + `ondeChamadas` é um grupo só; `mostraChamadas` saiu."""

    CURTA = {"chamadas": [{"caminho": "/api/health"}, {"caminho": "/api/lista"}], "legendaChamadas": "A API responde", "ondeChamadas": ONDE}

    def test_forma_curta_completa_passa_da_validacao(self):
        self.passa(self.CURTA)

    def test_sem_onde_chamadas_e_erro(self):
        roteiro = {k: v for k, v in self.CURTA.items() if k != "ondeChamadas"}
        self.uso(roteiro, "ondeChamadas")

    def test_onde_chamadas_vazio_ou_com_quebra(self):
        for ruim in ("", "  ", "a\nb", 3):
            self.uso({**self.CURTA, "ondeChamadas": ruim}, "ondeChamadas")

    def test_mostra_chamadas_saiu_e_o_erro_aponta_o_onde_chamadas(self):
        self.uso({**self.CURTA, "mostraChamadas": "O print mostra o 200"}, "mostraChamadas", "ondeChamadas")


class AfirmacoesApi(UsoBase):
    """Regra 2: `afirmacoesApi`, uma afirmação por captura; o `chamada` do Loki conta na ordem global."""

    def test_lista_de_grupos_passa_da_validacao(self):
        self.passa({"afirmacoesApi": [grupo("/api/health", "/api/lista", naoProva=NAO_PROVA), grupo("/api/health")]})

    def test_grupo_sem_onde_ou_com_onde_vazio(self):
        sem = grupo("/api/lista")
        del sem["onde"]
        for g in (sem, grupo("/api/lista", onde=""), grupo("/api/lista", onde="a\nb")):
            self.uso({"afirmacoesApi": [grupo("/api/health"), g]}, "roteiro.afirmacoesApi[1]", "onde")

    def test_grupo_com_nao_prova_de_varias_linhas(self):
        self.uso({"afirmacoesApi": [grupo("/api/health", naoProva="a\nb")]}, "roteiro.afirmacoesApi[0]", "naoProva")

    def test_grupo_com_mostra(self):
        self.uso({"afirmacoesApi": [grupo("/api/health", mostra="x")]}, "roteiro.afirmacoesApi[0]", "mostra", "onde")

    def test_chamada_do_grupo_passa_pelas_guardas_do_alvo(self):
        g = grupo()
        g["chamadas"] = [{"metodo": "POST", "caminho": "/api/health"}]
        self.uso({"afirmacoesApi": [g]}, "afirmacoesApi", "api.metodosPermitidos")
        self.uso({"afirmacoesApi": [grupo("/api/outra")]}, "afirmacoesApi", "api.caminhosPermitidos")

    def test_as_duas_formas_nao_se_misturam(self):
        curta = {"chamadas": [{"caminho": "/api/health"}], "legendaChamadas": "A API responde", "ondeChamadas": ONDE}
        self.uso({"afirmacoesApi": [grupo("/api/lista")], **curta}, "afirmacoesApi", "chamadas")

    def test_trace_id_vale_com_as_chamadas_dos_grupos(self):
        self.passa({"afirmacoesApi": [grupo("/api/health")], "loki": [consulta_loki(query='{app="x"} |= "{trace_id}"')]})

    def test_chamada_do_loki_conta_na_ordem_global(self):
        """Dois grupos (2 + 1 chamadas): a terceira chamada é a do segundo grupo; não há quarta."""
        grupos = [grupo("/api/health", "/api/lista"), grupo("/api/health")]
        q = '{app="x"} |= "{correlation_id}"'
        self.passa({"afirmacoesApi": grupos, "loki": [consulta_loki(query=q, chamada=3)]}, alvo="com-correlacao")
        err = self.uso({"afirmacoesApi": grupos, "loki": [consulta_loki(query=q, chamada=4)]}, '"chamada" 4', alvo="com-correlacao")
        self.assertTrue(linhas_com(err, '"chamada" 4', "3"), err)

    def test_sem_dizer_a_chamada_conta_todas_as_dos_grupos(self):
        grupos = [grupo("/api/health", "/api/lista"), grupo("/api/health")]
        self.uso({"afirmacoesApi": grupos, "loki": [consulta_loki(query='{app="x"} |= "{correlation_id}"')]}, "3 chamadas", alvo="com-correlacao")

    def test_base_do_indice_continua_1(self):
        grupos = [grupo("/api/health"), grupo("/api/lista")]
        q = '{app="x"} |= "{correlation_id}"'
        self.passa({"afirmacoesApi": grupos, "loki": [consulta_loki(query=q, chamada=1)]}, alvo="com-correlacao")
        self.uso({"afirmacoesApi": grupos, "loki": [consulta_loki(query=q, chamada=0)]}, '"chamada"', "a partir de 1", alvo="com-correlacao")


# ---------- captura simulada: playwright falso, tela por comando falso, terminal de verdade ----------

PLAYWRIGHT_FALSO = r"""
const fs = require("fs");
// Um PNG falso: o conteúdo leva o caminho, para cada print ter o seu sha256.
const gravar = (p) => fs.writeFileSync(p, Buffer.concat([Buffer.from("PNG-FALSO " + p + "\n"), Buffer.alloc(6000, 0x2e)]));
const foto = async (o = {}) => { if (o && o.path) gravar(o.path); return Buffer.alloc(0); };
const resposta = () => ({ status: () => 200, ok: () => true, json: async () => ({}), text: async () => "", headers: () => ({}) });
function localizador() {
  const l = { screenshot: foto, waitFor: async () => {}, count: async () => 1, isVisible: async () => true, click: async () => {}, fill: async () => {},
    textContent: async () => "", innerText: async () => "", boundingBox: async () => ({ x: 0, y: 0, width: 100, height: 100 }) };
  l.first = () => l; l.nth = () => l; l.last = () => l; l.locator = () => l; l.filter = () => l;
  return l;
}
function pagina() {
  let atual = "about:blank";
  return {
    setContent: async () => {}, waitForFunction: async () => {}, waitForLoadState: async () => {}, waitForTimeout: async () => {},
    goto: async (u) => { atual = u; return resposta(); }, url: () => atual, evaluate: async () => undefined, title: async () => "",
    locator: localizador, getByRole: localizador, getByText: localizador, getByLabel: localizador, getByPlaceholder: localizador,
    screenshot: foto, on() {}, off() {}, once() {}, route: async () => {}, unroute: async () => {}, setViewportSize: async () => {},
    viewportSize: () => ({ width: 1440, height: 900 }), close: async () => {}, isClosed: () => false,
  };
}
const contexto = () => ({
  newPage: async () => pagina(), pages: () => [], close: async () => {}, route: async () => {}, unroute: async () => {}, on() {}, off() {},
  cookies: async () => [], clearCookies: async () => {}, addCookies: async () => {},
  request: { get: async () => resposta(), post: async () => resposta(), fetch: async () => resposta() },
});
exports.chromium = { launchPersistentContext: async () => contexto(), launch: async () => ({ newContext: async () => contexto(), close: async () => {} }) };
"""

# A tela delegada: grava um PNG com conteúdo próprio da rota e devolve o JSON do contrato do comando.
COMANDO_FALSO = (
    "import json, sys\n"
    "a = sys.argv[1:]\n"
    'open(a[3], "wb").write(("PNG-FALSO-TELA " + a[1] + " " + a[3] + "\\n").encode() + b"x" * 6000)\n'
    'print(json.dumps({"png": a[3], "largura": 390, "altura": 120, "url": a[0]}))\n'
)

COMMIT = "0123456789abcdef0123456789abcdef01234567"
EXECUTORA = "Executora de Teste"
HORA_ISO = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})")


def blocos(md):
    """`### N. ...` de cada evidência, cada um até o próximo."""
    return re.split(r"(?m)^(?=### \d+\. )", md)[1:]


def bloco_da(md, ev):
    """O bloco cujo print é o print principal de `ev`."""
    achados = [b for b in blocos(md) if f"](./{Path(ev['path']).name})" in b]
    assert len(achados) == 1, f"{len(achados)} blocos com o print {ev['path']}:\n{md}"
    return achados[0]


def linha_inteira(bloco, texto):
    return [i for i, l in enumerate(bloco.splitlines()) if l.strip() == texto]


class CapturaSimuladaBase(Base):
    """Roda `capturar` de verdade com o playwright falso em XDG_DATA_HOME, numa pasta de trabalho dada, com o git isolado."""

    def setUp(self):
        super().setUp()
        pw = self.data / "evidencias" / "node_modules" / "playwright"
        pw.mkdir(parents=True)
        (pw / "package.json").write_text(json.dumps({"name": "playwright", "version": "0.0.0-falso", "main": "index.js"}), encoding="utf-8")
        (pw / "index.js").write_text(PLAYWRIGHT_FALSO, encoding="utf-8")
        prog = self.tmp / "tela_falsa.py"
        prog.write_text(COMANDO_FALSO, encoding="utf-8")
        self.comando = [sys.executable, "-I", str(prog), "{url}", "{rota}", "{seletor}", "{saida}"]
        self.gitconfig = self.tmp / "gitconfig-vazio"
        self.gitconfig.write_text("", encoding="utf-8")

    def env_git(self):
        return dict(GIT_CONFIG_GLOBAL=str(self.gitconfig), GIT_CONFIG_NOSYSTEM="1", GIT_CEILING_DIRECTORIES=str(self.tmp))

    def repo_de_trabalho(self, user_name=EXECUTORA):
        repo = self.tmp / "repo"
        repo.mkdir()
        env = dict(os.environ, HOME=str(self.home), **self.env_git())
        subprocess.run([GIT, "init", "-q"], cwd=repo, env=env, check=True)
        subprocess.run([GIT, "config", "user.name", user_name], cwd=repo, env=env, check=True)
        return repo

    def capturar_de_verdade(self, alvo, roteiro, cwd, **env_extra):
        self.alvo(alvo["nome"], alvo)
        done = self.rodar("capturar", "--alvo", alvo["nome"], "--roteiro", self.roteiro(roteiro), "--out", str(self.out), "--commit", COMMIT,
                          cwd=str(cwd), PATH=PATH_COM_BIN, **self.env_git(), **env_extra)
        self.done = done
        return done

    def resultado(self):
        """O manifest e a seção; falha aqui se a captura não rodou (erro de uso, por exemplo)."""
        self.assertEqual(self.done.returncode, 0, self.done.stderr + self.done.stdout)
        manifest = json.loads((self.out / "manifest.json").read_text(encoding="utf-8"))
        md = (self.out / "evidencias.md").read_text(encoding="utf-8")
        self.assertTrue(manifest["checks"]["all_ok"], manifest["checks"])
        return manifest, md


@unittest.skipUnless(GIT, "git não encontrado")
class SecaoComTelas(CapturaSimuladaBase):
    """Regras 1, 3 e 4 numa captura de duas telas (pelo comando falso): a seção, o manifest, o sha256 e o executor."""

    AMBIENTE = "ambiente simulado"
    LEGENDA_1 = "O formulário abre com os campos em 24 h"
    LEGENDA_2 = "A página inicial abre"
    ONDE_2 = "o título no topo: espero Início; a tela de entrar provaria o contrário"

    def setUp(self):
        super().setUp()
        alvo = {"nome": "telas", "descricao": self.AMBIENTE,
                "frontend": {"url": "http://localhost:5173", "rotasPermitidas": ["/", "/tela"], "comando": self.comando}}
        roteiro = {"rotas": [
            {"rota": "/tela", "legenda": self.LEGENDA_1, "onde": ONDE, "naoProva": NAO_PROVA},
            {"rota": "/", "legenda": self.LEGENDA_2, "onde": self.ONDE_2},
        ]}
        self.capturar_de_verdade(alvo, roteiro, self.repo_de_trabalho())

    def test_bloco_com_afirmacao_onde_conferir_e_nao_prova_antes_do_print(self):
        manifest, md = self.resultado()
        primeira = next(e for e in manifest["evidence"] if e.get("rota") == "/tela")
        b = bloco_da(md, primeira)
        self.assertTrue(b.startswith(f"### 1. {self.LEGENDA_1}\n"), b)
        linhas = b.splitlines()
        onde = linha_inteira(b, f"- [ ] **Onde conferir:** {ONDE}")
        nao = linha_inteira(b, f"**Não prova:** {NAO_PROVA}")
        self.assertEqual(len(onde), 1, b)
        self.assertEqual(len(nao), 1, b)
        imagem = next(i for i, l in enumerate(linhas) if l.startswith("!["))
        detalhes = next(i for i, l in enumerate(linhas) if l.startswith("<details>"))
        self.assertLess(onde[0], nao[0], "Onde conferir vem antes de Não prova")
        self.assertLess(nao[0], imagem, "Não prova vem antes do print")
        self.assertLess(imagem, detalhes, "o print vem antes da transcrição recolhida")

    def test_sem_nao_prova_o_bloco_nao_tem_a_linha(self):
        manifest, md = self.resultado()
        segunda = next(e for e in manifest["evidence"] if e.get("rota") == "/")
        b = bloco_da(md, segunda)
        self.assertTrue(b.startswith(f"### 2. {self.LEGENDA_2}\n"), b)
        self.assertEqual(len(linha_inteira(b, f"- [ ] **Onde conferir:** {self.ONDE_2}")), 1, b)
        self.assertNotIn("Não prova", b)

    def test_o_unico_checkbox_e_o_onde_conferir(self):
        _, md = self.resultado()
        caixas = [l for l in md.splitlines() if l.lstrip().startswith("- [")]
        self.assertEqual(len(caixas), 2, md)
        for l in caixas:
            self.assertTrue(l.startswith("- [ ] **Onde conferir:** "), l)

    def test_o_script_nao_escreve_legenda_sozinho(self):
        manifest, md = self.resultado()
        for ev in manifest["evidence"]:
            self.assertNotIn("mostra", ev, ev["id"])
            self.assertNotIn("mostra_gerada", ev, ev["id"])
        for gerado in ("O print mostra", "tirado pelo comando do alvo", "aberta e carregada"):
            self.assertNotIn(gerado, md)

    def test_os_campos_da_legenda_vao_para_o_manifest(self):
        manifest, _ = self.resultado()
        por_rota = {e["rota"]: json.dumps(e, ensure_ascii=False) for e in manifest["evidence"]}
        self.assertIn(ONDE, por_rota["/tela"])
        self.assertIn(NAO_PROVA, por_rota["/tela"])
        self.assertIn(self.ONDE_2, por_rota["/"])
        self.assertNotIn(NAO_PROVA, por_rota["/"])

    def test_sha256_do_print_principal(self):
        manifest, _ = self.resultado()
        hashes = []
        for ev in manifest["evidence"]:
            self.assertRegex(ev.get("sha256", ""), r"^[0-9a-f]{64}$", ev["id"])
            self.assertEqual(ev["sha256"], hashlib.sha256(Path(ev["path"]).read_bytes()).hexdigest(), ev["id"])
            hashes.append(ev["sha256"])
        self.assertEqual(len(set(hashes)), 2, "cada print tem o seu hash")

    def test_executor_e_o_user_name_do_git_do_repo_de_trabalho(self):
        manifest, _ = self.resultado()
        self.assertEqual(manifest.get("executor"), EXECUTORA)

    def test_manifest_continua_com_commit_ambiente_e_hora(self):
        manifest, _ = self.resultado()
        self.assertEqual(manifest["commit"], COMMIT)
        self.assertEqual(manifest["alvo"], "telas")
        self.assertRegex(manifest["capturado_em"], HORA_ISO)

    def test_linha_de_contexto_por_evidencia(self):
        manifest, md = self.resultado()
        for ev in manifest["evidence"]:
            b = bloco_da(md, ev)
            sha = ev.get("sha256") or ""
            self.assertRegex(sha, r"^[0-9a-f]{64}$", ev["id"])
            com_hash = [l for l in b.splitlines() if sha[:12] in l]
            self.assertEqual(len(com_hash), 1, f"uma linha de contexto com o hash em {ev['id']}:\n{b}")
            linha = com_hash[0]
            self.assertNotIn(sha[:13], linha, "os 12 primeiros caracteres do sha256, não mais")
            self.assertIn(self.AMBIENTE, linha)
            self.assertIn(COMMIT[:7], linha, "o commit curto")
            self.assertNotIn(COMMIT, linha, "o commit curto, não o inteiro")
            self.assertIn(EXECUTORA, linha)
            hora = HORA_ISO.search(linha)
            self.assertIsNotNone(hora, f"hora ISO 8601 com fuso na linha: {linha}")
            quando = datetime.fromisoformat(hora.group(0).replace("Z", "+00:00"))
            self.assertLess(abs((datetime.now(timezone.utc) - quando).total_seconds()), 15 * 60, linha)


@unittest.skipUnless(GIT, "git não encontrado")
class ExecutorSemGit(CapturaSimuladaBase):
    """Regra 4: fora de um repo (e sem user.name no git), o executor é o $USER."""

    def test_executor_e_o_user_fora_de_repo(self):
        fora = self.tmp / "fora-de-repo"
        fora.mkdir()
        alvo = {"nome": "telas", "descricao": "ambiente simulado",
                "frontend": {"url": "http://localhost:5173", "rotasPermitidas": ["/"], "comando": self.comando}}
        self.capturar_de_verdade(alvo, {"rotas": [{"rota": "/", "legenda": "A página abre", "onde": "o título: espero Início"}]}, fora, USER="fulano-sem-git")
        manifest, md = self.resultado()
        self.assertEqual(manifest.get("executor"), "fulano-sem-git")
        self.assertIn("fulano-sem-git", bloco_da(md, manifest["evidence"][0]))


class ServidorDeTeste:
    """Servidor HTTP local: guarda o caminho de cada chamada e devolve JSON."""

    def __init__(self):
        self.recebido = []
        dono = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                dono.recebido.append(self.path.split("?")[0])
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"caminho": self.path}).encode())

            def log_message(self, *a):
                pass

        self.httpd = http.server.HTTPServer(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def parar(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@unittest.skipUnless(GIT and FERRAMENTAS, "tmux, xh, fx e freeze não encontrados (PATH ou ~/.local/share/evidencias/bin)")
class CapturaPorAfirmacao(CapturaSimuladaBase):
    """Regra 2 de ponta a ponta: cada grupo de `afirmacoesApi` vira a sua captura de terminal e a sua evidência."""

    LEGENDA_1 = "A API devolve um e dois"
    ONDE_1 = "o corpo de /api/um e de /api/dois: espero o caminho de cada um; 404 provaria o contrário"
    LEGENDA_2 = "A API devolve três"
    ONDE_2 = "o corpo de /api/tres: espero o caminho; 500 provaria o contrário"

    def setUp(self):
        super().setUp()
        self.srv = ServidorDeTeste()
        self.addCleanup(self.srv.parar)
        self.alvo_api = {"nome": "api-local", "descricao": "api simulada", "api": {"base": self.srv.base}}

    def terminais(self, manifest):
        return [e for e in manifest["evidence"] if e["kind"] == "terminal"]

    def capturar_grupos(self):
        roteiro = {"afirmacoesApi": [
            {"legenda": self.LEGENDA_1, "onde": self.ONDE_1, "naoProva": NAO_PROVA, "chamadas": [{"caminho": "/api/um"}, {"caminho": "/api/dois"}]},
            {"legenda": self.LEGENDA_2, "onde": self.ONDE_2, "chamadas": [{"caminho": "/api/tres"}]},
        ]}
        self.capturar_de_verdade(self.alvo_api, roteiro, self.repo_de_trabalho())
        return self.resultado()

    def test_um_print_e_uma_evidencia_por_grupo_na_ordem_da_lista(self):
        manifest, md = self.capturar_grupos()
        t = self.terminais(manifest)
        self.assertEqual([e["id"] for e in t], ["terminal-1", "terminal-2"])
        self.assertNotEqual(t[0]["path"], t[1]["path"])
        for e in t:
            self.assertTrue(Path(e["path"]).is_file(), e["path"])
            self.assertEqual(e["sha256"], hashlib.sha256(Path(e["path"]).read_bytes()).hexdigest())
        self.assertEqual(self.srv.recebido, ["/api/um", "/api/dois", "/api/tres"])

    def test_cada_captura_so_tem_as_chamadas_do_seu_grupo(self):
        manifest, _ = self.capturar_grupos()
        um, dois = self.terminais(manifest)
        self.assertIn("/api/um", um["texto"])
        self.assertIn("/api/dois", um["texto"])
        self.assertNotIn("/api/tres", um["texto"])
        self.assertIn("/api/tres", dois["texto"])
        self.assertNotIn("/api/um", dois["texto"])
        self.assertNotIn("/api/dois", dois["texto"])

    def test_cada_grupo_tem_o_seu_bloco_na_secao(self):
        manifest, md = self.capturar_grupos()
        um, dois = self.terminais(manifest)
        b1, b2 = bloco_da(md, um), bloco_da(md, dois)
        self.assertTrue(b1.startswith(f"### 1. {self.LEGENDA_1}\n"), b1)
        self.assertTrue(b2.startswith(f"### 2. {self.LEGENDA_2}\n"), b2)
        self.assertEqual(len(linha_inteira(b1, f"- [ ] **Onde conferir:** {self.ONDE_1}")), 1, b1)
        self.assertEqual(len(linha_inteira(b1, f"**Não prova:** {NAO_PROVA}")), 1, b1)
        self.assertEqual(len(linha_inteira(b2, f"- [ ] **Onde conferir:** {self.ONDE_2}")), 1, b2)
        self.assertNotIn("Não prova", b2)
        self.assertIn(um["sha256"][:12], b1)
        self.assertIn(dois["sha256"][:12], b2)
        self.assertLess(md.index(b1), md.index(b2))

    def test_forma_curta_e_um_grupo_so(self):
        roteiro = {"chamadas": [{"caminho": "/api/um"}, {"caminho": "/api/dois"}], "legendaChamadas": self.LEGENDA_1, "ondeChamadas": self.ONDE_1}
        self.capturar_de_verdade(self.alvo_api, roteiro, self.repo_de_trabalho())
        manifest, md = self.resultado()
        t = self.terminais(manifest)
        self.assertEqual(len(t), 1, [e["id"] for e in t])
        self.assertIn("/api/um", t[0]["texto"])
        self.assertIn("/api/dois", t[0]["texto"])
        b = bloco_da(md, t[0])
        self.assertTrue(b.startswith(f"### 1. {self.LEGENDA_1}\n"), b)
        self.assertEqual(len(linha_inteira(b, f"- [ ] **Onde conferir:** {self.ONDE_1}")), 1, b)
        for ev in manifest["evidence"]:
            self.assertNotIn("mostra", ev)
            self.assertNotIn("mostra_gerada", ev)


if __name__ == "__main__":
    unittest.main()
