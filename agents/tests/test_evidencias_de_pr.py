"""O script da skill `evidencias-de-pr` (agents/skills/evidencias-de-pr/scripts/evidencias.mjs): validação do
alvo e do roteiro (inclusive os passos das telas), os erros de uso do `fotografar`, o comando `alvos`, a regra do
status esperado e as regras puras dos passos (bloquear, guarda de rota, transcrição).

Sem rede, sem navegador e sem `instalar`: a validação roda antes de carregar o playwright, então estes testes
passam numa máquina que nunca o instalou. Cada teste monta HOME e XDG_* temporários; o que o teste grava são
alvos com nomes genéricos. Captura de verdade não se testa aqui (precisa de UAT, tmux e Chromium)."""

import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.dont_write_bytecode = True
SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "evidencias-de-pr" / "scripts" / "evidencias.mjs"
NODE = shutil.which("node")
# Onde o `instalar` manda pôr freeze, fx e xh: o teste que usa os binários procura aqui além do PATH.
BIN_REAL = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "evidencias" / "bin"
PATH_COM_BIN = os.pathsep.join([os.environ.get("PATH", ""), str(BIN_REAL)])
FERRAMENTAS = all(shutil.which(b, path=PATH_COM_BIN) for b in ("tmux", "xh", "fx", "freeze"))

ALVO_COMPLETO = {
    "nome": "completo",
    "repos": ["owner/repo"],
    "descricao": "ambiente de exemplo",
    "notas": ["uma nota"],
    "frontend": {"url": "http://localhost:5173", "rotas": ["/", "/tela"], "rotasPermitidas": ["/", "/tela"]},
    "api": {
        "base": "http://localhost:5180",
        "metodosPermitidos": ["GET"],
        "caminhosPermitidos": ["/api/health", "/api/lista"],
    },
    "grafana": {
        "url": "http://127.0.0.1:1",
        "loki": {"datasourceUid": "loki", "query": '{app="x"} |= "{trace_id}"'},
        "prometheus": {"dashboardUid": "abc", "datasourceUid": "prom", "paineis": [{"id": 1, "titulo": "Painel"}]},
    },
}
# O Onde conferir de um item de roteiro: o script só confere que existe e que é de uma linha.
ONDE = "o campo X: espero Y; Z provaria o contrário"
ALVO_SO_API = {"repos": ["outro/repo"], "api": {"base": "http://localhost:5180"}}
ALVO_COM_ENTRAR = {
    "nome": "com-entrar",
    "frontend": {"url": "http://localhost:5173", "rotasPermitidas": ["/", "/tela"], "entrar": "/entrar"},
}


@unittest.skipUnless(NODE, "node não encontrado: o script só se testa com ele")
class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="evid-pr-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home = self.tmp / "home"
        self.config = self.tmp / "config"
        self.state = self.tmp / "state"
        self.data = self.tmp / "data"
        for d in (self.home, self.config, self.state, self.data):
            d.mkdir()
        self.alvos = self.config / "evidencias" / "alvos"
        self.alvos.mkdir(parents=True)

    def alvo(self, nome, conteudo):
        texto = conteudo if isinstance(conteudo, str) else json.dumps(conteudo)
        (self.alvos / f"{nome}.json").write_text(texto, encoding="utf-8")

    def roteiro(self, conteudo):
        arq = self.tmp / "roteiro.json"
        arq.write_text(conteudo if isinstance(conteudo, str) else json.dumps(conteudo), encoding="utf-8")
        return str(arq)

    def rodar(self, *args, **env_extra):
        env = dict(
            os.environ,
            HOME=str(self.home),
            XDG_CONFIG_HOME=str(self.config),
            XDG_STATE_HOME=str(self.state),
            XDG_DATA_HOME=str(self.data),
        )
        env.update(env_extra)
        return subprocess.run([NODE, "--no-warnings", str(SCRIPT), *args], capture_output=True, text=True, env=env, timeout=60)

    def js(self, body, **env_extra):
        """Roda `body` (módulo ESM) com `m` = o módulo do script; o que ele imprime é JSON."""
        script = 'import * as m from "%s"\n%s' % (SCRIPT.as_uri(), body)
        done = subprocess.run(
            [NODE, "--no-warnings", "--input-type=module", "-e", script],
            capture_output=True, text=True, env=dict(os.environ, HOME=str(self.home), **env_extra), timeout=60,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)


class UsoBase(Base):
    """Erro de uso: exit 1, a mensagem certa, e nada criado (nem pasta de saída, nem pasta de dados)."""

    def setUp(self):
        super().setUp()
        self.alvo("completo", ALVO_COMPLETO)
        self.alvo("so-api", ALVO_SO_API)
        self.alvo("com-entrar", ALVO_COM_ENTRAR)
        self.out = self.tmp / "saida"

    def uso(self, roteiro, *trechos, alvo="completo", extra=()):
        args = ["capturar", "--alvo", alvo, "--out", str(self.out)]
        if roteiro is not None:
            args += ["--roteiro", self.roteiro(roteiro)]
        done = self.rodar(*args, *extra)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertEqual(done.stdout, "")
        self.assertIn("erro de uso", done.stderr)
        for t in trechos:
            self.assertIn(t, done.stderr)
        self.assertFalse(self.out.exists(), "criou a pasta de saída")
        self.assertFalse((self.state / "evidencias").exists(), "criou a pasta de estado")
        self.assertEqual(list(self.data.iterdir()), [], "mexeu na pasta de dados")
        return done.stderr


class UsoDeCapturar(UsoBase):
    def test_chave_desconhecida_no_topo(self):
        self.uso({"foo": 1, "rotas": ["/"]}, 'chave desconhecida "foo"')

    def test_chave_desconhecida_dentro_de_item(self):
        self.uso({"chamadas": [{"caminho": "/api/health", "foo": 1}]}, "roteiro.chamadas[0]", 'chave desconhecida "foo"')
        self.uso({"rotas": [{"rota": "/", "titulo": "x"}]}, "roteiro.rotas[0]", 'chave desconhecida "titulo"')
        self.uso({"loki": [{"query": "q", "x": 1}]}, "roteiro.loki[0]", 'chave desconhecida "x"')
        self.uso({"paineis": [{"id": 1, "y": 2}]}, "roteiro.paineis[0]", 'chave desconhecida "y"')

    def test_roteiro_que_nao_e_objeto(self):
        for texto in ("null", "[]", "3", '"texto"'):
            self.uso(texto, "o JSON deve ser um objeto")

    def test_roteiro_json_quebrado(self):
        self.uso("{ quebrado", "JSON inválido")

    def test_roteiro_vazio(self):
        self.uso({}, "roteiro sem nenhuma evidência")
        self.uso({"rotulo": "x", "chamadas": [], "rotas": []}, "roteiro sem nenhuma evidência")

    def test_rota_fora_de_rotas_permitidas(self):
        self.uso({"rotas": ["/perfil"]}, "rota /perfil recusada", "frontend.rotasPermitidas")

    def test_rota_com_outro_host(self):
        self.uso({"rotas": ["//outro.host/x"]}, "uma única")

    def test_metodo_e_caminho_fora_das_listas(self):
        err = self.uso({"chamadas": [{"metodo": "POST", "caminho": "/api/health"}]}, "api.metodosPermitidos")
        self.assertNotIn("api.caminhosPermitidos", err)
        self.uso({"chamadas": [{"caminho": "/api/outra"}]}, "api.caminhosPermitidos")

    def test_caminho_de_chamada_com_outro_host(self):
        self.uso({"chamadas": [{"caminho": "//outro.host/api"}]}, "uma única")

    def test_fx_com_grep(self):
        self.uso({"chamadas": [{"caminho": "/api/health", "fx": ".a", "grep": "b"}]}, '"fx" e "grep" não se misturam')

    def test_filtro_com_quebra_de_linha(self):
        self.uso({"chamadas": [{"caminho": "/api/health", "grep": "a\nb"}]}, "sem quebra de linha")

    def test_legenda_com_quebra_de_linha(self):
        self.uso({"rotas": [{"rota": "/", "legenda": "a\nb"}]}, "legenda deve ser texto de uma linha")
        self.uso({"chamadas": [{"caminho": "/api/health"}], "legendaChamadas": "a\nb"}, "roteiro.legendaChamadas")

    def test_item_de_rotas_em_texto_puro_e_erro(self):
        """Sem objeto não há onde pôr a Afirmação e o Onde conferir; a mensagem diz a forma, e o resto do item ainda é conferido."""
        err = self.uso({"rotas": ["/", "/perfil"]}, "roteiro.rotas[0]: o item em texto puro não vale", '"legenda"', '"onde"')
        self.assertIn("rota /perfil recusada", err)

    def test_valor_que_nao_e_lista_e_erro_de_uso_e_nunca_pilha_de_javascript(self):
        for chave in ("chamadas", "afirmacoesApi", "rotas", "loki", "paineis"):
            for valor in ("x", {}, {"a": 1}, 3, True):
                err = self.uso({chave: valor}, f"roteiro.{chave}: deve ser uma lista")
                self.assertNotIn("is not a function", err)
                self.assertNotIn("erro:", err)

    def test_afirmacoes_api_que_nao_e_lista_de_grupos_com_chamadas(self):
        self.uso({"afirmacoesApi": "x"}, "roteiro.afirmacoesApi: deve ser uma lista")
        self.uso({"afirmacoesApi": ["x"]}, "roteiro.afirmacoesApi[0]: deve ser")
        for chamadas in (None, [], "x"):
            self.uso({"afirmacoesApi": [{"legenda": "x", "onde": ONDE, "chamadas": chamadas}]}, "roteiro.afirmacoesApi[0]", '"chamadas" deve ser uma lista não vazia')
        self.uso({"afirmacoesApi": [{"legenda": "x", "onde": ONDE, "chamadas": [{"caminho": "/api/health"}], "foo": 1}]}, "roteiro.afirmacoesApi[0]", 'chave desconhecida "foo"')

    def test_nao_prova_das_chamadas_e_de_uma_linha_e_so_vale_com_chamadas(self):
        curta = {"chamadas": [{"caminho": "/api/health"}], "legendaChamadas": "x", "ondeChamadas": ONDE}
        self.uso({**curta, "naoProvaChamadas": "a\nb"}, "roteiro.naoProvaChamadas")
        self.uso({"rotas": [{"rota": "/", "legenda": "x", "onde": ONDE}], "legendaChamadas": "x", "ondeChamadas": ONDE}, "só valem com", "chamadas")

    def test_trace_id_sem_chamada(self):
        self.uso({"loki": [{"query": '{app="x"} |= "{trace_id}"'}]}, "{trace_id}", "nenhuma chamada")

    def test_pedir_o_que_o_alvo_nao_tem(self):
        self.uso({"rotas": ["/"]}, 'o alvo "so-api" não tem frontend', alvo="so-api")
        self.uso({"loki": [{"query": "q"}]}, 'o alvo "so-api" não tem grafana', alvo="so-api")
        self.uso({"paineis": [{"id": 1}]}, 'o alvo "so-api" não tem grafana', alvo="so-api")

    def test_esperado_invalido(self):
        for valor in (99, 600, "200", [], [200, "x"], 200.5, True):
            self.uso({"chamadas": [{"caminho": "/api/health", "esperado": valor}]}, '"esperado" deve ser inteiro de 100 a 599')

    def test_roteiro_com_flags_de_captura(self):
        self.uso({"rotas": ["/"]}, "--rota não se mistura com --roteiro", extra=["--rota", "/"])
        self.uso({"rotas": ["/"]}, "--rotulo não se mistura com --roteiro", extra=["--rotulo", "x"])
        self.uso({"rotas": ["/"]}, "--chamada não se mistura com --roteiro", extra=["--chamada", "GET /api/health"])

    def test_lista_todos_os_problemas_de_uma_vez(self):
        err = self.uso({"foo": 1, "rotas": ["/perfil"], "chamadas": [{"metodo": "POST", "caminho": "/api/health"}]})
        for trecho in ('chave desconhecida "foo"', "rota /perfil recusada", "api.metodosPermitidos"):
            self.assertIn(trecho, err)

    def test_alvo_inexistente(self):
        self.uso({"rotas": ["/"]}, 'alvo "nao-existe" não existe', alvo="nao-existe")

    def test_alvo_que_nao_e_objeto(self):
        self.alvo("nulo", "null")
        self.uso({"rotas": ["/"]}, "o JSON deve ser um objeto", alvo="nulo")

    def test_alvo_com_json_quebrado(self):
        self.alvo("quebrado", "{ nope")
        self.uso({"rotas": ["/"]}, "JSON inválido", alvo="quebrado")

    def test_alvo_com_url_invalida(self):
        self.alvo("sem-url", {"frontend": {"url": "isto nao e url"}, "api": {"base": "x"}, "grafana": {"url": "y"}})
        self.uso({"rotas": ["/"]}, "frontend.url não é uma URL", "api.base não é uma URL", "grafana.url não é uma URL", alvo="sem-url")

    def test_alvo_com_esperado_invalido_nas_chamadas_padrao(self):
        self.alvo("padrao", {"api": {"base": "http://localhost:1", "chamadasPadrao": [{"caminho": "/x", "esperado": 42}]}})
        self.uso(None, "api.chamadasPadrao[0].esperado", alvo="padrao")

    def test_sem_roteiro_e_sem_chamada_padrao_nao_ha_evidencia_de_api(self):
        self.alvo("so-api-sem-padrao", {"api": {"base": "http://localhost:1"}})
        self.uso(None, "não tem nenhuma evidência", alvo="so-api-sem-padrao")


class UsoDeCapturarComPassos(UsoBase):
    """Os campos novos de um item de `rotas`: bloquear, urlEsperada e passos."""

    def tela(self, **campos):
        return {"rotas": [{"rota": "/tela", **campos}]}

    def passos(self, *passos):
        return self.tela(passos=list(passos))

    ESPERA = {"esperar": "Pronto"}

    def test_chave_desconhecida_no_item_e_no_passo(self):
        self.uso(self.tela(passo=[]), "roteiro.rotas[0]", 'chave desconhecida "passo"')
        self.uso(self.passos({"clicar": "A", "foo": 1}, self.ESPERA), "roteiro.rotas[0].passos[0]", 'chave desconhecida "foo"')

    def test_passo_sem_verbo(self):
        self.uso(self.passos({}, self.ESPERA), "roteiro.rotas[0].passos[0]", "sem verbo")
        self.uso(self.passos({"valor": "x"}, self.ESPERA), "sem verbo")

    def test_passo_com_dois_verbos(self):
        self.uso(self.passos({"clicar": "A", "esperar": "B"}, self.ESPERA), "mais de um verbo (clicar, esperar)")

    def test_verbo_desconhecido(self):
        self.uso(self.passos({"pular": "A"}, self.ESPERA), 'verbo desconhecido "pular"', "valem: clicar, preencher")

    def test_passo_que_nao_e_objeto(self):
        self.uso(self.passos("clicar", self.ESPERA), "roteiro.rotas[0].passos[0]", "deve ser um objeto")

    def test_passos_que_nao_e_lista_ou_vazio(self):
        for valor in ([], "x", {"esperar": "a"}, None, 3):
            self.uso(self.tela(passos=valor), "passos: deve ser uma lista não vazia")

    def test_preencher_e_selecionar_sem_valor(self):
        self.uso(self.passos({"preencher": "Início"}, self.ESPERA), '"preencher" precisa de "valor"')
        self.uso(self.passos({"selecionar": "Dia"}, self.ESPERA), '"selecionar" precisa de "valor"')

    def test_valor_so_com_preencher_ou_selecionar(self):
        self.uso(self.passos({"clicar": "A", "valor": "x"}, self.ESPERA), '"valor" só vale com preencher ou selecionar')

    def test_n_e_papel(self):
        for n in (0, -1, 1.5, "2", True, None):
            self.uso(self.passos({"clicar": "A", "n": n}, self.ESPERA), '"n" deve ser inteiro a partir de 1')
        self.uso(self.passos({"clicar": "A", "papel": "heading"}, self.ESPERA), '"papel" deve ser um de: button')
        self.uso(self.passos({"tecla": "Tab", "n": 1}, self.ESPERA), '"n" só vale com clicar')
        self.uso(self.passos({"tecla": "Tab", "papel": "link"}, self.ESPERA), '"papel" só vale com clicar')

    def test_texto_com_quebra_de_linha(self):
        for verbo in ("clicar", "esperar", "tecla"):
            self.uso(self.passos({verbo: "a\nb"}, self.ESPERA), f'"{verbo}" deve ser texto de uma linha')
        self.uso(self.passos({"preencher": "A", "valor": "a\nb"}, self.ESPERA), '"valor" deve ser texto de uma linha')
        self.uso(self.passos({"clicar": "", "x": 1}, self.ESPERA), '"clicar" deve ser texto de uma linha')

    def test_apagar_cookies_so_com_true(self):
        for valor in (False, "sim", 1):
            self.uso(self.passos({"apagarCookies": valor}, self.ESPERA), '"apagarCookies" deve ser true')

    def test_passos_sem_esperar_no_fim(self):
        self.uso(self.passos({"clicar": "A"}), 'o último passo tem de ser "esperar"')
        self.uso(self.passos({"esperar": "A"}, {"clicar": "B"}), 'o último passo tem de ser "esperar"')

    def test_bloquear_que_nao_e_lista_de_caminhos(self):
        for valor in ("/api/x", [], [1], ["api/x"], ["//host/x"], ["/api/x?a=1"], ["/ok", "x"], {"a": 1}):
            self.uso(self.tela(bloquear=valor), '"bloquear" deve ser uma lista não vazia de caminhos')

    def test_url_esperada(self):
        for valor in ("tela", "//host", 3, "/entrar?a=1"):
            self.uso(self.tela(urlEsperada=valor), '"urlEsperada" deve ser um caminho')
        self.uso(self.tela(urlEsperada="/perfil"), "urlEsperada /perfil recusada", "frontend.rotasPermitidas")

    def test_permite_escrita_do_alvo_deve_ser_booleano(self):
        self.alvo("escrita-ruim", {"frontend": {"url": "http://localhost:5173", "permiteEscrita": "sim"}})
        self.uso({"rotas": ["/"]}, "frontend.permiteEscrita deve ser true ou false", alvo="escrita-ruim")

    def test_lista_todos_os_problemas_dos_passos_de_uma_vez(self):
        err = self.uso(self.tela(bloquear="x", urlEsperada="/perfil", passos=[{}, {"clicar": "A", "esperar": "B"}, {"preencher": "x"}]))
        for trecho in ('"bloquear" deve ser', "urlEsperada /perfil recusada", "passos[0]", "passos[1]", "passos[2]", "precisa de"):
            self.assertIn(trecho, err)

    def test_item_valido_passa_da_validacao(self):
        """Sem erro de uso: o que sobra é só a falta do playwright (a pasta de dados é vazia neste teste)."""
        item = {
            "rota": "/tela", "legenda": "Abre", "onde": ONDE, "bloquear": ["/api/x"], "urlEsperada": "/entrar",
            "passos": [
                {"clicar": "A", "papel": "button", "n": 2}, {"preencher": "Início", "valor": "20:00"}, {"selecionar": "Dia", "valor": "Quarta"},
                {"tecla": "Escape"}, {"apagarCookies": True}, {"esperar": "Pronto"},
            ],
        }
        for alvo in ("completo", "com-entrar"):
            item_alvo = dict(item, urlEsperada="/tela" if alvo == "completo" else "/entrar")
            done = self.rodar("capturar", "--alvo", alvo, "--out", str(self.out), "--roteiro", self.roteiro({"rotas": [item_alvo]}))
            self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
            self.assertNotIn("erro de uso", done.stderr)
            self.assertIn("playwright não encontrado", done.stderr)
            self.assertFalse(self.out.exists())

    def test_url_esperada_entrar_so_vale_se_o_alvo_diz_qual_e(self):
        self.uso(self.tela(urlEsperada="/entrar"), "urlEsperada /entrar recusada", alvo="completo")


class UsoDeFotografar(Base):
    """`fotografar`: o que se recusa antes de abrir navegador (exit 1, nada criado)."""

    def setUp(self):
        super().setUp()
        self.alvo("completo", ALVO_COMPLETO)
        self.alvo("so-api", ALVO_SO_API)
        self.out = self.tmp / "saida"

    def uso(self, *trechos, alvo="completo", args=None):
        if args is None:
            args = ["--rota", "/tela", "--legenda", "Uma linha", "--onde", "o campo: espero x", "--out", str(self.out)]
        done = self.rodar("fotografar", "--alvo", alvo, *args)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertEqual(done.stdout, "")
        self.assertIn("erro de uso", done.stderr)
        for t in trechos:
            self.assertIn(t, done.stderr)
        self.assertFalse(self.out.exists(), "criou a pasta de saída")
        self.assertFalse((self.state / "evidencias").exists(), "criou a pasta de estado")
        self.assertEqual(list(self.data.iterdir()), [], "mexeu na pasta de dados")
        return done.stderr

    def test_falta_rota(self):
        self.uso("falta --rota", args=["--legenda", "x", "--out", str(self.out)])

    def test_falta_legenda(self):
        self.uso("falta --legenda", args=["--rota", "/tela", "--out", str(self.out)])

    def test_falta_out(self):
        self.uso("falta --out", args=["--rota", "/tela", "--legenda", "x", "--onde", "y"])

    def test_falta_onde(self):
        self.uso("falta --onde", args=["--rota", "/tela", "--legenda", "x", "--out", str(self.out)])

    def test_onde_e_nao_prova_de_uma_linha(self):
        base = ["--rota", "/tela", "--legenda", "x", "--out", str(self.out)]
        self.uso("--onde deve ser texto de uma linha", args=[*base, "--onde", "a\nb"])
        self.uso("--onde deve ser texto de uma linha", args=[*base, "--onde", "  "])
        self.uso("--nao-prova deve ser texto de uma linha", args=[*base, "--onde", "y", "--nao-prova", "a\nb"])

    def test_legenda_com_quebra_de_linha(self):
        self.uso("--legenda deve ser texto de uma linha", args=["--rota", "/tela", "--legenda", "a\nb", "--out", str(self.out)])
        self.uso("--legenda deve ser texto de uma linha", args=["--rota", "/tela", "--legenda", "  ", "--out", str(self.out)])

    def test_rotulo_com_quebra_de_linha(self):
        self.uso("--rotulo deve ser texto de uma linha", args=["--rota", "/tela", "--legenda", "x", "--rotulo", "a\nb", "--out", str(self.out)])

    def test_rota_fora_de_rotas_permitidas(self):
        self.uso("--rota: /perfil recusada", "frontend.rotasPermitidas",
                 args=["--rota", "/perfil", "--legenda", "x", "--out", str(self.out)])

    def test_rota_com_outro_host_ou_sem_barra(self):
        self.uso("uma única", args=["--rota", "//outro.host/x", "--legenda", "x", "--out", str(self.out)])
        self.uso("uma única", args=["--rota", "tela", "--legenda", "x", "--out", str(self.out)])

    def test_uma_rota_so(self):
        self.uso("--rota só pode vir uma vez", args=["--rota", "/", "--rota", "/tela", "--legenda", "x", "--out", str(self.out)])

    def test_alvo_sem_frontend(self):
        self.uso('o alvo "so-api" não tem frontend', alvo="so-api")

    def test_alvo_inexistente(self):
        self.uso('alvo "nao-existe" não existe', alvo="nao-existe")

    def test_lista_todos_os_problemas_de_uma_vez(self):
        err = self.uso(args=["--rota", "/perfil", "--legenda", "a\nb"])
        for trecho in ("falta --out", "--rota: /perfil recusada", "--legenda deve ser texto de uma linha"):
            self.assertIn(trecho, err)

    def test_pasta_com_so_um_dos_dois_arquivos(self):
        self.out.mkdir()
        (self.out / "manifest.json").write_text("{}", encoding="utf-8")
        done = self.rodar("fotografar", "--alvo", "completo", "--rota", "/tela", "--legenda", "x", "--onde", "y", "--out", str(self.out))
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("manifest.json sem evidencias.md", done.stderr)
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["manifest.json"])

    def test_manifest_que_nao_e_manifest(self):
        self.out.mkdir()
        (self.out / "manifest.json").write_text("[]", encoding="utf-8")
        (self.out / "evidencias.md").write_text("", encoding="utf-8")
        done = self.rodar("fotografar", "--alvo", "completo", "--rota", "/tela", "--legenda", "x", "--onde", "y", "--out", str(self.out))
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("não é um manifest", done.stderr)

    def test_pedido_valido_so_para_no_playwright_ausente(self):
        done = self.rodar("fotografar", "--alvo", "completo", "--rota", "/tela", "--legenda", "x", "--onde", "y", "--nao-prova", "z", "--out", str(self.out))
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertNotIn("erro de uso", done.stderr)
        self.assertIn("playwright não encontrado", done.stderr)
        self.assertFalse(self.out.exists())


class RegrasDosPassos(Base):
    """As regras puras: bloquear, guarda de rota do caminho final e a transcrição dos passos."""

    def avaliar(self, expressao):
        return self.js("console.log(JSON.stringify(%s))" % expressao)

    def test_caminho_bloqueado(self):
        bloquear = ["/api/exemplo", "/api/outro"]
        casos = {
            "/api/exemplo": True,
            "/api/exemplo/1": True,
            "/api/exemplo?x=1": True,
            "/api/exemplo/": True,
            "/api/outro/a/b?x=1": True,
            "/api/exemplos": False,
            "/api/exemplo-2": False,
            "/api": False,
            "/x/api/exemplo": False,
            "/": False,
        }
        for caminho, esperado in casos.items():
            r = self.avaliar("m.caminhoBloqueado(%s, %s)" % (json.dumps(caminho), json.dumps(bloquear)))
            self.assertEqual(r, esperado, caminho)
        self.assertFalse(self.avaliar("m.caminhoBloqueado('/a', undefined)"))
        self.assertFalse(self.avaliar("m.caminhoBloqueado('/a', [])"))

    def test_guarda_de_rota(self):
        frontend = {"rotasPermitidas": ["/", "/tela"], "entrar": "/entrar"}

        def guarda(caminho, fe=frontend):
            return self.avaliar("m.guardaDeRota(%s, %s)" % (json.dumps(caminho), json.dumps(fe)))

        for bom in ("/", "/tela", "/tela/", "/entrar", "/entrar/"):
            self.assertTrue(guarda(bom)["ok"], bom)
        for ruim in ("/perfil", "/tela/outra", "/entrar/recusado", "/telas"):
            r = guarda(ruim)
            self.assertFalse(r["ok"], ruim)
            self.assertEqual(r["motivo"], f"caminho final {ruim} fora das rotas permitidas [/, /tela] (frontend.rotasPermitidas)")
        self.assertTrue(guarda("/qualquer", {})["ok"], "sem rotasPermitidas não há guarda")
        self.assertFalse(guarda("/entrar", {"rotasPermitidas": ["/"]})["ok"], "sem `entrar` no alvo, a tela de entrar não passa")

    def test_transcricao_dos_passos(self):
        passos = [
            {"clicar": "+ Novo horário"}, {"clicar": "Salvar", "papel": "button", "n": 2}, {"preencher": "Início", "valor": "20:00"},
            {"selecionar": "Dia da semana", "valor": "Quarta"}, {"tecla": "Escape"}, {"apagarCookies": True}, {"esperar": "Dia da semana", "ok": True},
        ]
        self.assertEqual(
            self.avaliar("m.transcricaoDosPassos(%s)" % json.dumps(passos)),
            [
                '1. clicar "+ Novo horário"',
                '2. clicar "Salvar" (papel button, n 2)',
                '3. preencher "Início" com "20:00"',
                '4. selecionar "Quarta" em "Dia da semana"',
                "5. tecla Escape",
                "6. apagarCookies",
                '7. esperar "Dia da semana"',
            ],
        )


class Alvos(Base):
    def setUp(self):
        super().setUp()
        self.alvo("bom", ALVO_COMPLETO)
        self.alvo("outro", ALVO_SO_API)
        self.alvo("quebrado", "{ nope")
        self.alvo("invalido", {"repos": "owner/repo", "api": {"base": 1}})

    def listar(self, *extra):
        done = self.rodar("alvos", *extra)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_lista_os_bons_e_separa_os_invalidos(self):
        r = self.listar()
        self.assertEqual([a["nome"] for a in r["alvos"]], ["bom", "outro"])
        self.assertEqual(sorted(Path(i["arquivo"]).name for i in r["invalidos"]), ["invalido.json", "quebrado.json"])
        erros = {Path(i["arquivo"]).name: i["erro"] for i in r["invalidos"]}
        self.assertIn("JSON inválido", erros["quebrado.json"])
        self.assertIn("repos deve ser lista", erros["invalido.json"])

    def test_campos_de_cada_alvo(self):
        bom = self.listar()["alvos"][0]
        self.assertEqual(bom["repos"], ["owner/repo"])
        self.assertEqual(bom["descricao"], "ambiente de exemplo")
        self.assertEqual(bom["notas"], ["uma nota"])
        self.assertEqual((bom["frontend"], bom["api"], bom["grafana"]), (True, True, True))
        self.assertEqual(bom["rotasPermitidas"], ["/", "/tela"])
        self.assertEqual(bom["metodosPermitidos"], ["GET"])
        self.assertEqual(bom["caminhosPermitidos"], ["/api/health", "/api/lista"])
        outro = self.listar()["alvos"][1]
        self.assertEqual((outro["frontend"], outro["api"], outro["grafana"]), (False, True, False))
        self.assertIsNone(outro["rotasPermitidas"])

    def test_filtro_por_repo(self):
        r = self.listar("--repo", "owner/repo")
        self.assertEqual([a["nome"] for a in r["alvos"]], ["bom"])
        self.assertEqual(len(r["invalidos"]), 2, "o alvo quebrado não some com o filtro")
        self.assertEqual(self.listar("--repo", "OWNER/Repo")["alvos"][0]["nome"], "bom")
        self.assertEqual(self.listar("--repo", "ninguem/nada")["alvos"], [])

    def test_sem_pasta_de_alvos(self):
        shutil.rmtree(self.config)
        self.assertEqual(self.listar(), {"alvos": [], "invalidos": []})

    def test_nao_cria_pasta_nenhuma(self):
        self.listar()
        self.assertFalse((self.state / "evidencias").exists())
        self.assertEqual(list(self.data.iterdir()), [])


class StatusEsperado(Base):
    """A regra que compara o status impresso pelo curl com o esperado da chamada."""

    def avaliar(self, esperado, code, rc=None):
        chamada = {"metodo": "GET", "caminho": "/api/x"}
        if esperado is not None:
            chamada["esperado"] = esperado
        return self.js(
            "console.log(JSON.stringify(m.avaliarStatus(%s, %s, %s)))"
            % (json.dumps(chamada), json.dumps(code), json.dumps(rc))
        )

    def test_sem_esperado_vale_qualquer_2xx(self):
        for code in (200, 201, 204, 299):
            self.assertTrue(self.avaliar(None, code)["ok"], code)
        for code in (100, 301, 401, 500):
            r = self.avaliar(None, code)
            self.assertFalse(r["ok"], code)
            self.assertEqual(r["motivo"], f"GET /api/x devolveu {code}, esperado 2xx")

    def test_esperado_inteiro(self):
        self.assertTrue(self.avaliar(401, 401)["ok"])
        r = self.avaliar(401, 200)
        self.assertFalse(r["ok"])
        self.assertEqual(r["motivo"], "GET /api/x devolveu 200, esperado 401")

    def test_esperado_lista(self):
        self.assertTrue(self.avaliar([200, 404], 404)["ok"])
        r = self.avaliar([200, 404], 500)
        self.assertEqual(r["motivo"], "GET /api/x devolveu 500, esperado 200 ou 404")

    def test_sem_status_nunca_passa(self):
        for code in (None, 0):
            r = self.avaliar(None, code, 7)
            self.assertFalse(r["ok"])
            self.assertEqual(r["motivo"], "GET /api/x não respondeu (xh sem status, saiu com 7)")
        self.assertFalse(self.avaliar(200, None)["ok"])
        self.assertIn("não respondeu", self.avaliar([200], 0)["motivo"])

    def test_forma_do_esperado(self):
        f = lambda v: self.js("console.log(JSON.stringify(m.esperadoOk(%s)))" % json.dumps(v))
        for bom in (100, 200, 599, [200], [200, 404]):
            self.assertTrue(f(bom), bom)
        for ruim in (99, 600, "200", [], [200, "x"], 200.5, None, True):
            self.assertFalse(f(ruim), ruim)


class UsoDoAlvoComXh(UsoBase):
    """A chamada é do xh: o que o alvo não pode mais ter e o que ele passa a dizer."""

    def test_args_curl_saiu(self):
        self.alvo("antigo", {"api": {"base": "http://localhost:1", "argsCurl": ["-b", "$EVID_COOKIES"]}})
        self.uso({"chamadas": [{"caminho": "/x"}]}, "api.argsCurl saiu", "tokenOrigem", alvo="antigo")

    def test_token_origem_e_texto_de_uma_linha(self):
        for valor in ("a\nb", "", 3, ["x"]):
            self.alvo("origem", {"api": {"base": "http://localhost:1", "tokenOrigem": valor}})
            self.uso({"chamadas": [{"caminho": "/x"}]}, "api.tokenOrigem deve ser texto de uma linha", alvo="origem")

    def test_cabecalhos_da_resposta_e_lista(self):
        self.alvo("cabecalhos", {"api": {"base": "http://localhost:1", "cabecalhosResposta": "date"}})
        self.uso({"chamadas": [{"caminho": "/x"}]}, "api.cabecalhosResposta deve ser lista de strings", alvo="cabecalhos")


class Doctor(Base):
    def test_exige_o_xh(self):
        """Com um PATH que só tem o node, o doctor lista o xh entre o que falta."""
        so_node = self.tmp / "so-node"
        so_node.mkdir()
        (so_node / "node").symlink_to(NODE)
        done = self.rodar("doctor", PATH=str(so_node))
        self.assertEqual(done.returncode, 1, done.stderr)
        r = json.loads(done.stdout)
        self.assertIsNone(r["xh"])
        self.assertTrue(any(f.startswith("xh:") for f in r["faltando"]), r["faltando"])
        self.assertNotIn("curl", r)


class RespostaDoXh(Base):
    """Status e cabeçalhos, lidos do arquivo que o wrapper guarda (o texto sem ANSI), não do print."""

    def ler(self, texto):
        return self.js("console.log(JSON.stringify(m.lerResposta(%s)))" % json.dumps(texto))

    def test_status_e_cabecalhos_em_minusculas(self):
        r = self.ler("HTTP/1.1 401 Unauthorized\nDate: Sat, 12 Dec 2026 14:43:18 GMT\nX-Correlation-Id: abc-123\n\n{\"x\": 1}\n")
        self.assertEqual(r["status"], 401)
        self.assertEqual(r["cabecalhos"], {"date": "Sat, 12 Dec 2026 14:43:18 GMT", "x-correlation-id": "abc-123"})

    def test_corpo_nao_vira_cabecalho(self):
        r = self.ler("HTTP/2.0 200 OK\nA: 1\n\nB: 2\n")
        self.assertEqual(r["cabecalhos"], {"a": "1"})

    def test_corpo_do_request_antes_da_resposta(self):
        r = self.ler('{"a": 1}\n\nHTTP/1.1 201 Created\nLocation: /x\n\n')
        self.assertEqual((r["status"], r["cabecalhos"]), (201, {"location": "/x"}))

    def test_cabecalho_repetido_junta_os_valores(self):
        r = self.ler("HTTP/1.1 200 OK\nSet-Cookie: a=1\nSet-Cookie: b=2\n\n")
        self.assertEqual(r["cabecalhos"]["set-cookie"], "a=1, b=2")

    def test_sem_resposta(self):
        for texto in ("", "xh: error: Connection refused\n"):
            self.assertEqual(self.ler(texto), {"status": None, "cabecalhos": {}})


class UsoDaAmarraPorCorrelacao(UsoBase):
    """`{correlation_id}` na query do Loki: o que o alvo e o roteiro precisam dizer."""

    QUERY = '{app="x"} |= "{correlation_id}"'

    def setUp(self):
        super().setUp()
        grafana = ALVO_COMPLETO["grafana"]
        self.alvo("com-correlacao", {**ALVO_COMPLETO, "api": {**ALVO_COMPLETO["api"], "correlacao": "x-correlation-id"}, "grafana": grafana})

    def test_alvo_sem_cabecalho_de_correlacao(self):
        self.uso({"chamadas": [{"caminho": "/api/health"}], "loki": [{"query": self.QUERY}]}, "{correlation_id}", "api.correlacao")

    def test_sem_chamada(self):
        self.uso({"loki": [{"query": self.QUERY}]}, "{correlation_id}", "nenhuma chamada", alvo="com-correlacao")

    def test_varias_chamadas_pedem_a_que_amarra(self):
        chamadas = [{"caminho": "/api/health"}, {"caminho": "/api/lista"}]
        self.uso({"chamadas": chamadas, "loki": [{"query": self.QUERY}]}, "2 chamadas", '"chamada"', alvo="com-correlacao")

    def test_chamada_fora_do_intervalo_ou_que_nao_e_inteiro(self):
        chamadas = [{"caminho": "/api/health"}]
        self.uso({"chamadas": chamadas, "loki": [{"query": self.QUERY, "chamada": 2}]}, '"chamada" 2, mas o roteiro tem 1', alvo="com-correlacao")
        for valor in (0, -1, 1.5, "1", True):
            self.uso({"chamadas": chamadas, "loki": [{"query": self.QUERY, "chamada": valor}]}, '"chamada" deve ser inteiro a partir de 1', alvo="com-correlacao")

    def test_nome_do_cabecalho_invalido(self):
        for valor in ("x correlation", "", 3, "x:y"):
            self.alvo("ruim", {"api": {"base": "http://localhost:1", "correlacao": valor}})
            self.uso({"chamadas": [{"caminho": "/x"}]}, "api.correlacao deve ser o nome do cabeçalho", alvo="ruim")

    def test_uma_chamada_basta_sem_dizer_qual(self):
        """Sem erro de uso: o que sobra é só a falta do playwright."""
        done = self.rodar("capturar", "--alvo", "com-correlacao", "--out", str(self.out),
                          "--roteiro", self.roteiro({"chamadas": [{"caminho": "/api/health"}], "legendaChamadas": "A API responde", "ondeChamadas": ONDE,
                                        "loki": [{"query": self.QUERY, "legenda": "O log traz o id", "onde": ONDE}]}))
        self.assertNotIn("erro de uso", done.stderr)
        self.assertIn("playwright não encontrado", done.stderr)


class AmarraPorCorrelacao(Base):
    """A query do Loki montada depois da resposta, e a janela ancorada no `date` da chamada."""

    def montar(self, consulta, chamadas, trace="t" * 32):
        return self.js("console.log(JSON.stringify(m.montarConsultaLoki(%s, %s)))" % (json.dumps(consulta), json.dumps({"traceId": trace, "chamadas": chamadas})))

    def chamada(self, **kw):
        return {"chamada": "GET /x", "status": 200, "cabecalho": "x-correlation-id", "correlacao": "cid-9", "date": 1_000_000, **kw}

    def test_troca_os_dois_marcadores(self):
        r = self.montar({"query": '{a="b"} |= "{trace_id}" |= "{correlation_id}"'}, [self.chamada()], trace="aa")
        self.assertEqual(r, {"expr": '{a="b"} |= "aa" |= "cid-9"', "correlationId": "cid-9", "motivo": None})

    def test_sem_correlation_id_na_query_so_troca_o_trace_id(self):
        r = self.montar({"query": '{a="b"} |= "{trace_id}"'}, [self.chamada(correlacao=None)], trace="aa")
        self.assertEqual((r["expr"], r["motivo"]), ('{a="b"} |= "aa"', None))

    def test_resposta_sem_o_cabecalho_reprova_com_motivo_claro(self):
        r = self.montar({"query": 'x |= "{correlation_id}"'}, [self.chamada(correlacao=None)])
        self.assertIsNone(r["expr"])
        self.assertEqual(r["motivo"], "a resposta de GET /x não trouxe o cabeçalho x-correlation-id: a query usa {correlation_id}")

    def test_chamada_sem_resposta(self):
        r = self.montar({"query": "x |= {correlation_id}"}, [self.chamada(status=None, correlacao=None)])
        self.assertIn("a chamada GET /x não respondeu", r["motivo"])

    def test_escolhe_a_chamada_pelo_numero(self):
        chamadas = [self.chamada(chamada="GET /a", correlacao="um"), self.chamada(chamada="GET /b", correlacao="dois")]
        self.assertEqual(self.montar({"query": "{correlation_id}", "chamada": 2}, chamadas)["expr"], "dois")
        self.assertEqual(self.montar({"query": "{correlation_id}", "chamada": 1}, chamadas)["expr"], "um")
        self.assertIn("não há a chamada 3", self.montar({"query": "{correlation_id}", "chamada": 3}, chamadas)["motivo"])

    def test_janela_ancora_no_date_da_chamada(self):
        ctx = {"janelaLoki": {"de": 1, "ate": 2}, "chamadas": [self.chamada(date=1_000_000), self.chamada(date=2_000_000)]}
        f = lambda consulta: self.js("console.log(JSON.stringify(m.janelaDoLoki(%s, %s)))" % (json.dumps(consulta), json.dumps(ctx)))
        self.assertEqual(f({"query": "x", "chamada": 2}), {"de": 2_000_000 - 120_000, "ate": 2_000_000 + 60_000})
        self.assertEqual(f({"query": "x"}), {"de": 1, "ate": 2}, "sem chamada nomeada, vale a janela da captura")


class UsoDaAusenciaNoLoki(UsoBase):
    """`ausencia: true` pede a query de volume do serviço na mesma janela."""

    VOLUME = "sum(count_over_time({app=\"x\"}[1m]))"

    def loki(self, **item):
        return {"loki": [{"query": '{app="x"} |= "erro"', "legenda": "O log não tem erro", "onde": ONDE, **item}]}

    def test_ausencia_sem_volume(self):
        self.uso(self.loki(ausencia=True), '"ausencia" pede "volume"')
        self.uso(self.loki(ausencia=True, volume=""), '"ausencia" pede "volume"')
        self.uso(self.loki(ausencia=True, volume="a\nb"), '"ausencia" pede "volume"')

    def test_volume_sem_ausencia(self):
        self.uso(self.loki(volume=self.VOLUME), '"volume" só vale com "ausencia": true')
        self.uso(self.loki(ausencia=False, volume=self.VOLUME), '"volume" só vale com "ausencia": true')

    def test_ausencia_que_nao_e_booleano(self):
        for valor in ("sim", 1, None):
            self.uso(self.loki(ausencia=valor, volume=self.VOLUME), '"ausencia" deve ser true ou false')

    def test_volume_e_do_servico_inteiro(self):
        self.uso(self.loki(ausencia=True, volume='sum(count_over_time({app="x"} |= "{trace_id}" [1m]))'), '"volume" é do serviço inteiro')

    def test_item_valido_passa_da_validacao(self):
        done = self.rodar("capturar", "--alvo", "completo", "--out", str(self.out), "--roteiro", self.roteiro(self.loki(ausencia=True, volume=self.VOLUME)))
        self.assertNotIn("erro de uso", done.stderr)
        self.assertIn("playwright não encontrado", done.stderr)


class VolumeDoServico(Base):
    """Há ponto não zero na resposta da query de volume? (a série vazia sozinha não prova serviço ativo)"""

    def pontos(self, respostas):
        return self.js("console.log(JSON.stringify(m.pontosDeVolume(%s)))" % json.dumps(respostas))

    def frame(self, valores, tipo="number"):
        return {"schema": {"fields": [{"name": "Time", "type": "time"}, {"name": "Value", "type": tipo}]}, "data": {"values": [list(range(len(valores))), valores]}}

    def resp(self, *frames):
        return {"j": {"results": {"A": {"frames": list(frames)}}}}

    def test_conta_pontos_e_nao_zeros(self):
        self.assertEqual(self.pontos([self.resp(self.frame([0, 0, 3, 5]))]), {"total": 4, "naoZero": 2})

    def test_tudo_zero_nao_prova_nada(self):
        self.assertEqual(self.pontos([self.resp(self.frame([0, 0, 0]))]), {"total": 3, "naoZero": 0})

    def test_sem_frames_ou_sem_resposta(self):
        self.assertEqual(self.pontos([]), {"total": 0, "naoZero": 0})
        self.assertEqual(self.pontos([{"j": None}, {"j": {"results": {}}}]), {"total": 0, "naoZero": 0})

    def test_ignora_o_que_nao_e_numero(self):
        self.assertEqual(self.pontos([self.resp(self.frame(["a", "b"], tipo="string"))]), {"total": 0, "naoZero": 0})
        self.assertEqual(self.pontos([self.resp(self.frame([None, 7]))]), {"total": 1, "naoZero": 1})

    def test_soma_varias_respostas_e_series(self):
        r = self.pontos([self.resp(self.frame([0]), self.frame([2, 0])), self.resp(self.frame([1]))])
        self.assertEqual(r, {"total": 4, "naoZero": 2})


class UsoDoGraficoPeloExplore(UsoBase):
    """`paineis`: ou `promql` direto, ou `id` de um painel de dashboard; o Explore recebe a query."""

    def paineis(self, **item):
        return {"paineis": [item]}

    def paineis_legendados(self, **item):
        return self.paineis(legenda="A taxa não caiu", onde=ONDE, **item)

    def test_promql_e_id_nao_se_misturam(self):
        self.uso(self.paineis(promql="up", id=1), '"promql" e "id" não se misturam')

    def test_falta_promql_ou_id(self):
        self.uso(self.paineis(legenda="x"), 'falta "promql" (a query) ou "id"')

    def test_promql_de_uma_linha(self):
        self.uso(self.paineis(promql="up\n+1"), '"promql" deve ser texto de uma linha')
        self.uso(self.paineis(promql=""), '"promql" deve ser texto de uma linha')

    def test_campos_que_so_valem_para_uma_das_formas(self):
        self.uso(self.paineis(promql="up", dashboardUid="abc"), '"dashboardUid" só vale com "id"')
        self.uso(self.paineis(id=1, legendFormat="x"), '"legendFormat" só vale com "promql"')

    def test_promql_precisa_do_uid_do_datasource(self):
        alvo = {"grafana": {"url": "http://127.0.0.1:1", "prometheus": {"dashboardUid": "abc"}}}
        self.alvo("sem-ds", alvo)
        self.uso(self.paineis(promql="up"), "precisa do uid do datasource", alvo="sem-ds")
        alvo["grafana"]["prometheus"]["datasourceUid"] = "prom"
        self.alvo("sem-ds", alvo)  # com o uid no alvo, valida
        done = self.rodar("capturar", "--alvo", "sem-ds", "--out", str(self.out), "--roteiro", self.roteiro(self.paineis_legendados(promql="up")))
        self.assertNotIn("erro de uso", done.stderr)

    def test_editpanel_saiu_do_codigo(self):
        self.assertNotIn("editPanel", SCRIPT.read_text(encoding="utf-8"))

    def test_formas_validas_passam_da_validacao(self):
        for item in ({"promql": "up", "legendFormat": "{{job}}", "legenda": "x", "onde": ONDE}, {"id": 3, "dashboardUid": "d", "legenda": "x", "onde": ONDE, "titulo": "T"}):
            done = self.rodar("capturar", "--alvo", "completo", "--out", str(self.out), "--roteiro", self.roteiro(self.paineis(**item)))
            self.assertNotIn("erro de uso", done.stderr)
            self.assertIn("playwright não encontrado", done.stderr)


class ConsultaDoExplore(Base):
    """A query que o Explore recebe, tirada do roteiro ou do JSON do painel."""

    PR = {"datasourceUid": "prom-alvo"}

    def consulta(self, item, info=None, pr=PR):
        return self.js("console.log(JSON.stringify(m.consultasDoExplore(%s, %s, %s)))" % (json.dumps(item), json.dumps(info), json.dumps(pr)))

    def painel(self, **alvo):
        t = {"refId": "A", "expr": "up", "legendFormat": "{{job}}", "datasource": {"type": "prometheus", "uid": "prom-painel"}, **alvo}
        return self.js("console.log(JSON.stringify(m.consultasDoPainel(%s)))" % json.dumps({"targets": [t], "datasource": {"uid": "prom-do-painel"}}))

    def test_promql_direto_usa_o_datasource_do_alvo(self):
        r = self.consulta({"promql": "up", "legendFormat": "x"})
        self.assertEqual(r["datasourceUid"], "prom-alvo")
        self.assertEqual(r["consultas"], [{"refId": "A", "expr": "up", "legendFormat": "x"}])
        self.assertEqual(self.consulta({"promql": "up", "datasourceUid": "outro"})["datasourceUid"], "outro")

    def test_do_painel_leva_expr_e_legend_format_do_json(self):
        info = self.painel()
        r = self.consulta({"id": 1, "dashboardUid": "d"}, info)
        self.assertEqual(r["datasourceUid"], "prom-painel")
        self.assertEqual(r["consultas"], [{"refId": "A", "expr": "up", "legendFormat": "{{job}}", "datasourceUid": "prom-painel"}])

    def test_datasource_por_variavel_cai_no_do_alvo(self):
        info = self.painel(datasource={"uid": "${DS_PROM}"})
        self.assertEqual(self.consulta({"id": 1}, info)["datasourceUid"], "prom-alvo")

    def test_painel_sem_query_ou_dashboard_que_nao_responde(self):
        self.assertIn("não tem query", self.consulta({"id": 9, "dashboardUid": "d"}, {"consultas": []})["motivo"])
        self.assertEqual(self.consulta({"id": 1}, {"erro": "não achei o painel 1 no dashboard d"})["motivo"], "não achei o painel 1 no dashboard d")

    def test_variavel_do_dashboard_reprova_com_motivo(self):
        for expr in ('up{instance="$instance"}', "rate(x[${intervalo}])", "up{a=~$env}"):
            r = self.consulta({"promql": expr})
            self.assertIn("variável do dashboard", r["motivo"], expr)
            self.assertIn('use "promql"', r["motivo"])

    def test_variaveis_embutidas_do_grafana_passam(self):
        for expr in ("rate(x[$__rate_interval])", "rate(x[$__interval])", "x[${__range}]", "sum(x) / $__range_s"):
            self.assertIsNone(self.consulta({"promql": expr})["motivo"], expr)

    def test_sem_uid_de_datasource(self):
        self.assertIn("grafana.prometheus.datasourceUid", self.consulta({"promql": "up"}, None, {})["motivo"])

    def test_link_do_explore_com_periodo_absoluto(self):
        link = self.js("console.log(JSON.stringify(m.linkExplorePrometheus({ url: 'http://g', orgId: 2 }, 'prom', [{ refId: 'A', expr: 'up', legendFormat: 'x' }, { refId: 'B', expr: 'down' }], 1000, 2000)))")
        q = urlparse(link)
        self.assertEqual(q.path, "/explore")
        parametros = parse_qs(q.query)
        self.assertEqual((parametros["orgId"], parametros["schemaVersion"]), (["2"], ["1"]))
        pane = json.loads(parametros["panes"][0])["a"]
        self.assertEqual(pane["range"], {"from": "1000", "to": "2000"})
        a, b = pane["queries"]
        self.assertEqual((a["expr"], a["legendFormat"], a["range"], a["instant"]), ("up", "x", True, False))
        self.assertNotIn("legendFormat", b)
        self.assertEqual(a["datasource"], {"type": "prometheus", "uid": "prom"})


class UsoDoFormatoDaSecao(UsoBase):
    """`mostra` e `mostraChamadas` (que saíram), `--commit` e `--referencia`: texto de uma linha."""

    def test_mostra_saiu_qualquer_que_seja_o_valor(self):
        """O texto do checkbox não é mais do roteiro nem do script: o erro aponta os campos novos, com quebra de linha ou sem."""
        for valor in ("a\nb", "", "O print mostra x"):
            self.uso({"rotas": [{"rota": "/", "legenda": "x", "onde": ONDE, "mostra": valor}]}, 'roteiro.rotas[0]: mostra saiu', '"onde"')
            self.uso({"loki": [{"query": "q", "legenda": "x", "onde": ONDE, "mostra": valor}]}, 'roteiro.loki[0]: mostra saiu', '"onde"')
            self.uso({"paineis": [{"promql": "up", "legenda": "x", "onde": ONDE, "mostra": valor}]}, 'roteiro.paineis[0]: mostra saiu', '"onde"')
            self.uso({"chamadas": [{"caminho": "/api/health"}], "legendaChamadas": "x", "ondeChamadas": ONDE, "mostraChamadas": valor}, "roteiro.mostraChamadas saiu", '"ondeChamadas"')

    def test_commit_e_referencia_de_uma_linha(self):
        self.uso({"rotas": ["/"]}, "--commit deve ser texto de uma linha", extra=["--commit", "a\nb"])
        self.uso({"rotas": ["/"]}, "--referencia deve ser texto de uma linha", extra=["--referencia", " "])

    def test_commit_e_referencia_valem_com_roteiro(self):
        done = self.rodar("capturar", "--alvo", "completo", "--out", str(self.out), "--roteiro", self.roteiro({"rotas": [{"rota": "/", "legenda": "A página abre", "onde": ONDE}]}), "--commit", "abc1234", "--referencia", "main")
        self.assertNotIn("erro de uso", done.stderr)
        self.assertIn("playwright não encontrado", done.stderr)


class SecaoDoCorpo(Base):
    """O `evidencias.md`: título, cabeçalho, `### N.`, checkbox, print visível e transcrição recolhida."""

    ALVO = {"nome": "uat", "descricao": "ambiente de UAT"}
    CAPTURADO = "2026-12-12T15:03:44.000Z"

    def manifest(self, evidencias, **campos):
        return {"capturado_em": self.CAPTURADO, "trace_id": None, "commit": None, "referencia": None, "rotulo": None, "evidence": evidencias, **campos}

    ONDE = "o status na linha HTTP: espero 401; 200 provaria o contrário"

    def terminal(self, **kw):
        return {"id": "terminal-1", "kind": "terminal", "ok": True, "legenda": "A API exige login", "onde": self.ONDE, "path": "/x/terminal-1.png", "texto": "$ xh GET /a\nHTTP/1.1 401\n",
                "chamadas": [{"chamada": "GET /api/session", "status": 401, "esperado": "401", "ok": True}], **kw}

    def md(self, manifest, alvo=ALVO):
        return self.js("console.log(JSON.stringify(m.gerarMd(%s, %s)))" % (json.dumps(manifest), json.dumps(alvo)))

    def test_titulo_e_cabecalho_com_todos_os_campos(self):
        md = self.md(self.manifest([], commit="abc1234", referencia="produção", trace_id="t" * 32))
        self.assertTrue(md.startswith("## Evidências\n\n"))
        self.assertNotIn("Evidências de testes", md)
        self.assertIn(f"Ambiente: ambiente de UAT · Data: 2026-12-12 15:03 UTC · Commit: abc1234 · Referência: produção · Trace id: {'t' * 32}\n", md)

    def test_cabecalho_omite_o_campo_que_falta(self):
        md = self.md(self.manifest([]))
        self.assertIn("Ambiente: ambiente de UAT · Data: 2026-12-12 15:03 UTC\n", md)
        for campo in ("Commit", "Referência", "Trace id"):
            self.assertNotIn(campo, md)
        md = self.md(self.manifest([], referencia="main"))
        self.assertIn("Data: 2026-12-12 15:03 UTC · Referência: main\n", md)
        self.assertNotIn("Commit", md)

    def test_sem_descricao_o_ambiente_e_o_nome_do_alvo(self):
        self.assertIn("Ambiente: uat ·", self.md(self.manifest([]), {"nome": "uat"}))

    def test_item_com_afirmacao_checkbox_print_e_transcricao_recolhida(self):
        md = self.md(self.manifest([self.terminal()], trace_id="t" * 32))
        self.assertIn(f"### 1. A API exige login\n\n- [ ] **Onde conferir:** {self.ONDE}\n\n", md)
        self.assertIn("\n\n![Terminal](./terminal-1.png)\n", md)
        self.assertIn("<details><summary>Transcrição: GET /api/session</summary>\n\n```\n$ xh GET /a\nHTTP/1.1 401\n\n```\n\n</details>", md)
        self.assertLess(md.index("![Terminal]"), md.index("<details>"), "o print vem antes da transcrição, e fora dela")

    def test_numera_so_as_que_entram_e_pula_as_reprovadas(self):
        evs = [self.terminal(), self.terminal(ok=False, legenda="Falhou"), self.terminal(legenda="Outra")]
        md = self.md(self.manifest(evs))
        self.assertIn("### 1. A API exige login", md)
        self.assertIn("### 2. Outra", md)
        self.assertNotIn("Falhou", md)
        self.assertNotIn("### 3.", md)

    def test_o_script_nao_escreve_texto_de_legenda(self):
        """O checkbox é o Onde conferir que a sessão escreveu; nada do que o script conferiu vira texto de legenda."""
        md = self.md(self.manifest([self.terminal()], trace_id="t" * 32))
        self.assertNotIn("O print mostra GET", md)
        self.assertEqual([l for l in md.splitlines() if l.startswith("- [")], [f"- [ ] **Onde conferir:** {self.ONDE}"])

    def test_nao_prova_so_aparece_quando_ha(self):
        md = self.md(self.manifest([self.terminal(naoProva="o 403 de quem tem outro perfil"), self.terminal(legenda="Outra")]))
        primeiro, segundo = md.split("### 2.")
        self.assertIn(f"- [ ] **Onde conferir:** {self.ONDE}\n\n**Não prova:** o 403 de quem tem outro perfil\n\n", primeiro)
        self.assertNotIn("Não prova", segundo)

    def test_captura_fora_do_roteiro_sai_sem_o_onde_conferir(self):
        md = self.md(self.manifest([self.terminal(legenda=None, onde=None)]))
        self.assertIn("### 1. Terminal: GET /api/session\n", md)
        self.assertNotIn("Onde conferir", md)
        self.assertNotIn("- [", md)

    def test_linha_de_contexto_com_ambiente_commit_hora_executor_e_hash(self):
        sha = "ab12cd34ef56" + "0" * 52
        manifest = self.manifest([self.terminal(sha256=sha, capturado_em="2026-12-12T15:04:05.678Z")], commit="0123456789abcdef0123456789abcdef01234567", executor="Fulana")
        md = self.md(manifest)
        self.assertIn("Ambiente: ambiente de UAT · Commit: 0123456 · Hora: 2026-12-12T15:04:05Z · Executor: Fulana · sha256: ab12cd34ef56\n", md)
        self.assertNotIn("ab12cd34ef560", md)

    def test_commit_que_e_imagem_vai_como_veio_e_o_que_falta_e_omitido(self):
        md = self.md(self.manifest([self.terminal()], commit="registry/app:1.2.3"))
        self.assertIn("Commit: registry/app:1.2.3 · Hora: 2026-12-12T15:03:44Z\n", md)
        for campo in ("Executor", "sha256"):
            self.assertNotIn(campo, md)

    def test_sem_afirmacao_o_titulo_e_o_contexto(self):
        md = self.md(self.manifest([self.terminal(legenda=None)]))
        self.assertIn("### 1. Terminal: GET /api/session\n", md)

    def test_print_cortado_diz_quantas_linhas(self):
        md = self.md(self.manifest([self.terminal(linhas={"total": 340, "mostradas": 100})]))
        self.assertIn("_O print mostra 100 de 340 linhas; a transcrição inteira está abaixo._", md)
        self.assertNotIn("mostra 100 de", self.md(self.manifest([self.terminal(linhas={"total": 30, "mostradas": 30})])))

    def test_item_do_grafana_leva_link_periodo_e_query(self):
        loki = {"id": "loki-1", "kind": "loki", "ok": True, "legenda": "O log traz o id", "onde": "a linha de log: espero o trace id", "url": "http://g/explore?x=1", "query": '{a="b"} |= "id"',
                "periodo": {"de": "2026-12-12T15:01:00Z", "ate": "2026-12-12T15:04:00Z"}, "linhas_achadas": 1, "usa_trace_id": True,
                "path": "/x/loki-1-logs.png", "partes": [{"tipo": "query", "path": "/x/loki-1-query.png", "texto": '{a="b"} |= "id"'}, {"tipo": "logs", "path": "/x/loki-1-logs.png", "texto": "linha"}]}
        md = self.md(self.manifest([loki], trace_id="t" * 32))
        self.assertIn("![Query](./loki-1-query.png)", md)
        self.assertIn("![Logs](./loki-1-logs.png)", md)
        self.assertEqual(md.count("<details>"), 2)
        self.assertIn("[abrir no Explore](http://g/explore?x=1) · Período: 2026-12-12T15:01:00Z a 2026-12-12T15:04:00Z (UTC)\n\nQuery: `{a=\"b\"} |= \"id\"`", md)
        self.assertIn("- [ ] **Onde conferir:** a linha de log: espero o trace id\n", md)
        self.assertNotIn("A query devolveu", md)

    def test_grafico_leva_o_link_do_painel(self):
        prom = {"id": "prometheus-15", "kind": "prometheus", "ok": True, "legenda": "Taxa estável", "onde": "a série req/s: espero acima de zero", "url": "http://g/explore", "url_painel": "http://g/d/x/_?viewPanel=15",
                "query": "up", "series": 2, "path": "/x/p.png", "partes": [{"tipo": "grafico", "path": "/x/p.png", "texto": "t"}]}
        md = self.md(self.manifest([prom]))
        self.assertIn("[abrir no Explore](http://g/explore) · [abrir o painel](http://g/d/x/_?viewPanel=15)", md)
        self.assertIn("- [ ] **Onde conferir:** a série req/s: espero acima de zero\n", md)
        self.assertNotIn("O gráfico mostra", md)

    def test_query_de_varias_linhas_vai_em_cerca(self):
        prom = {"id": "p", "kind": "prometheus", "ok": True, "legenda": "x", "url": "u", "query": "a\nb", "path": "/x/p.png", "partes": []}
        self.assertIn("Query:\n\n```\na\nb\n```\n", self.md(self.manifest([prom])))

    def test_ausencia_conta_os_pontos_do_volume(self):
        loki = {"id": "loki-1", "kind": "loki", "ok": True, "ausencia": True, "legenda": "Nada de erro", "onde": "o painel Logs: espero No logs found", "url": "u", "url_volume": "uv", "query": "q", "volume_pontos": {"total": 9, "naoZero": 7},
                "path": "/x/l.png", "partes": [{"tipo": "volume", "path": "/x/v.png", "texto": "v"}]}
        md = self.md(self.manifest([loki]))
        self.assertIn("- [ ] **Onde conferir:** o painel Logs: espero No logs found\n", md)
        self.assertNotIn("A query não devolveu", md)
        self.assertIn("[abrir o volume no Explore](uv)", md)

    def test_tela_leva_os_passos_e_o_link_na_transcricao(self):
        tela = {"id": "frontend-1", "kind": "frontend", "ok": True, "legenda": "Abre em 24h", "onde": "o campo Início: espero 20:00", "rota": "/tela", "path": "/x/frontend-1.png", "url": "http://h/tela", "url_final": "http://h/tela",
                "hora_utc": "2026-12-12 15:00:00 UTC", "passos": [{"clicar": "Novo"}, {"esperar": "Início"}]}
        md = self.md(self.manifest([tela]))
        self.assertIn("- [ ] **Onde conferir:** o campo Início: espero 20:00\n", md)
        self.assertNotIn("O print mostra /tela", md)
        self.assertIn("<details><summary>Transcrição: tela e passos</summary>\n\n```\n1. clicar \"Novo\"\n2. esperar \"Início\"\nlink: http://h/tela\nhora: 2026-12-12 15:00:00 UTC\n```", md)

    def test_resumo_do_details_escapa_html(self):
        md = self.md(self.manifest([self.terminal(chamadas=[{"chamada": "GET /a<b>&c", "status": 200, "esperado": "2xx", "ok": True}])]))
        self.assertIn("<summary>Transcrição: GET /a&lt;b>&amp;c</summary>", md)

    def test_cerca_maior_quando_o_texto_tem_cerca(self):
        md = self.md(self.manifest([self.terminal(texto="a\n```\nb")]))
        self.assertIn("````\na\n```\nb\n````", md)

    def test_codigo_em_linha_com_crase(self):
        f = lambda t: self.js("console.log(JSON.stringify(m.blocoMd(%s, %s, 1)))" % (json.dumps({"id": "l", "kind": "loki", "ok": True, "legenda": "x", "url": "u", "query": t, "path": "/x/l.png", "partes": []}), json.dumps(self.manifest([]))))
        self.assertIn("Query: `` a`b ``", f("a`b"))
        self.assertIn("Query: `a b`", f("a b"))

    def test_proximo_numero_para_o_fotografar_acrescentar(self):
        n = lambda md: self.js("console.log(JSON.stringify(m.proximoNumero(%s)))" % json.dumps(md))
        self.assertEqual(n("## Evidências\n\n### 1. a\n\n### 2. b\n\ntexto ### 9. nao\n"), 3)
        self.assertEqual(n("## Evidências\n"), 1)

    def test_linhas_de_log_contam_as_que_o_teto_deixou_de_fora(self):
        c = lambda t: self.js("console.log(JSON.stringify(m.contarLinhasDeLog(%s)))" % json.dumps(t))
        self.assertEqual(c("a\nb\n"), 2)
        self.assertEqual(c("a\nb\n(mais 30 linhas não mostradas)"), 32)


class UsoDaTelaPorComando(UsoBase):
    """`frontend.comando` no alvo, e `seletor`/`args` no item de `rotas`: só valem juntos."""

    COMANDO = ["print-tela", "--url", "{url}", "--seletor", "{seletor}", "--saida", "{saida}"]

    def setUp(self):
        super().setUp()
        self.alvo("delegado", {"nome": "delegado", "frontend": {"url": "http://localhost:5173", "rotasPermitidas": ["/", "/tela"], "comando": self.COMANDO}})

    def test_comando_deve_ser_lista_de_strings_nao_vazia(self):
        for valor in ("print-tela", [], [""], [1], None):
            self.alvo("ruim", {"frontend": {"url": "http://localhost:5173", "comando": valor}})
            self.uso({"rotas": ["/"]}, "frontend.comando deve ser uma lista não vazia de strings", alvo="ruim")

    def test_comando_precisa_de_saida_e_so_conhece_os_marcadores_da_lista(self):
        self.alvo("sem-saida", {"frontend": {"url": "http://localhost:5173", "comando": ["x", "{url}"]}})
        self.uso({"rotas": ["/"]}, "frontend.comando precisa de {saida}", alvo="sem-saida")
        self.alvo("marcador", {"frontend": {"url": "http://localhost:5173", "comando": ["x", "{saida}", "{pagina}"]}})
        self.uso({"rotas": ["/"]}, "marcador {pagina}, que não existe", "{url}, {rota}, {seletor}, {saida}", alvo="marcador")

    def test_seletor_e_args_sem_comando_no_alvo(self):
        self.uso({"rotas": [{"rota": "/", "seletor": "#a"}]}, '"seletor" só vale quando o alvo delega a tela a um comando')
        self.uso({"rotas": [{"rota": "/", "args": ["-p", "x.js"]}]}, '"args" só vale quando o alvo delega a tela a um comando')

    def test_passos_e_bloquear_so_no_caminho_nativo(self):
        for campo in ({"passos": [{"esperar": "x"}]}, {"bloquear": ["/api/x"]}):
            chave = next(iter(campo))
            self.uso({"rotas": [{"rota": "/", **campo}]}, f'"{chave}" só vale no caminho nativo', "frontend.comando", alvo="delegado")

    def test_mistura_lista_tudo_de_uma_vez(self):
        err = self.uso({"rotas": [{"rota": "/", "passos": [{"esperar": "x"}], "bloquear": ["/api/x"]}]}, alvo="delegado")
        self.assertIn('"passos" só vale no caminho nativo', err)
        self.assertIn('"bloquear" só vale no caminho nativo', err)

    def test_args_e_seletor_invalidos(self):
        for valor in ("-p x", [1], ["a\nb"], {"a": 1}):
            self.uso({"rotas": [{"rota": "/", "args": valor}]}, '"args" deve ser lista de strings de uma linha', alvo="delegado")
        self.uso({"rotas": [{"rota": "/", "seletor": "a\nb"}]}, '"seletor" deve ser texto de uma linha', alvo="delegado")

    def test_item_valido_passa_da_validacao(self):
        done = self.rodar("capturar", "--alvo", "delegado", "--out", str(self.out),
                          "--roteiro", self.roteiro({"rotas": [{"rota": "/tela", "legenda": "x", "onde": ONDE, "seletor": "#a", "args": ["-p", "passos.js"], "urlEsperada": "/tela"}, {"rota": "/", "legenda": "y", "onde": ONDE}]}))
        self.assertNotIn("erro de uso", done.stderr)
        self.assertIn("playwright não encontrado", done.stderr)

    def test_rota_fora_de_rotas_permitidas_vale_tambem_para_o_comando(self):
        self.uso({"rotas": [{"rota": "/perfil", "seletor": "#a"}]}, "rota /perfil recusada", alvo="delegado")


class ContratoDoComando(Base):
    """Os marcadores e a última linha do stdout, sem rodar comando nenhum."""

    def montar(self, comando, ctx, args=None):
        return self.js("console.log(JSON.stringify(m.montarComando(%s, %s, %s)))" % (json.dumps(comando), json.dumps(ctx), json.dumps(args or [])))

    def ler(self, stdout):
        return self.js("console.log(JSON.stringify(m.lerSaidaDoComando(%s)))" % json.dumps(stdout))

    def test_marcadores_e_args_extras(self):
        ctx = {"url": "http://h/tela", "rota": "/tela", "seletor": "#card", "saida": "/out/frontend-1.png"}
        r = self.montar(["node", "x.mjs", "--url={url}", "{rota}", "-s", "{seletor}", "{saida}"], ctx, ["-p", "passos.js"])
        self.assertEqual(r, ["node", "x.mjs", "--url=http://h/tela", "/tela", "-s", "#card", "/out/frontend-1.png", "-p", "passos.js"])

    def test_seletor_ausente_vira_texto_vazio(self):
        r = self.montar(["x", "--seletor", "{seletor}"], {"url": "u", "rota": "/", "seletor": None, "saida": "s"})
        self.assertEqual(r, ["x", "--seletor", ""])

    def test_valor_com_espaco_e_aspas_continua_um_argumento(self):
        r = self.montar(["x", "{seletor}"], {"url": "u", "rota": "/", "seletor": "div > p[title=\"a b\"]", "saida": "s"})
        self.assertEqual(r, ["x", "div > p[title=\"a b\"]"])

    def test_le_a_ultima_linha_do_stdout(self):
        saida = 'carregando...\n{"nao": "esta"}\n{"png": "/o/a.png", "largura": 390, "altura": 120.5, "url": "http://h/tela"}\n\n'
        self.assertEqual(self.ler(saida), {"json": {"png": "/o/a.png", "largura": 390, "altura": 120.5, "url": "http://h/tela"}})

    def test_erros_do_contrato(self):
        casos = {
            "": "não escreveu nada no stdout",
            "so texto\n": "não é JSON",
            "[1]\n": "deve ser um objeto JSON",
            '{"png": "a.png"}\n': "não traz: url (texto), largura (número positivo), altura (número positivo)",
            '{"png": "", "url": "u", "largura": 0, "altura": 1}\n': "não traz: png (texto), largura (número positivo)",
            '{"png": "a", "url": "u", "largura": "1", "altura": 1}\n': "não traz: largura (número positivo)",
        }
        for stdout, trecho in casos.items():
            self.assertIn(trecho, self.ler(stdout)["erro"], stdout)


class TelaPorComandoSemNavegador(Base):
    """`frontendPorComando` com comandos falsos em Python: o que o script confere do que o comando devolve."""

    def setUp(self):
        super().setUp()
        self.out = self.tmp / "saida"
        self.out.mkdir()
        self.log = self.tmp / "chamadas.json"

    def comando(self, corpo):
        """Programa Python que roda `corpo` com `a` = argv; devolve o `comando` do alvo (usa {saida} como último argumento)."""
        prog = self.tmp / "falso.py"
        prog.write_text("import json, sys\na = sys.argv[1:]\n" + corpo, encoding="utf-8")
        return [sys.executable, "-I", str(prog), "{url}", "{rota}", "{seletor}", "{saida}"]

    def rodar_item(self, comando, item=None, frontend=None):
        alvo = {"nome": "t", "frontend": {"url": "http://localhost:5173", "rotasPermitidas": ["/", "/tela"], "comando": comando, **(frontend or {})}}
        item = {"rota": "/tela", "legenda": "Abre", **(item or {})}
        corpo = "const r = await m.frontendPorComando(%s, %s, null, %s, 1); console.log(JSON.stringify(r));" % (json.dumps(alvo), json.dumps(str(self.out)), json.dumps(item))
        return self.js(corpo)

    OK = ('open(a[3], "wb").write(b"x" * 6000)\n'
          'print("progresso")\n'
          'print(json.dumps({"png": a[3], "largura": 390, "altura": 120, "url": a[0]}))\n')

    def test_comando_que_cumpre_o_contrato(self):
        ev = self.rodar_item(self.comando(self.OK), {"seletor": "#card", "args": ["x"]})
        self.assertTrue(ev["ok"], ev)
        self.assertEqual((ev["largura"], ev["altura"], ev["url_final"], ev["comando"], ev["seletor"]), (390, 120, "http://localhost:5173/tela", True, "#card"))
        self.assertEqual(ev["checks"], {"comando_ok": True, "url_ok": True, "rota_ok": True, "arquivo_ok": True})
        self.assertTrue((self.out / "frontend-1.png").exists())

    def test_os_marcadores_chegam_ao_comando(self):
        corpo = ('json.dump(a, open(%r, "w"))\n' % str(self.log)) + self.OK
        self.rodar_item(self.comando(corpo) + ["extra"], {"seletor": "#card"})
        self.assertEqual(json.loads(self.log.read_text()), ["http://localhost:5173/tela", "/tela", "#card", str(self.out / "frontend-1.png"), "extra"])

    def test_comando_que_sai_com_erro(self):
        ev = self.rodar_item(self.comando('sys.stderr.write("seletor #x não achado\\n"); sys.exit(3)\n'))
        self.assertFalse(ev["ok"])
        self.assertIn("o comando da tela falhou", ev["motivo"])
        self.assertIn("seletor #x não achado", ev["motivo"])

    def test_sem_json_na_ultima_linha(self):
        ev = self.rodar_item(self.comando('print("pronto")\n'))
        self.assertFalse(ev["ok"])
        self.assertIn("não é JSON", ev["motivo"])

    def test_png_que_nao_existe(self):
        ev = self.rodar_item(self.comando('print(json.dumps({"png": "/nao/existe.png", "largura": 1, "altura": 1, "url": a[0]}))\n'))
        self.assertFalse(ev["ok"])
        self.assertIn("mas o arquivo não existe", ev["motivo"])

    def test_png_gravado_em_outro_lugar_e_copiado_para_a_pasta(self):
        fora = self.tmp / "fora.png"
        ev = self.rodar_item(self.comando('open(%r, "wb").write(b"x" * 6000)\nprint(json.dumps({"png": %r, "largura": 1, "altura": 1, "url": a[0]}))\n' % (str(fora), str(fora))))
        self.assertTrue(ev["ok"], ev)
        self.assertEqual((self.out / "frontend-1.png").stat().st_size, 6000)

    def test_url_fora_das_rotas_permitidas_reprova_sem_imagem(self):
        corpo = 'open(a[3], "wb").write(b"x" * 6000)\nprint(json.dumps({"png": a[3], "largura": 1, "altura": 1, "url": "http://localhost:5173/perfil"}))\n'
        ev = self.rodar_item(self.comando(corpo))
        self.assertFalse(ev["ok"])
        self.assertIn("caminho final /perfil fora das rotas permitidas", ev["motivo"])
        self.assertFalse(ev["checks"]["rota_ok"])
        self.assertFalse((self.out / "frontend-1.png").exists(), "a guarda reprovou: sem imagem")

    def test_url_de_outra_origem_reprova(self):
        corpo = 'open(a[3], "wb").write(b"x" * 6000)\nprint(json.dumps({"png": a[3], "largura": 1, "altura": 1, "url": "http://outro.host/tela"}))\n'
        ev = self.rodar_item(self.comando(corpo))
        self.assertFalse(ev["ok"])
        self.assertIn("sai da origem de frontend.url", ev["motivo"])

    def test_redirecionou_para_outra_rota_permitida_reprova_pelo_url_ok(self):
        corpo = 'open(a[3], "wb").write(b"x" * 6000)\nprint(json.dumps({"png": a[3], "largura": 1, "altura": 1, "url": "http://localhost:5173/"}))\n'
        ev = self.rodar_item(self.comando(corpo))
        self.assertFalse(ev["ok"])
        self.assertFalse(ev["checks"]["url_ok"])
        self.assertIn("caminho final /, esperado /tela", ev["motivo"])
        self.assertTrue((self.out / "frontend-1.png").exists(), "só a guarda de rota apaga a imagem")

    def test_url_esperada_aceita_a_rota_em_que_terminou(self):
        corpo = 'open(a[3], "wb").write(b"x" * 6000)\nprint(json.dumps({"png": a[3], "largura": 1, "altura": 1, "url": "http://localhost:5173/"}))\n'
        self.assertTrue(self.rodar_item(self.comando(corpo), {"urlEsperada": "/"})["ok"])

    def test_cair_na_tela_de_entrar_reprova(self):
        corpo = 'open(a[3], "wb").write(b"x" * 6000)\nprint(json.dumps({"png": a[3], "largura": 1, "altura": 1, "url": "http://localhost:5173/entrar"}))\n'
        ev = self.rodar_item(self.comando(corpo), frontend={"entrar": "/entrar"})
        self.assertFalse(ev["ok"])
        self.assertFalse(ev["checks"]["logado_ok"])

    def test_recorte_pequeno_vale_com_seletor_e_pagina_inteira_pequena_nao(self):
        corpo = 'open(a[3], "wb").write(b"x" * 1500)\nprint(json.dumps({"png": a[3], "largura": 1, "altura": 1, "url": a[0]}))\n'
        self.assertTrue(self.rodar_item(self.comando(corpo), {"seletor": "#a"})["ok"])
        self.assertFalse(self.rodar_item(self.comando(corpo))["ok"])


NAVEGADORES = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or Path.home() / ".cache" / "ms-playwright")
PLAYWRIGHT_REAL = (BIN_REAL.parent / "node_modules" / "playwright").is_dir() and any(NAVEGADORES.glob("chromium*"))
EXEMPLO = SCRIPT.parent / "print-tela.exemplo.mjs"


@unittest.skipUnless(PLAYWRIGHT_REAL and FERRAMENTAS, "playwright com Chromium, tmux, xh, fx e freeze não encontrados em ~/.local/share/evidencias")
class TelaPeloComandoDeExemplo(Base):
    """O comando de exemplo da skill, de ponta a ponta contra uma página local: recorta pelo seletor e entra na seção."""

    PAGINA = b"""<!doctype html><html><body style="font-family:sans-serif"><h1>Titulo</h1>
    <div id="card" style="width:300px;padding:20px;background:#eef">Cartao 24h</div>
    <button onclick="document.getElementById('card').textContent='Aberto'">Abrir</button></body></html>"""

    def test_recorte_por_seletor_passos_e_pagina_inteira(self):
        srv = ServidorDeTeste(tipo="text/html; charset=utf-8", paginas={"/tela.html": self.PAGINA})
        self.addCleanup(srv.parar)
        passos = self.tmp / "passos.mjs"
        passos.write_text('export default async (page) => { await page.getByRole("button", { name: "Abrir" }).click(); await page.getByText("Aberto").waitFor(); };', encoding="utf-8")
        self.alvo("delegado", {
            "nome": "delegado", "descricao": "página de teste", "perfil": str(self.tmp / "perfil"),
            "frontend": {"url": srv.base, "rotasPermitidas": ["/tela.html"],
                         "comando": [NODE, str(EXEMPLO), "--url", "{url}", "--seletor", "{seletor}", "--saida", "{saida}"]},
        })
        roteiro = {"rotas": [
            {"rota": "/tela.html", "legenda": "O cartão aparece", "onde": "o texto do cartão: espero Cartao 24h", "seletor": "#card"},
            {"rota": "/tela.html", "legenda": "O cartão abre depois do clique", "onde": "o texto do cartão: espero Aberto; Cartao 24h provaria o contrário", "seletor": "#card", "args": ["-p", str(passos)]},
            {"rota": "/tela.html", "legenda": "A página inteira", "onde": "o título da página: espero Titulo"},
        ]}
        out = self.tmp / "saida"
        real = str(BIN_REAL.parent.parent)
        done = self.rodar("capturar", "--alvo", "delegado", "--roteiro", self.roteiro(roteiro), "--out", str(out), XDG_DATA_HOME=real, PATH=PATH_COM_BIN, PLAYWRIGHT_BROWSERS_PATH=str(NAVEGADORES))
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        m = json.loads(done.stdout)
        self.assertTrue(m["checks"]["all_ok"], m["checks"])
        cartao, aberto, inteira = m["evidence"]
        self.assertEqual((cartao["largura"], cartao["altura"]), (340, 58))
        self.assertEqual((aberto["largura"], aberto["altura"]), (340, 58))
        self.assertGreater(inteira["altura"], 58, "sem seletor é a página inteira")
        self.assertNotEqual((out / "frontend-1.png").read_bytes(), (out / "frontend-2.png").read_bytes(), "o passo mudou o cartão")
        md = (out / "evidencias.md").read_text(encoding="utf-8")
        self.assertIn("### 2. O cartão abre depois do clique\n\n- [ ] **Onde conferir:** o texto do cartão: espero Aberto", md)
        self.assertIn("![Front /tela.html](./frontend-2.png)", md)
        self.assertIn("comando do alvo, seletor #card, args -p", md)


class SaidaLonga(Base):
    """O print do terminal: linha larga quebra em colunas, e o corte vem em linhas."""

    def js_json(self, expr):
        return self.js("console.log(JSON.stringify(%s))" % expr)

    def test_quebra_em_colunas(self):
        self.assertEqual(self.js_json('m.quebrarAnsi("abcdefghijklmnop", 10)'), ["abcdefghij", "klmnop"])
        self.assertEqual(self.js_json('m.quebrarAnsi("abcdefghij", 10)'), ["abcdefghij"], "exatamente na largura não quebra")
        self.assertEqual(self.js_json('m.quebrarAnsi("a\\n\\nb", 10)'), ["a", "", "b"])
        self.assertEqual(self.js_json('m.quebrarAnsi("", 10)'), [""])

    def test_sequencias_ansi_nao_contam_nem_se_partem(self):
        r = self.js_json(r'm.quebrarAnsi("\u001b[31mabcdefghij\u001b[0mklm", 10)')
        self.assertEqual(r, ["\x1b[31mabcdefghij\x1b[0m", "klm"])
        r = self.js_json(r'm.quebrarAnsi("\u001b[38;5;81mabcdef\u001b[0mghijkl", 10)')
        self.assertEqual(r, ["\x1b[38;5;81mabcdef\x1b[0mghij", "kl"])

    def test_recorte_para_o_print(self):
        texto = "\n".join(f"linha {i}" for i in range(250)) + "\n"
        r = self.js_json("m.recortarParaPrint(%s)" % json.dumps(texto))
        self.assertEqual((r["total"], r["mostradas"]), (250, 100))
        self.assertEqual(len(r["texto"].rstrip("\n").split("\n")), 100)
        self.assertTrue(r["texto"].startswith("linha 0\n"))
        curto = self.js_json("m.recortarParaPrint('a\\nb\\n')")
        self.assertEqual((curto["total"], curto["mostradas"]), (2, 2))

    def test_linha_larga_conta_como_varias_no_corte(self):
        texto = "x" * 250 + "\n"  # 120 + 120 + 10
        r = self.js_json("m.recortarParaPrint(%s)" % json.dumps(texto))
        self.assertEqual(r["total"], 3)
        self.assertEqual([len(l) for l in r["texto"].rstrip("\n").split("\n")], [120, 120, 10])

    def test_max_linhas_do_alvo_e_ignorado(self):
        """O campo antigo não invalida o alvo: só deixou de valer."""
        self.alvo("velho", {"api": {"base": "http://localhost:1", "maxLinhas": 5}})
        done = self.rodar("alvos")
        self.assertEqual([a["nome"] for a in json.loads(done.stdout)["alvos"]], ["velho"])


class ServidorDeTeste:
    """Servidor HTTP local (nada de rede externa): guarda o que recebeu e devolve cabeçalhos configurados."""

    def __init__(self, cabecalhos=None, corpo=b'{"ok": true}', status=200, tipo="application/json", paginas=None):
        self.recebido = []
        dono = self

        class H(http.server.BaseHTTPRequestHandler):
            def responder(self):
                dono.recebido.append((self.command, self.path, dict(self.headers)))
                self.send_response(status)
                self.send_header("Content-Type", tipo)
                for k, v in (cabecalhos or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write((paginas or {}).get(self.path.split("?")[0], corpo))

            do_GET = do_POST = do_HEAD = responder

            def log_message(self, *a):
                pass

        self.httpd = http.server.HTTPServer(("127.0.0.1", 0), H)
        self.porta = self.httpd.server_address[1]
        self.base = f"http://127.0.0.1:{self.porta}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def parar(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@unittest.skipUnless(FERRAMENTAS, "tmux, xh, fx e freeze não encontrados (PATH ou ~/.local/share/evidencias/bin)")
class TerminalComXh(Base):
    """A chamada do terminal de verdade (tmux privado, xh, fx), contra um servidor local. Sem navegador: o PNG fica de fora."""

    def setUp(self):
        super().setUp()
        self.out = self.tmp / "saida"
        self.out.mkdir()

    def servidor(self, **kw):
        s = ServidorDeTeste(**kw)
        self.addCleanup(s.parar)
        return s

    def chamar(self, alvo_api, chamadas):
        """Roda `terminal()` e devolve {ansi, statuses, cmds}; apaga a pasta temporária como o `capturar` faz."""
        corpo = """
        const alvo = { nome: "teste", api: %s };
        const plano = { chamadas: %s };
        const ctx = { out: %s, traceId: "ab".repeat(16) };
        try {
          const r = await m.terminal(alvo, plano, {}, ctx);
          const c = r.capturas[0];
          console.log(JSON.stringify({ ansi: c.ansi, statuses: r.statuses, cmds: c.cmds, linhas: c.linhas, capturas: r.capturas.length }));
        } finally { await m.encerrarTerminal(ctx); }
        """ % (json.dumps(alvo_api), json.dumps(chamadas), json.dumps(str(self.out)))
        return self.js(corpo, PATH=PATH_COM_BIN)

    def chamar_resumindo(self, alvo_api, chamadas):
        """Como o `capturar` segue depois do terminal: resume as chamadas e monta a query do Loki com o id da resposta."""
        corpo = """
        const alvo = { nome: "teste", api: %s };
        const plano = { chamadas: %s };
        const ctx = { out: %s, traceId: "ab".repeat(16) };
        try {
          const r = await m.terminal(alvo, plano, {}, ctx);
          ctx.chamadas = m.resumirChamadas(alvo, plano, r.statuses);
          console.log(JSON.stringify({ resumo: ctx.chamadas, consulta: m.montarConsultaLoki({ query: '{app="x"} |= "{correlation_id}"' }, ctx) }));
        } finally { await m.encerrarTerminal(ctx); }
        """ % (json.dumps(alvo_api), json.dumps(chamadas), json.dumps(str(self.out)))
        return self.js(corpo, PATH=PATH_COM_BIN)

    def test_status_cabecalhos_e_token_isolado(self):
        srv = self.servidor(cabecalhos={"X-Correlation-Id": "cid-123", "X-Interno": "nao-mostrar", "Date": "Sat, 12 Dec 2026 14:43:18 GMT"})
        token = "SEGREDO-DO-TESTE-9f3a"
        r = self.chamar(
            {
                "base": srv.base,
                "preparo": [f'xh --session "$EVID_SESSAO" --offline GET {srv.base}/ "Authorization:Bearer {token}" >/dev/null'],
                "tokenOrigem": "guardador de teste",
            },
            [{"metodo": "GET", "caminho": "/a"}, {"metodo": "GET", "caminho": "/b", "anonima": True}],
        )
        self.assertEqual([s["code"] for s in r["statuses"]], [200, 200])
        self.assertEqual(r["statuses"][0]["cabecalhos"]["x-correlation-id"], "cid-123")
        # o token foi para o servidor na chamada autenticada e só nela
        enviados = [h.get("Authorization") for _, _, h in srv.recebido]
        self.assertEqual(enviados, [f"Bearer {token}", None])
        # o print: sem o valor, com a linha de origem, só os cabeçalhos da resposta listados, sem os do request
        ansi = r["ansi"]
        self.assertNotIn(token, ansi)
        self.assertEqual(ansi.count("Authorization: <omitido> · token: guardador de teste"), 1)
        self.assertIn("X-Correlation-Id", ansi)
        self.assertIn("Date", ansi)
        self.assertNotIn("X-Interno", ansi)
        self.assertNotIn("User-Agent", ansi)
        self.assertNotIn("Accept-Encoding", ansi)
        self.assertNotIn(token, (self.out / "terminal-1.ans").read_text(encoding="utf-8"))

    def test_cabecalhos_do_alvo_e_filtro_sem_corpo_duplicado(self):
        srv = self.servidor(cabecalhos={"X-Correlation-Id": "cid-1", "X-Interno": "visivel-agora"}, corpo=b'{"itens": [{"nome": "primeiro"}]}')
        r = self.chamar(
            {"base": srv.base, "cabecalhosResposta": ["x-interno"]},
            [{"metodo": "GET", "caminho": "/a", "fx": ".itens[0].nome"}],
        )
        ansi = r["ansi"]
        self.assertIn("X-Interno", ansi)
        self.assertNotIn("X-Correlation-Id", ansi)
        self.assertNotIn("Authorization", ansi, "chamada sem token não ganha a linha de origem")
        self.assertEqual(ansi.count("primeiro"), 1, "o corpo aparece só pelo filtro")
        self.assertIn("fx b1.json", r["cmds"][1])

    def test_resposta_longa_o_print_corta_e_a_transcricao_fica_inteira(self):
        itens = [{"id": i, "texto": "palavra " * 30 if i % 5 == 0 else "curto"} for i in range(80)]
        srv = self.servidor(corpo=json.dumps({"itens": itens}).encode())
        r = self.chamar({"base": srv.base}, [{"metodo": "GET", "caminho": "/lista"}])
        impresso = (self.out / "terminal-1.ans").read_text(encoding="utf-8").rstrip("\n").split("\n")
        self.assertEqual(len(impresso), 100)
        self.assertEqual((r["linhas"]["mostradas"], r["linhas"]["total"] > 100), (100, True))
        transcricao = (self.out / "terminal-1.txt").read_text(encoding="utf-8")
        self.assertIn('"id": 79', transcricao, "o fim da resposta está na transcrição inteira")
        self.assertNotIn('"id": 79', "\n".join(impresso))
        larguras = [len(re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]", "", l)) for l in impresso]
        self.assertLessEqual(max(larguras), 120)

    def test_id_de_correlacao_lido_do_arquivo_da_resposta_e_nao_do_print(self):
        srv = self.servidor(cabecalhos={"X-Correlation-Id": "cid-777"})
        r = self.chamar_resumindo({"base": srv.base, "correlacao": "x-correlation-id", "cabecalhosResposta": ["date"]}, [{"metodo": "GET", "caminho": "/a"}])
        self.assertEqual(r["resumo"][0]["correlacao"], "cid-777")
        agora_ms = time.time() * 1000
        self.assertLess(abs(r["resumo"][0]["date"] - agora_ms), 60_000, "a hora vem do `date` da resposta")
        self.assertEqual(r["consulta"]["expr"], '{app="x"} |= "cid-777"')

    def test_resposta_sem_o_cabecalho_nao_monta_a_query(self):
        srv = self.servidor()
        r = self.chamar_resumindo({"base": srv.base, "correlacao": "x-correlation-id"}, [{"metodo": "GET", "caminho": "/a"}])
        self.assertIsNone(r["resumo"][0]["correlacao"])
        self.assertIsNone(r["consulta"]["expr"])
        self.assertIn("não trouxe o cabeçalho x-correlation-id", r["consulta"]["motivo"])

    def test_servidor_morto_nao_tem_status(self):
        srv = self.servidor()
        base = srv.base
        srv.parar()
        r = self.chamar({"base": base}, [{"metodo": "GET", "caminho": "/a"}])
        self.assertIsNone(r["statuses"][0]["code"])
        self.assertNotEqual(r["statuses"][0]["rc"], 0)

    def test_corpo_de_post_vai_como_json(self):
        srv = self.servidor(status=201)
        r = self.chamar({"base": srv.base}, [{"metodo": "POST", "caminho": "/novo", "corpo": {"a": 1}}])
        self.assertEqual(r["statuses"][0]["code"], 201)
        metodo, caminho, h = srv.recebido[0]
        self.assertEqual((metodo, caminho), ("POST", "/novo"))
        self.assertEqual(h["Content-Type"], "application/json")
        self.assertIn("traceparent", {k.lower() for k in h})

    def test_token_origem_sem_sessao_do_preparo_falha(self):
        srv = self.servidor()
        corpo = """
        const ctx = { out: %s, traceId: "ab".repeat(16) };
        try { await m.terminal({ nome: "t", api: %s }, { chamadas: [{ metodo: "GET", caminho: "/a" }] }, {}, ctx); console.log(JSON.stringify("passou")); }
        catch (e) { console.log(JSON.stringify(String(e.message))); }
        finally { await m.encerrarTerminal(ctx); }
        """ % (json.dumps(str(self.out)), json.dumps({"base": srv.base, "tokenOrigem": "x"}))
        self.assertIn("o preparo não gravou a sessão do xh", self.js(corpo, PATH=PATH_COM_BIN))


if __name__ == "__main__":
    unittest.main()
