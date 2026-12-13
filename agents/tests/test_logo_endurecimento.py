"""Aceite do endurecimento do comando `logo` e do selo no gerador (task `logos-nos-documentos`, seção
"Endurecimento (13/12, depois da auditoria de segurança)" da spec): a limpeza lê todo atributo como CSS, a lista
fechada dos `fe*`, o cache que só responde a quem pediu aquele site (no comando e no gerador), o prazo do download
inteiro, o favicon que não leva o comando para a rede interna, e o gerador que não cai nem confia no que não confere.

O comando roda como processo. Onde a spec diz que o teste troca um nome do módulo (`destino_interno`, `PRAZO_SITE`,
`PRAZO_FONTE`), ele roda por agents/tests/fixtures/logo/endurecimento/rodar_trocado.py, que carrega o comando
como módulo, troca o nome e roda o bloco principal dele. Para o destino interno, os dois nomes da própria máquina
fazem papéis diferentes: `127.0.0.1` passa por público e `localhost` por interno, e cada um aponta para um
servidor de teste em porta própria, que conta o que recebe. Nenhum teste vai à internet."""

import hashlib
import importlib.util
import io
import contextlib
import json
import math
import struct
import subprocess
import sys
import tempfile
import threading
import time
import http.server
import unittest
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import quoteattr

sys.dont_write_bytecode = True
AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI / "fixtures" / "logo"))
import apoio_logo as A  # noqa: E402

RODAR_TROCADO = AQUI / "fixtures" / "logo" / "endurecimento" / "rodar_trocado.py"

CABECA = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
BOM = '<circle id="bom" cx="16" cy="16" r="12" fill="#00aa00"/>'
SVG_BOM = (CABECA + BOM + "</svg>").encode()
VERDE = A.png(2, 2, (0, 255, 0, 255))
AZUL = A.png(2, 2, (0, 0, 255, 255))

PRAZO = 1.0          # o prazo encurtado nos testes do prazo total
FOLGA_PRAZO = 3.0    # "não segura o comando além de poucos segundos depois do prazo"
GOTEJO = 6.0         # quanto tempo o servidor lento segura a conexão (bem mais que o prazo)

PUBLICO, INTERNO = "127.0.0.1", "localhost"
TROCA_DESTINO = {"publicos": [PUBLICO], "internos": [INTERNO]}


def svg(corpo):
    return (CABECA + corpo + BOM + "</svg>").encode()


def cor_do_bom(dados):
    raiz = ET.fromstring(dados)
    bom = next((e for e in raiz.iter() if e.get("id") == "bom"), None)
    return None if bom is None else bom.get("fill")


# ---------------------------------------------------------------- apoio próprio

class Lento:
    """Servidor de teste que segura a conexão. `modos`: caminho -> "gotejar" (cabeçalhos na hora, com um
    Content-Length grande, e depois um byte a cada `intervalo`) ou "mudo" (não manda nada). Segura por até
    `duracao` segundos. Os outros caminhos vêm de `rotas`, como no servidor do apoio. `recebidas`: (método,
    caminho)."""

    def __init__(self, rotas=None, modos=None, duracao=GOTEJO, intervalo=0.25):
        self.rotas = dict(rotas or {})
        self.modos = dict(modos or {})
        self.duracao = duracao
        self.intervalo = intervalo
        self.recebidas = []
        self._fim = threading.Event()
        dono = self

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def do_GET(self):
                dono.recebidas.append(("GET", self.path))
                caminho = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
                modo = dono.modos.get(caminho)
                inicio = time.monotonic()
                try:
                    if modo == "gotejar":
                        self.send_response(200)
                        self.send_header("Content-Type", "text/html; charset=utf-8")
                        self.send_header("Content-Length", "1000000")
                        self.end_headers()
                        self.wfile.flush()
                        while time.monotonic() - inicio < dono.duracao and not dono._fim.is_set():
                            self.wfile.write(b" ")
                            self.wfile.flush()
                            dono._fim.wait(dono.intervalo)
                        return
                    if modo == "mudo":
                        dono._fim.wait(dono.duracao)
                        return
                    status, cab, corpo = dono.rotas.get(caminho, (404, {"Content-Type": "text/plain"}, b"nao ha"))
                    self.send_response(status)
                    for k, v in cab.items():
                        self.send_header(k, v)
                    self.send_header("Content-Length", str(len(corpo)))
                    self.end_headers()
                    self.wfile.write(corpo)
                except (BrokenPipeError, ConnectionResetError):
                    return

            def log_message(self, *a):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.porta = self.httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.porta}"
        threading.Thread(target=self.httpd.serve_forever, args=(0.05,), daemon=True).start()

    def parar(self):
        self._fim.set()
        self.httpd.shutdown()
        self.httpd.server_close()


def rodar_trocado(*args, xdg, espelho, troca, timeout=60):
    """Roda o comando com nomes do módulo trocados (ver rodar_trocado.py). Devolve (CompletedProcess, segundos)."""
    A.conferir_comando()
    inicio = time.monotonic()
    r = subprocess.run([sys.executable, "-I", str(RODAR_TROCADO), str(A.COMANDO), json.dumps(troca), *args],
                       capture_output=True, text=True, timeout=timeout, env=A.ambiente(xdg, espelho),
                       cwd=str(Path(xdg).parent))
    return r, time.monotonic() - inicio


def conferir_troca(teste, r):
    """O executor sai 97/98 quando falta um nome que a spec fixa: é falha do critério, com a razão."""
    if r.returncode in (97, 98) and "rodar_trocado:" in r.stderr:
        teste.fail(r.stderr.strip())


def ficha_ao_lado(caminho):
    return json.loads(Path(caminho).with_suffix(".json").read_text(encoding="utf-8"))


def sem_arquivo_de_logo(cache):
    return [a for a in A.arquivos_do_cache(cache) if not a.startswith("indices/")]


# ---------------------------------------------------------------- 1. limpeza: todo atributo é lido como CSS

ATRIBUTOS = ["fill", "mask", "filter", "clip-path", "marker-start", "cursor", "qualquer"]

VALORES_BARRA = {
    "barra75": r"\75rl(http://127.0.0.1:9/x.svg#a)",
    "barrau": r"u\rl(http://127.0.0.1:9/x.svg#a)",
    "barra000075": r"\000075rl(http://127.0.0.1:9/x.svg#a)",
    "barramaiuscula": r"\55RL(http://127.0.0.1:9/x.svg#a)",
    "barrasozinha": "#f00\\9",
}

VALORES_CSS = {
    "imageset": 'image-set("x.png" 1x)',
    "imagesetmaiusculo": "IMAGE-SET('x.png' 1x)",
    "imagem": 'image("x.png")',
    "crossfade": 'cross-fade(50% "a.png", "b.png")',
    "crossfademisto": 'Cross-Fade(50% "a.png", "b.png")',
    "elemento": "element(#bom)",
    "mozelemento": "-moz-element(#bom)",
    "importa": "@import 'x.css'",
    "expressao": "expression(alert(1))",
    "mozbinding": "-moz-binding:x",
    "behavior": "behavior: x.htc",
}

PROIBIDOS = ("\\", "@import", "javascript:", "expression(", "image-set(", "image(", "cross-fade(", "element(",
             "-moz-binding", "behavior:")

FE_FICAM = ["feBlend", "feColorMatrix", "feComponentTransfer", "feComposite", "feConvolveMatrix",
            "feDiffuseLighting", "feDisplacementMap", "feDistantLight", "feDropShadow", "feFlood", "feFuncA",
            "feFuncB", "feFuncG", "feFuncR", "feGaussianBlur", "feMerge", "feMergeNode", "feMorphology", "feOffset",
            "fePointLight", "feSpecularLighting", "feSpotLight", "feTile", "feTurbulence"]
FE_SAEM = ["feScript", "fence", "feImagex", "feblend"]


def svg_atributos(valor):
    """Um retângulo por atributo de ATRIBUTOS, todos com o mesmo valor hostil."""
    alvos = "".join(f'<rect id="alvo-{n}" x="0" y="0" width="4" height="4" {n}={quoteattr(valor)}/>'
                    for n in ATRIBUTOS)
    return svg(alvos)


def svg_fe():
    i = 'id="fe-{0}"'.format
    filtro = (
        f'<feBlend {i("feBlend")} in="SourceGraphic"/>'
        f'<feColorMatrix {i("feColorMatrix")} type="saturate" values="0.5"/>'
        f'<feComponentTransfer {i("feComponentTransfer")}>'
        f'<feFuncA {i("feFuncA")} type="identity"/><feFuncB {i("feFuncB")} type="identity"/>'
        f'<feFuncG {i("feFuncG")} type="identity"/><feFuncR {i("feFuncR")} type="identity"/>'
        f'</feComponentTransfer>'
        f'<feComposite {i("feComposite")} operator="over"/>'
        f'<feConvolveMatrix {i("feConvolveMatrix")} order="3" kernelMatrix="0 0 0 0 1 0 0 0 0"/>'
        f'<feDiffuseLighting {i("feDiffuseLighting")}><feDistantLight {i("feDistantLight")} azimuth="45"/>'
        f'</feDiffuseLighting>'
        f'<feDisplacementMap {i("feDisplacementMap")} scale="1"/>'
        f'<feDropShadow {i("feDropShadow")} dx="1" dy="1"/>'
        f'<feFlood {i("feFlood")} flood-color="#00aa00"/>'
        f'<feGaussianBlur {i("feGaussianBlur")} stdDeviation="1"/>'
        f'<feMerge {i("feMerge")}><feMergeNode {i("feMergeNode")}/></feMerge>'
        f'<feMorphology {i("feMorphology")} radius="1"/>'
        f'<feOffset {i("feOffset")} dx="1"/>'
        f'<feSpecularLighting {i("feSpecularLighting")}><fePointLight {i("fePointLight")} x="1" y="1" z="1"/>'
        f'<feSpotLight {i("feSpotLight")} x="1" y="1" z="1"/></feSpecularLighting>'
        f'<feTile {i("feTile")}/>'
        f'<feTurbulence {i("feTurbulence")} baseFrequency="0.1"/>'
        + "".join(f'<{n} {i(n)}/>' for n in FE_SAEM)
    )
    return svg(f'<defs><filter id="f">{filtro}</filter></defs>')


def svg_style(texto):
    return svg(f"<style>{texto}</style>")


SVG_NORMAL = svg(
    '<defs><linearGradient id="g"><stop offset="0" stop-color="#00aa00"/></linearGradient></defs>'
    '<path id="caminho" d="M0 0L10 10" fill="#fff" transform="translate(2 3) rotate(4)" stroke-width="2"/>'
    '<rect id="gradiente" x="0" y="0" width="4" height="4" fill="url(#g)"/>'
    '<style>.k { fill: #ff0000; }</style>')


class LimpezaLeTodoAtributoComoCss(unittest.TestCase):
    def setUp(self):
        self.p = A.Pastas()
        self.addCleanup(self.p.limpar)
        arquivos = {}
        for nome, valor in {**VALORES_BARRA, **VALORES_CSS}.items():
            arquivos[nome] = svg_atributos(valor)
        arquivos["fe"] = svg_fe()
        arquivos["styleimagem"] = svg_style('.k { fill: image("x.png"); }')
        arquivos["stylecrossfade"] = svg_style('.k { fill: cross-fade(50% "a.png", "b.png"); }')
        arquivos["styleelemento"] = svg_style(".k { fill: element(#bom); }")
        arquivos["normal"] = SVG_NORMAL
        rotas, entradas = {}, []
        for nome, dados in arquivos.items():
            entradas.append({"name": nome, "shortname": nome, "url": f"https://{nome}.localhost/",
                             "files": [f"{nome}.svg"]})
            rotas[f"/{A.GIL}/logos/{nome}.svg"] = A.rota(dados, "image/svg+xml")
        rotas[A.INDICES["gilbarbara"]] = A.indice_json(entradas)
        rotas[A.INDICES["devicon"]] = A.indice_json([])
        rotas[A.INDICES["simple-icons"]] = A.indice_json([])
        self.esp = A.Servidor(rotas)
        self.addCleanup(self.esp.parar)

    def limpo(self, nome):
        r = A.rodar(nome, xdg=self.p.xdg, espelho=self.esp.url)
        self.assertEqual(r.returncode, 0, f"{nome}: {r.stderr}")
        caminho = Path(r.stdout.strip())
        self.assertEqual(caminho, self.p.cache / "cor" / f"{nome}.svg")
        dados = caminho.read_bytes()
        raiz = ET.fromstring(dados)
        self.assertEqual(cor_do_bom(dados), "#00aa00", f"{nome}: o desenho bom sumiu")
        return raiz, ficha_ao_lado(caminho)

    def nenhum_valor_proibido(self, raiz, nome):
        for el in raiz.iter():
            for attr, valor in el.attrib.items():
                for marca in PROIBIDOS:
                    self.assertNotIn(marca, valor.lower(),
                                     f"{nome}: {attr}={valor!r} em {A.localname(el.tag)} ficou")

    def conferir_atributos(self, nome):
        with self.subTest(arquivo=nome):
            self._conferir_atributos(nome)

    def _conferir_atributos(self, nome):
        raiz, ficha = self.limpo(nome)
        por_id = {e.get("id"): e for e in raiz.iter() if e.get("id")}
        for attr in ATRIBUTOS:
            with self.subTest(arquivo=nome, atributo=attr):
                alvo = por_id.get(f"alvo-{attr}")
                self.assertIsNotNone(alvo, "o retângulo fica: só o atributo sai")
                self.assertNotIn(attr, alvo.attrib, f"{attr} com valor hostil ficou")
                self.assertIn(f"atributo {attr}", ficha["limpeza"])
        self.nenhum_valor_proibido(raiz, nome)

    def test_barra_invertida_em_qualquer_atributo_sai(self):
        for nome in VALORES_BARRA:
            self.conferir_atributos(nome)

    def test_funcoes_css_que_buscam_ou_executam_saem_de_qualquer_atributo(self):
        for nome in VALORES_CSS:
            self.conferir_atributos(nome)

    def test_atributos_normais_e_url_interno_ficam(self):
        raiz, ficha = self.limpo("normal")
        self.assertEqual(ficha["limpeza"], [])
        por_id = {e.get("id"): e for e in raiz.iter() if e.get("id")}
        caminho = por_id["caminho"]
        self.assertEqual(caminho.get("d"), "M0 0L10 10")
        self.assertEqual(caminho.get("fill"), "#fff")
        self.assertEqual(caminho.get("transform"), "translate(2 3) rotate(4)")
        self.assertEqual(caminho.get("stroke-width"), "2")
        self.assertEqual(por_id["gradiente"].get("fill"), "url(#g)")
        estilos = [e for e in raiz.iter() if A.localname(e.tag) == "style"]
        self.assertEqual(len(estilos), 1, "style sem nada proibido fica")

    def test_elemento_style_com_image_cross_fade_ou_element_sai(self):
        for nome in ("styleimagem", "stylecrossfade", "styleelemento"):
            with self.subTest(arquivo=nome):
                raiz, ficha = self.limpo(nome)
                self.assertEqual([e for e in raiz.iter() if A.localname(e.tag) == "style"], [])
                self.assertIn("elemento style", ficha["limpeza"])

    def test_fe_e_lista_fechada(self):
        raiz, ficha = self.limpo("fe")
        nomes = [A.localname(e.tag) for e in raiz.iter()]
        for n in FE_FICAM:
            with self.subTest(fica=n):
                self.assertIn(n, nomes)
                self.assertTrue(any(e.get("id") == f"fe-{n}" for e in raiz.iter()))
        for n in FE_SAEM:
            with self.subTest(sai=n):
                self.assertNotIn(n, nomes)
                self.assertIn(f"elemento {n}", ficha["limpeza"])


# ---------------------------------------------------------------- 2. o cache só responde a quem pediu aquele site

def svg_cor(cor):
    return (f'{CABECA}<circle id="bom" cx="16" cy="16" r="12" fill="{cor}"/></svg>').encode()


HIFEN, JUNTO, NOME, CASA = "#aa0000", "#00aa00", "#0000aa", "#aaaa00"


class CachePorSitio(unittest.TestCase):
    """`a-b.localhost` e `ab.localhost` têm a mesma chave (`abdotlocalhost`). Os dois casam pelo host com o
    `url` de entradas diferentes do `gilbarbara`, cada uma com um arquivo de cor própria."""

    ENTRADAS = [
        {"name": "Site Hifen", "shortname": "site-hifen", "url": "https://a-b.localhost/", "files": ["hifen.svg"]},
        {"name": "Site Junto", "shortname": "site-junto", "url": "https://ab.localhost/", "files": ["junto.svg"]},
        {"name": "Home Assistant", "shortname": "home-assistant", "url": "https://ha.localhost/",
         "files": ["casa.svg"]},
    ]
    # Entrada de nome cuja chave é a do site `ab.localhost`. Só nos testes que pedem o site por URL (a URL pula o
    # casamento por nome; o nome puro `ab.localhost` casaria com ela).
    NOME_COLIDE = {"name": "abdotlocalhost", "shortname": "abdotlocalhost", "url": "https://nome.localhost/",
                   "files": ["nome.svg"]}

    def montar(self, com_nome=False):
        self.p = A.Pastas()
        self.addCleanup(self.p.limpar)
        entradas = list(self.ENTRADAS) + ([self.NOME_COLIDE] if com_nome else [])
        rotas = {A.INDICES["gilbarbara"]: A.indice_json(entradas),
                 A.INDICES["devicon"]: A.indice_json([]),
                 A.INDICES["simple-icons"]: A.indice_json([])}
        for arq, cor in (("hifen", HIFEN), ("junto", JUNTO), ("nome", NOME), ("casa", CASA)):
            rotas[f"/{A.GIL}/logos/{arq}.svg"] = A.rota(svg_cor(cor), "image/svg+xml")
        self.esp = A.Servidor(rotas)
        self.addCleanup(self.esp.parar)

    def logo(self, *args):
        return A.rodar(*args, xdg=self.p.xdg, espelho=self.esp.url)

    def achar(self, pedido, cor, *extra):
        r = self.logo(pedido, *extra)
        self.assertEqual(r.returncode, 0, f"logo {pedido}: {r.stderr}")
        caminho = Path(r.stdout.strip())
        ficha = ficha_ao_lado(caminho)
        dados = caminho.read_bytes()
        self.assertEqual(cor_do_bom(dados), cor, f"logo {pedido} devolveu o arquivo de outro pedido")
        self.assertEqual(ficha["pedido"], pedido)
        self.assertEqual(ficha["sha256"], hashlib.sha256(dados).hexdigest())
        return caminho, ficha

    def baixou(self, arquivo):
        return f"/{A.GIL}/logos/{arquivo}" in self.esp.caminhos()

    def offline_nao_responde(self, pedido, caminho_do_outro):
        antes = caminho_do_outro.read_bytes()
        self.esp.limpar()
        r = self.logo(pedido, "--offline")
        self.assertNotEqual(r.returncode, 0, f"--offline devolveu o arquivo de outro pedido: {r.stdout!r}")
        self.assertEqual(r.stdout, "")
        self.assertEqual(self.esp.recebidas, [], "--offline não abre conexão")
        self.assertEqual(caminho_do_outro.read_bytes(), antes, "--offline não mexe no cache")

    def test_site_de_mesma_chave_procura_de_novo(self):
        self.montar()
        primeiro, f1 = self.achar("a-b.localhost", HIFEN)
        self.assertEqual(f1["pedido"], "a-b.localhost")
        self.esp.limpar()
        segundo, f2 = self.achar("ab.localhost", JUNTO)
        self.assertEqual(segundo, primeiro, "a chave é a mesma: grava por cima")
        self.assertEqual(f2["pedido"], "ab.localhost")
        self.assertTrue(self.baixou("junto.svg"), "procurou de novo")
        self.esp.limpar()
        _, f3 = self.achar("a-b.localhost", HIFEN)
        self.assertEqual(f3["pedido"], "a-b.localhost")
        self.assertTrue(self.baixou("hifen.svg"), "o último pedido fica; o outro site procura de novo")

    def test_site_de_mesma_chave_offline_nao_esta_no_cache(self):
        self.montar()
        primeiro, _ = self.achar("a-b.localhost", HIFEN)
        self.offline_nao_responde("ab.localhost", primeiro)
        self.assertEqual(ficha_ao_lado(primeiro)["pedido"], "a-b.localhost")

    def test_mesmo_site_de_novo_responde_do_cache_sem_rede(self):
        self.montar()
        primeiro, _ = self.achar("ab.localhost", JUNTO)
        for pedido in ("ab.localhost", "https://ab.localhost/", "https://AB.localhost/caminho?x=1"):
            with self.subTest(pedido=pedido):
                self.esp.limpar()
                r = self.logo(pedido)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(Path(r.stdout.strip()), primeiro)
                self.assertEqual(self.esp.recebidas, [], "mesmo sítio: do cache, sem rede")

    def test_nome_de_mesma_chave_nao_recebe_o_arquivo_do_site(self):
        self.montar(com_nome=True)
        site, f = self.achar("https://ab.localhost/", JUNTO)
        self.assertEqual(f["fonte"], "gilbarbara")
        self.offline_nao_responde("abdotlocalhost", site)
        self.esp.limpar()
        nome, f = self.achar("abdotlocalhost", NOME)
        self.assertEqual(nome, site)
        self.assertEqual(f["pedido"], "abdotlocalhost")
        self.assertTrue(self.baixou("nome.svg"))

    def test_site_de_mesma_chave_nao_recebe_o_arquivo_do_nome(self):
        self.montar(com_nome=True)
        nome, _ = self.achar("abdotlocalhost", NOME)
        self.offline_nao_responde("https://ab.localhost/", nome)
        self.esp.limpar()
        _, f = self.achar("https://ab.localhost/", JUNTO)
        self.assertEqual(f["pedido"], "https://ab.localhost/")
        self.assertTrue(self.baixou("junto.svg"))

    def test_nomes_equivalentes_continuam_no_cache(self):
        self.montar()
        primeiro, _ = self.achar("Home Assistant", CASA)
        for pedido in ("home-assistant", "HOME ASSISTANT", "homeassistant"):
            with self.subTest(pedido=pedido):
                self.esp.limpar()
                r = self.logo(pedido)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(Path(r.stdout.strip()), primeiro)
                self.assertEqual(self.esp.recebidas, [], "nomes de mesma chave são o mesmo pedido")
                r = self.logo(pedido, "--offline")
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(Path(r.stdout.strip()), primeiro)


# ---------------------------------------------------------------- 3. o prazo é do download inteiro

class PrazoDoDownloadInteiro(unittest.TestCase):
    def setUp(self):
        self.p = A.Pastas()
        self.addCleanup(self.p.limpar)

    def espelho(self, lentos=()):
        esp = Lento(rotas={c: v for c, v in A.rotas_do_espelho().items()}, modos={c: "gotejar" for c in lentos})
        self.addCleanup(esp.parar)
        return esp

    def rodar(self, *args, espelho):
        r, s = rodar_trocado(*args, xdg=self.p.xdg, espelho=espelho.url,
                             troca={"PRAZO_SITE": PRAZO, "PRAZO_FONTE": PRAZO}, timeout=GOTEJO + 30)
        conferir_troca(self, r)
        return r, s

    def test_constantes_do_prazo(self):
        r, _ = rodar_trocado(xdg=self.p.xdg, espelho="http://127.0.0.1:9/",
                             troca={"valores": ["PRAZO_SITE", "PRAZO_FONTE"]})
        conferir_troca(self, r)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), {"PRAZO_SITE": 10, "PRAZO_FONTE": 20})

    def test_pagina_que_pinga_e_cortada_no_prazo_com_codigo_3(self):
        esp = self.espelho()
        site = Lento(modos={"/pagina/": "gotejar"})
        self.addCleanup(site.parar)
        url = f"{site.url}/pagina/"
        r, s = self.rodar(url, espelho=esp)
        self.assertLess(s, PRAZO + FOLGA_PRAZO, f"o comando levou {s:.1f} s com prazo de {PRAZO} s")
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertEqual(sem_arquivo_de_logo(self.p.cache), [])
        # o mesmo código e a mesma mensagem de quando o prazo estoura sem byte nenhum
        site.modos["/pagina/"] = "mudo"
        r_mudo, s_mudo = self.rodar(url, espelho=esp)
        self.assertLess(s_mudo, PRAZO + FOLGA_PRAZO)
        self.assertEqual(r.returncode, r_mudo.returncode)
        self.assertEqual(r.stderr, r_mudo.stderr)

    def test_candidato_que_pinga_e_cortado_e_a_busca_segue(self):
        esp = self.espelho()
        lento = Lento(modos={"/lento.png": "gotejar"})
        self.addCleanup(lento.parar)
        site = A.Servidor({
            "/caso/": A.rota(f'<html><head><link rel="icon" href="{lento.url}/lento.png"></head></html>',
                             "text/html"),
            "/favicon.ico": A.rota(A.ico(AZUL)),
        })
        self.addCleanup(site.parar)
        r, s = self.rodar(f"{site.url}/caso/", espelho=esp)
        self.assertLess(s, PRAZO + FOLGA_PRAZO, f"o comando levou {s:.1f} s com prazo de {PRAZO} s")
        self.assertEqual(r.returncode, 0, r.stderr)
        f = ficha_ao_lado(r.stdout.strip())
        self.assertEqual(urllib.parse.unquote(f["url"]), f"{site.url}/favicon.ico")
        self.assertIn(("GET", "/lento.png"), lento.recebidas, "o candidato lento foi tentado")

    def test_indice_que_pinga_e_cortado_e_a_fonte_seguinte_responde(self):
        esp = self.espelho(lentos=[A.INDICES["gilbarbara"]])
        r, s = self.rodar("Docker", espelho=esp)
        self.assertLess(s, PRAZO + FOLGA_PRAZO, f"o comando levou {s:.1f} s com prazo de {PRAZO} s")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(ficha_ao_lado(r.stdout.strip())["fonte"], "devicon")


# ---------------------------------------------------------------- 4. o favicon não leva o comando à rede interna

class DestinoInterno(unittest.TestCase):
    """`127.0.0.1` faz o papel de host público e `localhost` o de interno (destino_interno trocado). O site do
    pedido é `self.site`; o que fica "na rede interna" é `self.interno`, que não pode receber nada."""

    def setUp(self):
        self.p = A.Pastas()
        self.addCleanup(self.p.limpar)
        self.esp = A.Servidor(A.rotas_do_espelho())
        self.addCleanup(self.esp.parar)
        self.interno = A.Servidor({
            "/interno.svg": A.rota(SVG_BOM, "image/svg+xml"),
            "/i512.png": A.rota(VERDE),
            "/m.webmanifest": A.rota(json.dumps({"icons": [{"src": "/i512.png", "sizes": "512x512"}]}),
                                     "application/manifest+json"),
            "/pagina/": A.rota('<html><head><link rel="icon" href="/interno.svg"></head></html>', "text/html"),
        })
        self.addCleanup(self.interno.parar)
        self.site = A.Servidor({"/caso/bom.png": A.rota(AZUL), "/favicon.ico": A.rota(A.ico(AZUL))})
        self.addCleanup(self.site.parar)

    def interno_url(self, caminho):
        return f"http://{INTERNO}:{self.interno.porta}{caminho}"

    def pagina(self, *links, host=PUBLICO):
        html = "<html><head>" + "".join(links) + "</head><body></body></html>"
        self.site.rotas["/caso/"] = A.rota(html, "text/html")
        return f"http://{host}:{self.site.porta}/caso/"

    def rodar(self, *args, troca=TROCA_DESTINO, espelho=None):
        r, _ = rodar_trocado(*args, xdg=self.p.xdg, espelho=espelho or self.esp.url, troca=troca)
        conferir_troca(self, r)
        return r

    def escolheu_o_bom(self, r):
        self.assertEqual(r.returncode, 0, r.stderr)
        f = ficha_ao_lado(r.stdout.strip())
        self.assertEqual(urllib.parse.urlsplit(f["url"]).path, "/caso/bom.png", f["url"])
        self.assertEqual(self.interno.recebidas, [], "o destino interno recebeu requisição de um pedido público")
        return f

    def test_icone_apontado_para_destino_interno_nao_e_pedido(self):
        url = self.pagina(f'<link rel="icon" type="image/svg+xml" href="{self.interno_url("/interno.svg")}">',
                          '<link rel="icon" href="/caso/bom.png">')
        self.escolheu_o_bom(self.rodar(url))

    def test_manifest_em_destino_interno_nao_e_pedido(self):
        url = self.pagina(f'<link rel="manifest" href="{self.interno_url("/m.webmanifest")}">',
                          '<link rel="icon" href="/caso/bom.png">')
        self.escolheu_o_bom(self.rodar(url))

    def test_icone_do_manifest_em_destino_interno_nao_e_pedido(self):
        self.site.rotas["/caso/m.webmanifest"] = A.rota(json.dumps(
            {"icons": [{"src": self.interno_url("/i512.png"), "sizes": "512x512"}]}), "application/manifest+json")
        url = self.pagina('<link rel="manifest" href="/caso/m.webmanifest">', '<link rel="icon" href="/caso/bom.png">')
        self.escolheu_o_bom(self.rodar(url))
        self.assertIn("/caso/m.webmanifest", self.site.caminhos(), "o manifest público foi lido")

    def test_candidato_que_redireciona_para_destino_interno_nao_e_seguido(self):
        self.site.rotas["/caso/vai.svg"] = A.redirecionar(self.interno_url("/interno.svg"))
        url = self.pagina('<link rel="icon" type="image/svg+xml" href="/caso/vai.svg">',
                          '<link rel="icon" href="/caso/bom.png">')
        self.escolheu_o_bom(self.rodar(url))
        self.assertIn("/caso/vai.svg", self.site.caminhos())

    def test_pagina_que_redireciona_para_destino_interno_e_codigo_3(self):
        self.site.rotas["/caso/"] = A.redirecionar(self.interno_url("/pagina/"))
        r = self.rodar(f"http://{PUBLICO}:{self.site.porta}/caso/")
        self.assertEqual(r.returncode, 3, f"{r.stdout!r} {r.stderr!r}")
        self.assertEqual(r.stdout, "")
        self.assertTrue(r.stderr.strip())
        self.assertEqual(self.interno.recebidas, [])
        self.assertEqual(sem_arquivo_de_logo(self.p.cache), [])

    def test_pedido_interno_pode_buscar_em_destino_interno(self):
        url = self.pagina(f'<link rel="icon" type="image/svg+xml" href="{self.interno_url("/interno.svg")}">',
                          '<link rel="icon" href="/caso/bom.png">', host=INTERNO)
        r = self.rodar(url)
        self.assertEqual(r.returncode, 0, r.stderr)
        f = ficha_ao_lado(r.stdout.strip())
        self.assertEqual(urllib.parse.urlsplit(f["url"]).path, "/interno.svg", f["url"])
        self.assertIn("/interno.svg", self.interno.caminhos())

    def test_espelho_interno_vale_para_nome_e_para_site_publico(self):
        espelho = f"http://{INTERNO}:{self.esp.porta}/"
        troca = {"publicos": [PUBLICO, "grafana.localhost"], "internos": [INTERNO]}
        r = self.rodar("Docker", troca=troca, espelho=espelho)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(ficha_ao_lado(r.stdout.strip())["fonte"], "gilbarbara")
        r = self.rodar("grafana.localhost", troca=troca, espelho=espelho)
        self.assertEqual(r.returncode, 0, r.stderr)
        f = ficha_ao_lado(r.stdout.strip())
        self.assertEqual(f["fonte"], "gilbarbara")
        self.assertEqual(urllib.parse.urlsplit(f["url"]).path, f"/{A.GIL}/logos/grafana.svg")

    def test_sem_troca_fontes_e_site_em_loopback_funcionam(self):
        r = A.rodar("Docker", xdg=self.p.xdg, espelho=self.esp.url)
        self.assertEqual(r.returncode, 0, r.stderr)
        url = self.pagina('<link rel="icon" href="/caso/bom.png">')
        r = A.rodar(url, xdg=self.p.xdg, espelho=self.esp.url)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(urllib.parse.urlsplit(ficha_ao_lado(r.stdout.strip())["url"]).path, "/caso/bom.png")

    def test_destino_interno_classifica_os_enderecos(self):
        casos = {
            "127.0.0.1": True, "127.8.9.10": True, "::1": True, "localhost": True,   # loopback
            "10.1.2.3": True, "172.16.0.1": True, "192.168.0.1": True, "fd00::1": True,   # privado
            "169.254.1.1": True, "fe80::1": True,                                       # link-local
            "240.0.0.1": True,                                                          # reservado
            "224.0.0.1": True, "ff02::1": True,                                         # multicast
            "0.0.0.0": True, "::": True,                                                # não especificado
            "8.8.8.8": False, "1.1.1.1": False, "2606:4700:4700::1111": False,          # públicos
        }
        r, _ = rodar_trocado(xdg=self.p.xdg, espelho=self.esp.url, troca={"avaliar": list(casos)})
        conferir_troca(self, r)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), casos)


# ---------------------------------------------------------------- 5 e 2. o gerador

def carregar_gerador(nome):
    spec = importlib.util.spec_from_file_location(nome, A.GERADOR)
    m = importlib.util.module_from_spec(spec)
    sys.modules[nome] = m
    spec.loader.exec_module(m)
    return m


rf = carregar_gerador("gerador_diagrama_endurecimento")
PLACA, FOLGA = 32, 4


def gif(w, h):
    return (b"GIF89a" + struct.pack("<HH", w, h) + b"\x80\x00\x00" + b"\xff\xff\xff\x00\x00\x00"
            + b"!\xf9\x04\x01\x00\x00\x00\x00" + b"," + struct.pack("<HHHH", 0, 0, w, h) + b"\x00"
            + b"\x02\x02D\x01\x00;")


def svg_medida(vb, w, h):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}" width="{w}" height="{h}">'
            '<circle cx="5" cy="5" r="5" fill="#ff0000"/></svg>').encode()


def guardar(pasta, chave, dados, ext="png", mime="image/png", pedido=None, sha256=True, variante="cor"):
    """Põe no cache, à mão, `<variante>/<chave>.<ext>` e a ficha. `sha256`: True (o do arquivo), None (sem o
    campo) ou um texto."""
    d = Path(pasta) / variante
    d.mkdir(parents=True, exist_ok=True)
    arq = d / f"{chave}.{ext}"
    if dados is not None:
        arq.write_bytes(dados)
    ficha = {
        "pedido": pedido or chave, "chave": chave, "variante": variante, "fonte": "site", "versao": None,
        "titulo": pedido or chave, "slug": None, "url": f"https://exemplo.localhost/{chave}.{ext}",
        "licenca": "desconhecida", "aviso": A.AVISO, "data": "2026-12-13", "mime": mime, "arquivo": arq.name,
        "limpeza": [],
    }
    if sha256 is True:
        ficha["sha256"] = hashlib.sha256(dados or b"").hexdigest()
    elif sha256 is not None:
        ficha["sha256"] = sha256
    (d / f"{chave}.json").write_text(json.dumps(ficha, ensure_ascii=False), encoding="utf-8")
    return arq


def placas(d):
    return [e for e in d.els if e["type"] == "rectangle" and abs(e["width"] - PLACA) < 0.01
            and abs(e["height"] - PLACA) < 0.01 and str(e["backgroundColor"]).lower() == "#ffffff"]


def imagens(d):
    return [e for e in d.els if e["type"] == "image"]


class BaseGerador(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name)
        self.logos = self.tmp / "logos"
        self.logos.mkdir()

    def construir(self, logos):
        d = rf.Doc()
        d.logos_dir = self.logos
        g = rf.Grade(d)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            for i, lg in enumerate(logos):
                g.peca(rf.servico, 1, i + 1, rotulo=f"P{i + 1}", logo=lg)
            g.montar()
        return d, err.getvalue()

    def um_selo(self, d):
        self.assertEqual(len(placas(d)), 1, "uma placa")
        self.assertEqual(len(imagens(d)), 1, "uma imagem")
        return placas(d)[0], imagens(d)[0]

    def sem_selo(self, d):
        self.assertEqual(placas(d), [])
        self.assertEqual(imagens(d), [])


class GeradorNaoCai(BaseGerador):
    CASOS = {
        "png-largura-0": (A.png(0, 2), "png", "image/png"),
        "png-altura-0": (A.png(2, 0), "png", "image/png"),
        "png-0-por-0": (A.png(0, 0), "png", "image/png"),
        "gif-largura-0": (gif(0, 1), "gif", "image/gif"),
        "gif-altura-0": (gif(1, 0), "gif", "image/gif"),
        "svg-largura-0": (svg_medida("0 0 0 10", "0", "10"), "svg", "image/svg+xml"),
        "svg-altura-0": (svg_medida("0 0 10 0", "10", "0"), "svg", "image/svg+xml"),
        "svg-negativa": (svg_medida("0 0 -10 10", "-10", "10"), "svg", "image/svg+xml"),
        "svg-infinita": (svg_medida("0 0 1e999 10", "1e999", "10"), "svg", "image/svg+xml"),
        "svg-inf": (svg_medida("0 0 inf 10", "inf", "10"), "svg", "image/svg+xml"),
        "svg-nan": (svg_medida("0 0 nan 10", "nan", "10"), "svg", "image/svg+xml"),
        "png-cortado": (A.png(2, 2)[:20], "png", "image/png"),
    }

    def test_medida_zero_negativa_ou_nao_finita_vale_como_quadrada(self):
        for nome, (dados, ext, mime) in self.CASOS.items():
            with self.subTest(caso=nome):
                chave = nome.replace("-", "")
                guardar(self.logos, chave, dados, ext=ext, mime=mime, pedido=nome)
                try:
                    d, err = self.construir([nome])
                except Exception as e:  # noqa: BLE001
                    self.fail(f"montar() levantou {type(e).__name__}: {e}")
                placa, img = self.um_selo(d)
                for el in (placa, img):
                    for k in ("x", "y", "width", "height"):
                        self.assertTrue(math.isfinite(el[k]), f"{el['type']}.{k} = {el[k]}")
                self.assertAlmostEqual(img["width"], PLACA - 2 * FOLGA, delta=0.5)
                self.assertAlmostEqual(img["height"], PLACA - 2 * FOLGA, delta=0.5)
                self.assertEqual(d.logos_faltando, [], err)


class GeradorConfere(BaseGerador):
    def test_sha256_que_nao_bate_fica_sem_selo(self):
        guardar(self.logos, "docker", VERDE, pedido="Docker", sha256=hashlib.sha256(AZUL).hexdigest())
        d, _ = self.construir(["Docker"])
        self.sem_selo(d)
        self.assertEqual(d.logos_faltando, ["Docker"])

    def test_arquivo_trocado_depois_da_ficha_fica_sem_selo(self):
        arq = guardar(self.logos, "docker", VERDE, pedido="Docker")
        arq.write_bytes(AZUL)
        d, _ = self.construir(["Docker"])
        self.sem_selo(d)
        self.assertEqual(d.logos_faltando, ["Docker"])

    def test_sha256_que_bate_tem_selo(self):
        guardar(self.logos, "docker", VERDE, pedido="Docker")
        d, err = self.construir(["Docker"])
        _, img = self.um_selo(d)
        self.assertEqual(img["fileId"], hashlib.sha1(VERDE).hexdigest())
        self.assertEqual(d.logos_faltando, [], err)

    def test_ficha_sem_sha256_vale(self):
        guardar(self.logos, "docker", VERDE, pedido="Docker", sha256=None)
        d, err = self.construir(["Docker"])
        self.um_selo(d)
        self.assertEqual(d.logos_faltando, [], err)

    def test_arquivo_que_e_link_simbolico_fica_sem_selo(self):
        fora = self.tmp / "fora"
        fora.mkdir()
        (fora / "real.png").write_bytes(VERDE)
        (self.logos / "cor").mkdir()
        (self.logos / "cor" / "vizinho.png").write_bytes(VERDE)
        for chave, alvo in (("docker", fora / "real.png"), ("traefik", self.logos / "cor" / "vizinho.png"),
                            ("relativo", Path("vizinho.png"))):
            with self.subTest(alvo=str(alvo)):
                guardar(self.logos, chave, VERDE, pedido=chave)
                arq = self.logos / "cor" / f"{chave}.png"
                arq.unlink()
                arq.symlink_to(alvo)
                d, _ = self.construir([chave])
                self.sem_selo(d)
                self.assertEqual(d.logos_faltando, [chave])


class SitioNoGerador(BaseGerador):
    def test_site_de_sitio_diferente_fica_sem_selo(self):
        guardar(self.logos, "abdotlocalhost", VERDE, pedido="a-b.localhost")
        d, err = self.construir(["a-b.localhost", "ab.localhost", "abdotlocalhost", "https://a-b.localhost/x"])
        self.assertEqual(len(imagens(d)), 2, "a-b.localhost e https://a-b.localhost/x têm o mesmo sítio da ficha")
        self.assertEqual(d.logos_faltando, ["ab.localhost", "abdotlocalhost"], err)

    def test_ficha_pedida_por_nome_serve_a_qualquer_pedido_da_chave(self):
        # No gerador, ficha sem sítio (pedida por nome) serve a qualquer pedido daquela chave, como já servia;
        # é o que test_diagrama_logo.SeloComArquivo.test_chave_do_pedido_como_no_comando fixa.
        guardar(self.logos, "abdotlocalhost", VERDE, pedido="abdotlocalhost")
        d, err = self.construir(["ab.localhost", "https://ab.localhost/"])
        self.assertEqual(len(imagens(d)), 2)
        self.assertEqual(d.logos_faltando, [], err)

    def test_porta_faz_parte_do_sitio(self):
        guardar(self.logos, "abdotlocalhost8080", VERDE, pedido="http://ab.localhost:8080/")
        d, err = self.construir(["https://AB.localhost:8080/painel", "http://a-b.localhost:8080/",
                                 "abdotlocalhost8080"])
        self.assertEqual(len(imagens(d)), 1, "mesmo host e porta: o mesmo sítio")
        self.assertEqual(d.logos_faltando, ["http://a-b.localhost:8080/", "abdotlocalhost8080"], err)

    def test_nomes_equivalentes_tem_selo(self):
        guardar(self.logos, "homeassistant", VERDE, pedido="Home Assistant")
        d, err = self.construir(["home-assistant", "HOME ASSISTANT", "Home Assistant"])
        self.assertEqual(len(imagens(d)), 3)
        self.assertEqual(d.logos_faltando, [], err)


if __name__ == "__main__":
    unittest.main()
