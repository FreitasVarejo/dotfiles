"""Apoio dos testes do comando `logo` e do selo no gerador (agents/tests/test_logo_*.py e test_diagrama_logo.py).

O servidor de teste (http.server da biblioteca padrão, em 127.0.0.1, numa porta livre, numa thread) serve as
fixtures e anota cada requisição que recebe: é assim que os testes provam "do cache, sem rede", "`--offline` não
abre conexão" e "nenhum serviço de terceiros recebe o domínio". O comando roda como processo, pelo caminho do
arquivo, com o cache numa pasta temporária (`XDG_DATA_HOME`) e as fontes apontadas para o servidor
(`LOGO_ESPELHO`). Proxy morto no ambiente do comando: o que escapar do espelho e do site de teste não chega à
internet. As imagens mínimas (PNG, ICO, GIF, JPEG, WebP) são geradas aqui, em bytes."""

import glob
import http.server
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import urllib.parse
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

AQUI = Path(__file__).resolve().parent
REPO = AQUI.parents[3]
COMANDO = REPO / "bash" / ".local" / "bin" / "logo"
GERADOR = REPO / "agents" / "skills" / "diagrama-de-arquitetura" / "gerador.py"
ESPELHO = AQUI / "espelho"
SITES = AQUI / "sites"
LIMPEZA = AQUI / "limpeza"

COMMIT_GIL = "875d71c5a8e4aa90a33f8b3ea15b8945de9cc183"
GIL = f"gh/gilbarbara/logos@{COMMIT_GIL}"
DEV = "npm/devicon@2.18.0"
SI = "npm/simple-icons@16.41.0"
INDICES = {
    "gilbarbara": f"/{GIL}/logos.json",
    "devicon": f"/{DEV}/devicon.json",
    "simple-icons": f"/{SI}/data/simple-icons.json",
}
VERSOES = {"gilbarbara": COMMIT_GIL, "devicon": "2.18.0", "simple-icons": "16.41.0"}
LICENCAS = {"gilbarbara": "CC0-1.0", "devicon": "MIT", "simple-icons": "CC0-1.0"}
AVISO = "A licença cobre o arquivo. A marca é do dono dela."
TINTA = "#1e1e1e"
SVG_NS = "http://www.w3.org/2000/svg"
XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
EXTENSOES = {"svg", "png", "ico", "jpg", "gif", "webp"}

TIPOS = {".json": "application/json", ".svg": "image/svg+xml", ".html": "text/html; charset=utf-8",
         ".webmanifest": "application/manifest+json"}


# ---------------------------------------------------------------- servidor de teste

class Servidor:
    """Servidor HTTP de teste. `rotas`: caminho (sem query, já decodificado) -> (status, cabeçalhos, corpo).
    `pasta`: serve os arquivos dela (`/caso/` é `caso/index.html`). `recebidas`: (método, caminho com query,
    cabeçalhos) de cada requisição, na ordem."""

    def __init__(self, rotas=None, pasta=None):
        self.rotas = dict(rotas or {})
        self.pasta = pasta
        self.recebidas = []
        self._trava = threading.Lock()
        dono = self

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def _responder(self, corpo_junto=True):
                with dono._trava:
                    dono.recebidas.append((self.command, self.path, dict(self.headers.items())))
                caminho = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
                r = dono.resposta_de(caminho)
                if r is None:
                    r = (404, {"Content-Type": "text/plain"}, b"nao ha")
                status, cab, corpo = r
                self.send_response(status)
                for k, v in cab.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(corpo)))
                self.end_headers()
                if corpo_junto:
                    self.wfile.write(corpo)

            def do_GET(self):
                self._responder()

            def do_HEAD(self):
                self._responder(corpo_junto=False)

            def do_POST(self):
                self._responder()

            def log_message(self, *a):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.porta = self.httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.porta}"
        self._thread = threading.Thread(target=self.httpd.serve_forever, args=(0.05,), daemon=True)
        self._thread.start()

    def resposta_de(self, caminho):
        if caminho in self.rotas:
            return self.rotas[caminho]
        if self.pasta is not None:
            alvo = (self.pasta / caminho.lstrip("/")).resolve()
            if alvo.is_dir():
                alvo = alvo / "index.html"
            if alvo.is_file() and Path(self.pasta).resolve() in alvo.parents:
                return 200, {"Content-Type": TIPOS.get(alvo.suffix, "application/octet-stream")}, alvo.read_bytes()
        return None

    def caminhos(self):
        with self._trava:
            return [urllib.parse.unquote(urllib.parse.urlsplit(p).path) for _, p, _ in self.recebidas]

    def limpar(self):
        with self._trava:
            self.recebidas.clear()

    def parar(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def rotas_do_espelho(pasta=ESPELHO):
    """As fixtures das fontes, no caminho que elas têm no jsDelivr."""
    rotas = {}
    for f in sorted(Path(pasta).rglob("*")):
        if f.is_file():
            rotas["/" + f.relative_to(pasta).as_posix()] = (200, {"Content-Type": TIPOS.get(f.suffix, "application/octet-stream")},
                                                            f.read_bytes())
    return rotas


def rota(corpo, tipo="application/octet-stream", status=200, **cab):
    if isinstance(corpo, str):
        corpo = corpo.encode("utf-8")
    h = {"Content-Type": tipo}
    h.update({k.replace("_", "-"): v for k, v in cab.items()})
    return status, h, corpo


def redirecionar(para, status=302):
    return status, {"Location": para, "Content-Type": "text/plain"}, b""


def indice_json(entradas):
    return rota(json.dumps(entradas, ensure_ascii=False), "application/json")


def porta_fechada():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


# ---------------------------------------------------------------- o comando

def ambiente(xdg, espelho=None, **extra):
    """Ambiente do comando: o cache em `xdg`, HOME numa pasta temporária ao lado, as fontes no espelho de teste e
    um proxy morto para o que não for 127.0.0.1 nem localhost."""
    fora = {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "LOGO_ESPELHO", "XDG_DATA_HOME"}
    env = {k: v for k, v in os.environ.items() if k.upper() not in fora}
    casa = Path(xdg).parent / "casa"
    casa.mkdir(exist_ok=True)
    morto = f"http://127.0.0.1:{porta_fechada()}"
    env.update(HOME=str(casa), XDG_DATA_HOME=str(xdg), http_proxy=morto, https_proxy=morto, HTTP_PROXY=morto,
               HTTPS_PROXY=morto, no_proxy="127.0.0.1,localhost", NO_PROXY="127.0.0.1,localhost")
    if espelho:
        env["LOGO_ESPELHO"] = espelho.rstrip("/") + "/"
    for k, v in extra.items():
        if v is None:
            env.pop(k, None)
        else:
            env[k] = v
    return env


def conferir_comando():
    if not COMANDO.is_file():
        raise AssertionError(f"o comando {COMANDO} não existe")
    if not os.access(COMANDO, os.X_OK):
        raise AssertionError(f"o comando {COMANDO} não é executável")


def rodar(*args, xdg, espelho=None, env=None, cwd=None, timeout=60):
    """Roda `logo` como processo, pelo caminho do arquivo. Comando ausente é falha (AssertionError), não erro."""
    conferir_comando()
    return subprocess.run([str(COMANDO), *args], capture_output=True, text=True, timeout=timeout,
                          env=env or ambiente(xdg, espelho), cwd=cwd or str(Path(xdg).parent))


class Pastas:
    """Uma pasta temporária por teste: `xdg` (o XDG_DATA_HOME do comando) e `cache` (xdg/logos)."""

    def __init__(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="logo-teste-")
        self.raiz = Path(self._tmp.name)
        self.xdg = self.raiz / "dados"
        self.xdg.mkdir()
        self.cache = self.xdg / "logos"

    def limpar(self):
        for p in self.raiz.rglob("*"):
            try:
                p.chmod(0o700 if p.is_dir() else 0o600)
            except OSError:
                pass
        self.raiz.chmod(0o700)
        self._tmp.cleanup()


def arquivos_do_cache(cache):
    """Todos os arquivos do cache, relativos a ele (`cor/docker.svg`...)."""
    cache = Path(cache)
    if not cache.exists():
        return []
    return sorted(p.relative_to(cache).as_posix() for p in cache.rglob("*") if p.is_file())


def fichas(cache, variante):
    """{chave: ficha} das fichas da variante."""
    pasta = Path(cache) / variante
    if not pasta.is_dir():
        return {}
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(pasta.glob("*.json"))}


# ---------------------------------------------------------------- SVG

def localname(nome):
    return nome.rsplit("}", 1)[-1]


def namespace(nome):
    return nome[1:].split("}", 1)[0] if nome.startswith("{") else ""


PERMITIDOS = {"svg", "g", "defs", "symbol", "use", "path", "rect", "circle", "ellipse", "line", "polyline",
              "polygon", "text", "tspan", "title", "desc", "linearGradient", "radialGradient", "stop", "clipPath",
              "mask", "pattern", "style", "filter"}
URL_FORA = re.compile(r"url\(\s*(?![\"']?\s*#)", re.I)
NUMERO = re.compile(r"\s*[0-9]+(\.[0-9]+)?\s*(px)?\s*")


def permitido(tag):
    if namespace(tag) != SVG_NS:
        return False
    nome = localname(tag)
    return nome in PERMITIDOS or (nome.startswith("fe") and nome != "feImage")


def problemas_do_svg(dados):
    """O que, no SVG limpo, a spec diz que não pode estar lá. Lista vazia: passou."""
    erros = []
    try:
        texto = dados.decode("utf-8")
    except UnicodeDecodeError:
        return ["não é UTF-8"]
    for marca in ("<!DOCTYPE", "<!ENTITY", "<!--", "<?xml-stylesheet"):
        if marca.lower() in texto.lower():
            erros.append(f"tem {marca}")
    if re.search(r"<\?(?!xml[\s?])", texto):
        erros.append("tem instrução de processamento")
    try:
        raiz = ET.fromstring(dados)
    except ET.ParseError as e:
        return erros + [f"XML quebrado: {e}"]
    if raiz.tag != f"{{{SVG_NS}}}svg":
        erros.append(f"raiz {raiz.tag}")
    for k in ("viewBox", "width", "height"):
        if k not in raiz.attrib:
            erros.append(f"raiz sem {k}")
    for k in ("width", "height"):
        if k in raiz.attrib and not NUMERO.fullmatch(raiz.attrib[k]):
            erros.append(f"raiz com {k} não numérico: {raiz.attrib[k]!r}")
    for el in raiz.iter():
        if not permitido(el.tag):
            erros.append(f"elemento {el.tag}")
        for nome, valor in el.attrib.items():
            local = localname(nome)
            if local.lower().startswith("on"):
                erros.append(f"atributo {nome} em {localname(el.tag)}")
            if local == "href" and not valor.startswith("#"):
                erros.append(f"href {valor!r}")
            if "javascript:" in valor.lower():
                erros.append(f"javascript: em {nome}")
            if URL_FORA.search(valor):
                erros.append(f"url() de fora em {nome}")
            if namespace(nome) and nome not in (XLINK_HREF, XML_SPACE):
                erros.append(f"atributo de outro namespace {nome}")
        if localname(el.tag) == "style":
            t = (el.text or "").lower()
            if "@import" in t or "javascript:" in t or "expression(" in t or URL_FORA.search(t):
                erros.append("style com @import, javascript:, expression( ou url() de fora")
    return erros


def numeros(texto):
    return [float(x) for x in re.findall(r"-?[0-9]+(?:\.[0-9]+)?", texto)]


# ---------------------------------------------------------------- imagens mínimas

def png(w=2, h=2, rgba=(255, 0, 0, 255)):
    """PNG válido, RGBA de 8 bits, de uma cor só."""
    def bloco(tipo, dados):
        return struct.pack(">I", len(dados)) + tipo + dados + struct.pack(">I", zlib.crc32(tipo + dados) & 0xFFFFFFFF)
    linha = b"\x00" + bytes(rgba) * w
    return (b"\x89PNG\r\n\x1a\n" + bloco(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + bloco(b"IDAT", zlib.compress(linha * h)) + bloco(b"IEND", b""))


def ico(imagem_png, w=2, h=2):
    """ICO com uma entrada só, que é um PNG (o formato que os navegadores aceitam)."""
    return (struct.pack("<HHH", 0, 1, 1) + struct.pack("<BBBBHHII", w % 256, h % 256, 0, 0, 1, 32, len(imagem_png), 22)
            + imagem_png)


GIF = (b"GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00"
       b",\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;")
JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00" + b"\x00" * 16 + b"\xff\xd9"
WEBP = b"RIFF" + struct.pack("<I", 26) + b"WEBPVP8L" + struct.pack("<I", 14) + b"\x2f\x00\x00\x00\x00" + b"\x00" * 9


def ler_png(dados):
    """(largura, altura, pixels RGBA) de um PNG de 8 bits, RGB ou RGBA, sem entrelaçamento (o que o CLI do
    Excalidraw escreve)."""
    assert dados[:8] == b"\x89PNG\r\n\x1a\n", "não é PNG"
    i, idat, w = 8, b"", None
    while i < len(dados):
        n, tipo = struct.unpack(">I4s", dados[i:i + 8])
        corpo = dados[i + 8:i + 8 + n]
        if tipo == b"IHDR":
            w, h, prof, tipo_cor, _, _, entrelaca = struct.unpack(">IIBBBBB", corpo)
            assert prof == 8 and tipo_cor in (2, 6) and not entrelaca, (prof, tipo_cor, entrelaca)
            canais = 4 if tipo_cor == 6 else 3
        elif tipo == b"IDAT":
            idat += corpo
        i += 12 + n
    cru = zlib.decompress(idat)
    passo = w * canais
    anterior = bytearray(passo)
    pixels = []
    pos = 0
    for _ in range(h):
        filtro = cru[pos]
        linha = bytearray(cru[pos + 1:pos + 1 + passo])
        pos += 1 + passo
        for x in range(passo):
            a = linha[x - canais] if x >= canais else 0
            b = anterior[x]
            c = anterior[x - canais] if x >= canais else 0
            if filtro == 1:
                linha[x] = (linha[x] + a) & 255
            elif filtro == 2:
                linha[x] = (linha[x] + b) & 255
            elif filtro == 3:
                linha[x] = (linha[x] + (a + b) // 2) & 255
            elif filtro == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                linha[x] = (linha[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        for x in range(0, passo, canais):
            px = tuple(linha[x:x + canais])
            pixels.append(px if canais == 4 else px + (255,))
        anterior = linha
    return w, h, pixels


def contar_cor(pixels, rgb, tol=40):
    return sum(1 for r, g, b, a in pixels
               if a > 200 and abs(r - rgb[0]) <= tol and abs(g - rgb[1]) <= tol and abs(b - rgb[2]) <= tol)


# ---------------------------------------------------------------- CLI do Excalidraw

def excalidraw_cli():
    achado = shutil.which("excalidraw")
    if achado:
        return achado
    nvm = sorted(glob.glob(str(Path.home() / ".nvm" / "versions" / "node" / "*" / "bin" / "excalidraw")))
    return nvm[-1] if nvm else None


def navegador():
    v = os.environ.get("EXCALIDRAW_BROWSER_PATH")
    if v and Path(v).is_file():
        return v
    achados = sorted(glob.glob(str(Path.home() / ".cache" / "ms-playwright" / "chromium_headless_shell-*"
                                   / "chrome-headless-shell-linux64" / "chrome-headless-shell")))
    return achados[-1] if achados else None


def rodar_excalidraw(*args, timeout=120):
    cli = excalidraw_cli()
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join([str(Path(cli).parent), env.get("PATH", "")])
    env["EXCALIDRAW_BROWSER_PATH"] = navegador()
    return subprocess.run([cli, *args, "--fonts-url", "none"], capture_output=True, text=True, env=env,
                          timeout=timeout)
