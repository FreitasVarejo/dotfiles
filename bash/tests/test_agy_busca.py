"""Testes do `bash/.local/bin/agy-busca`.

Um `agy` falso fica na frente do PATH e um servidor HTTP em 127.0.0.1 serve as
páginas. O script é carregado como módulo e o teste injeta o `conecta` que leva
os hosts `*.teste` ao servidor local; qualquer outro destino passa pelo
`conecta_publico` de verdade. Sem rede e sem o `agy` de verdade."""

import contextlib
import gzip
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / ".local" / "bin" / "agy-busca"


def carrega():
    loader = importlib.machinery.SourceFileLoader("agy_busca", str(SCRIPT))
    spec = importlib.util.spec_from_loader("agy_busca", loader)
    modulo = importlib.util.module_from_spec(spec)
    antes = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        loader.exec_module(modulo)
    finally:
        sys.dont_write_bytecode = antes
    return modulo


BUSCA = carrega()

# FAKE_AGY: {"usage": passo, "busca": passo, "leitura": passo}; cada passo é
# {"saida": objeto ou texto, "rc": n, "dorme": s}.
AGY_FALSO = f"""#!{sys.executable}
import json, os, sys, time
args = sys.argv[1:]
etapa = "usage" if args[0] == "usage" else ("leitura" if "--json-schema" in args else "busca")
cwd = os.getcwd()
arquivos = {{n: open(os.path.join(cwd, n), encoding="utf-8").read() for n in os.listdir(cwd)}}
with open(os.path.join(os.environ["LOG_DIR"], etapa + ".json"), "w") as f:
    json.dump({{"args": args, "cwd": cwd, "arquivos": arquivos}}, f)
passo = json.loads(os.environ["FAKE_AGY"])[etapa]
time.sleep(passo.get("dorme", 0))
saida = passo["saida"]
sys.stdout.write(saida if isinstance(saida, str) else json.dumps(saida))
sys.exit(passo.get("rc", 0))
"""

PDFTOTEXT_FALSO = f"""#!{sys.executable}
print("texto tirado do PDF sobre armazenamento. " * 20)
"""

FRASE = 'O botão "Excluir" usa o estilo destrutivo, em vermelho.'
RECHEIO = "<p>" + "Parágrafo de enchimento sobre design de interfaces. " * 12 + "</p>"
HTML = (f"<html><head><title>Botões</title><style>.x{{}}</style></head><body>"
        f"<script>var naoEntra = 1;</script><p>{FRASE.replace(' estilo ', ' <b>estilo</b> ')}</p>"
        f"{RECHEIO}</body></html>")


def pagina(corpo=HTML, tipo="text/html; charset=utf-8", status=200, **headers):
    if isinstance(corpo, str):
        corpo = corpo.encode()
    return status, {"Content-Type": tipo, **headers}, corpo


def redireciona(destino, status=302):
    return status, {"Location": destino}, b""


class Servidor(BaseHTTPRequestHandler):
    def do_GET(self):
        host = self.headers["Host"].split(":")[0]
        self.server.pedidos.append((host, self.path, self.headers["User-Agent"]))
        rota = self.server.rotas.get((host, self.path)) or self.server.rotas.get(self.path)
        status, headers, corpo = rota or pagina("não há", status=404)
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        with contextlib.suppress(OSError):
            self.wfile.write(corpo)

    def log_message(self, *args):
        pass


def sucesso(resposta, **extra):
    return {"saida": {"status": "SUCCESS", "response": resposta, "duration_seconds": 1.0,
                      "usage": {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120},
                      **extra}}


def cota(semanal=0.94, cinco=0.90):
    baldes = [{"id": "gemini-weekly", "remaining_fraction": semanal},
              {"id": "gemini-5h", "remaining_fraction": cinco}]
    outros = [{"id": "3p-weekly", "remaining_fraction": 0.0}]
    return {"saida": {"status": "SUCCESS", "command": {"name": "usage", "data": {
        "groups": [{"buckets": baldes}, {"buckets": outros}]}}}}


def achado(citacao, url="http://a.teste/p", texto="o botão é vermelho"):
    return {"achado": texto, "citacao": citacao, "url": url}


def leitura(*achados, ausente=()):
    saida = {"achados": list(achados), "contradicoes": [], "ausente": list(ausente)}
    return sucesso(json.dumps(saida), structured_output=saida)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.fakebin, self.log, self.temp = (self.tmp / n for n in ("bin", "log", "temp"))
        for d in (self.fakebin, self.log, self.temp):
            d.mkdir()
        for nome, texto in (("agy", AGY_FALSO), ("pdftotext", PDFTOTEXT_FALSO)):
            f = self.fakebin / nome
            f.write_text(texto)
            f.chmod(0o755)
        self.servidor = ThreadingHTTPServer(("127.0.0.1", 0), Servidor)
        self.servidor.rotas, self.servidor.pedidos = {"/p": pagina()}, []
        self.porta = self.servidor.server_address[1]
        threading.Thread(target=self.servidor.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(self.servidor.server_close)
        self.addCleanup(self.servidor.shutdown)

    def conecta(self, endereco, timeout=None, origem=None):
        host = endereco[0]
        if host.endswith(".teste") or host == BUSCA.HOST_DA_BUSCA:
            return socket.create_connection(("127.0.0.1", self.porta), timeout)
        return BUSCA.conecta_publico(endereco, timeout, origem)

    def rodar(self, *args, urls=("http://a.teste/p",), usage=None, busca=None, ler=None,
              path=None):
        for f in self.log.iterdir():
            f.unlink()
        passos = {
            "usage": usage or cota(),
            "busca": busca or sucesso("URLS:\n" + "\n".join(f"- {u}" for u in urls)),
            "leitura": ler or leitura(achado(FRASE)),
        }
        env = {"PATH": path if path is not None else f"{self.fakebin}:/usr/bin:/bin",
               "LOG_DIR": str(self.log), "FAKE_AGY": json.dumps(passos),
               "HOME": str(self.tmp)}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(tempfile, "tempdir", str(self.temp)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = BUSCA.main(list(args or ("botão destrutivo é vermelho?",)), conecta=self.conecta)
        self.assertEqual(list(self.temp.iterdir()), [], "a pasta temporária ficou")
        return rc, out.getvalue(), err.getvalue()

    def chamada(self, etapa):
        arquivo = self.log / f"{etapa}.json"
        return json.loads(arquivo.read_text()) if arquivo.exists() else None

    def paginas_entregues(self):
        return self.chamada("leitura")["arquivos"]


class Fluxo(Base):
    def test_caminho_feliz(self):
        rc, out, err = self.rodar(ler=leitura(achado(FRASE), ausente=["o preço"]))
        self.assertEqual(rc, 0, err)
        self.assertIn(f'- o botão é vermelho | citação: "{FRASE}" | http://a.teste/p', out)
        self.assertNotIn("NÃO CONFERE", out)
        self.assertIn("Não está nas páginas:\n- o preço", out)
        self.assertIn("Páginas NÃO lidas:\n- nenhuma", out)
        self.assertIn("Citações conferidas: 1 de 1", out)
        self.assertIn("total 240", out.splitlines()[-1])
        texto = self.paginas_entregues()["0.txt"]
        self.assertTrue(texto.startswith("URL: http://a.teste/p\n"))
        self.assertIn(FRASE, texto)
        self.assertNotIn("naoEntra", texto)
        self.assertIn("0.txt", self.chamada("leitura")["args"][1])
        self.assertIn(("a.teste", "/p", "agy-busca"), self.servidor.pedidos)

    def test_as_duas_chamadas_levam_trava_modelo_e_json(self):
        self.rodar()
        for etapa in ("busca", "leitura"):
            args = self.chamada(etapa)["args"]
            cfg = json.loads(args[args.index("--settings") + 1])
            self.assertEqual(cfg["permissions"]["deny"],
                             ["write_file(*)", "command(*)", "execute_url(*)", "mcp(*)"])
            self.assertEqual(args[args.index("--model") + 1], "gemini-helium-medium")
            self.assertEqual(args[args.index("--output-format") + 1], "json")
            self.assertEqual(args[args.index("--print-timeout") + 1], "90s")

    def falha(self, trecho, **kw):
        rc, out, err = self.rodar(**kw)
        self.assertEqual(rc, BUSCA.USE_O_CLAUDE, out + err)
        self.assertIn("use a busca do Claude", err)
        self.assertIn(trecho, err)
        return out

    def test_cota_baixa_em_cada_janela_nao_busca(self):
        for usage, nome in ((cota(semanal=0.19), "semanal em 19%"),
                            (cota(cinco=0.0), "de 5 horas em 0%")):
            with self.subTest(nome):
                self.falha(nome, usage=usage)
                self.assertIsNone(self.chamada("busca"))

    def test_cota_no_limite_busca(self):
        rc, _, err = self.rodar(usage=cota(0.20, 0.20))
        self.assertEqual(rc, 0, err)

    def test_usage_ilegivel_nao_busca(self):
        uma_janela = cota()
        del uma_janela["saida"]["command"]["data"]["groups"][0]["buckets"][1]
        sem_fracao = cota()
        del sem_fracao["saida"]["command"]["data"]["groups"][0]["buckets"][0]["remaining_fraction"]
        for nome, usage in (("texto", {"saida": "Gemini Models\t94%"}), ("vazio", {"saida": {}}),
                            ("uma janela só", uma_janela), ("sem fração", sem_fracao),
                            ("exit 1", {"saida": "", "rc": 1})):
            with self.subTest(nome):
                self.falha("usage", usage=usage)
                self.assertIsNone(self.chamada("busca"))

    def test_usage_que_nao_responde(self):
        with mock.patch.object(BUSCA, "PRAZO_USAGE", 0.5):
            self.falha("não respondeu", usage={"dorme": 5, "saida": ""})

    def test_agy_ausente(self):
        vazio = self.tmp / "vazio"
        vazio.mkdir()
        self.falha("agy não está no PATH", path=str(vazio))

    def test_erro_na_busca(self):
        self.falha("código 1", busca={"saida": {"status": "ERROR", "response": ""}, "rc": 1})

    def test_erro_na_leitura_lista_as_paginas(self):
        out = self.falha("código 1", ler={"saida": {"status": "ERROR"}, "rc": 1})
        self.assertIn("- http://a.teste/p : baixada, mas a leitura do agy falhou", out)

    def test_leitura_fora_do_formato(self):
        self.falha("formato pedido", ler=sucesso("achei várias coisas"))

    def test_timeout_em_cada_passo(self):
        with mock.patch.dict(BUSCA.MIDIA["chama_agy"].__globals__, {"FOLGA_SUBPROCESSO": 0}):
            lento = {"dorme": 5, "saida": ""}
            for etapa, kw in (("busca", {"busca": lento}), ("leitura", {"ler": lento})):
                with self.subTest(etapa):
                    rc, _, err = self.rodar("--timeout", "1s", "x", **kw)
                    self.assertEqual(rc, BUSCA.USE_O_CLAUDE, err)
                    self.assertIn("não terminou em 1s", err)

    def test_busca_sem_url(self):
        self.falha("não devolveu URL", busca=sucesso("não achei nada"))

    def test_nenhuma_pagina_legivel_lista_o_que_tentou(self):
        out = self.falha("nenhuma página legível", urls=["http://a.teste/nao-ha"])
        self.assertIn("- http://a.teste/nao-ha : HTTP 404", out)
        self.assertIsNone(self.chamada("leitura"))

    def test_argumento_errado_sai_2_sem_chamar_o_agy(self):
        for args in (("",), ("--timeout", "0s", "x"), ("--nao-existe", "x"), ("a", "b")):
            with self.subTest(args):
                rc, _, _ = self.rodar(*args)
                self.assertEqual(rc, 2)
                self.assertIsNone(self.chamada("usage"))


class Download(Base):
    def motivo(self, url, rotas=None):
        """O motivo com que `url` foi para a lista de não lidas."""
        self.servidor.rotas.update(rotas or {})
        rc, out, err = self.rodar(urls=["http://a.teste/p", url])
        self.assertEqual(rc, 0, err)
        nao_lidas = out.split("Páginas NÃO lidas:\n")[1].split("\nCitações")[0]
        self.assertNotIn("nenhuma", nao_lidas, out)
        self.assertEqual(len(self.paginas_entregues()), 1)
        return nao_lidas

    def test_redirect_da_busca_resolvido_e_sem_repetir(self):
        base = f"http://{BUSCA.HOST_DA_BUSCA}{BUSCA.CAMINHO_DA_BUSCA}"
        for nome in ("um", "dois"):
            self.servidor.rotas[BUSCA.CAMINHO_DA_BUSCA + nome] = redireciona("http://a.teste/p#x")
        rc, out, err = self.rodar(urls=[base + "um", base + "dois", "http://a.teste/p"])
        self.assertEqual(rc, 0, err)
        self.assertEqual(list(self.paginas_entregues()), ["0.txt"])
        self.assertNotIn("grounding", out)
        self.assertEqual([p for h, p, _ in self.servidor.pedidos if p == "/p"], ["/p"])
        # o robots do host da busca não é consultado: o link é só um redirect
        self.assertNotIn((BUSCA.HOST_DA_BUSCA, "/robots.txt", "agy-busca"), self.servidor.pedidos)

    def test_redirect_da_busca_que_nao_resolve(self):
        url = f"http://{BUSCA.HOST_DA_BUSCA}{BUSCA.CAMINHO_DA_BUSCA}morto"
        self.assertIn("não resolveu", self.motivo(url))

    def test_ip_privado_recusado_direto(self):
        for url in (f"http://127.0.0.1:{self.porta}/segredo", f"http://localhost:{self.porta}/segredo",
                    "http://192.168.0.1/", "http://10.0.0.5/", "http://169.254.169.254/latest",
                    "http://100.100.1.1/", "http://0.0.0.0/", f"http://2130706433:{self.porta}/segredo",
                    "http://224.0.0.1/"):
            with self.subTest(url):
                motivo = self.motivo(url)
                self.assertRegex(motivo, "não público|não resolve")
                self.assertNotIn("/segredo", [p for _, p, _ in self.servidor.pedidos])

    def test_ip_privado_recusado_depois_de_redirect(self):
        destino = f"http://127.0.0.1:{self.porta}/segredo"
        casos = {"/vai": redireciona(destino), "/dois": redireciona("http://b.teste/vai"),
                 "/v6": redireciona("http://[::1]/"), "/local": redireciona("http://[fe80::1]/")}
        for caminho in casos:
            with self.subTest(caminho):
                self.assertRegex(self.motivo(f"http://a.teste{caminho}", casos),
                                 "não público|não resolve")
                self.assertNotIn("/segredo", [p for _, p, _ in self.servidor.pedidos])

    def test_nome_que_resolve_para_um_ip_privado_entre_publicos(self):
        infos = [(2, 1, 6, "", ("93.184.216.34", 80)), (2, 1, 6, "", ("192.168.1.2", 80))]
        with mock.patch.object(socket, "getaddrinfo", return_value=infos), \
                mock.patch.object(socket, "create_connection") as conectar:
            with self.assertRaises(BUSCA.Recusa):
                BUSCA.conecta_publico(("misto.example", 80), 1)
        conectar.assert_not_called()

    def test_conecta_no_ip_que_conferiu(self):
        infos = [(2, 1, 6, "", ("93.184.216.34", 443))]
        with mock.patch.object(socket, "getaddrinfo", return_value=infos), \
                mock.patch.object(socket, "create_connection") as conectar:
            BUSCA.conecta_publico(("pagina.example", 443), 1)
        conectar.assert_called_once_with(("93.184.216.34", 443), 1)

    def test_esquema_e_usuario_recusados(self):
        casos = {"/arquivo": redireciona("file:///etc/passwd"),
                 "/ftp": redireciona("ftp://a.teste/x")}
        for caminho in casos:
            with self.subTest(caminho):
                self.assertIn("esquema recusado", self.motivo(f"http://a.teste{caminho}", casos))
        self.assertIn("usuário", self.motivo("http://eu:senha@b.teste/x"))

    def test_muitos_redirects(self):
        self.assertIn("redirects", self.motivo(
            "http://a.teste/laco", {"/laco": redireciona("/laco")}))

    def test_robots_bloqueia_antes_de_pedir_a_pagina(self):
        rotas = {("b.teste", "/robots.txt"): pagina("User-agent: *\nDisallow: /", "text/plain"),
                 "/pula": redireciona("http://b.teste/privada")}
        for url in ("http://b.teste/privada", "http://a.teste/pula"):
            with self.subTest(url):
                self.assertIn(f"{url} : robots", self.motivo(url, rotas))
                self.assertNotIn(("b.teste", "/privada", "agy-busca"), self.servidor.pedidos)

    def test_robots_403_e_503_bloqueiam(self):
        for status in (403, 503):
            with self.subTest(status):
                self.assertIn("robots", self.motivo(
                    "http://b.teste/p", {("b.teste", "/robots.txt"): pagina("", status=status)}))

    def test_regras_do_robots(self):
        texto = ("User-agent: outro\nDisallow: /\n\nUser-agent: *\nDisallow: /a\n"
                 "Allow: /a/pode\nDisallow: /*.pdf$\n# comentário\nDisallow:\n")
        regras = BUSCA.regras_do_robots(texto)
        for caminho, permite in (("/", True), ("/a/x", False), ("/a/pode/1", True),
                                 ("/x/y.pdf", False), ("/x/y.pdf?z=1", True), ("/b", True)):
            with self.subTest(caminho):
                self.assertEqual(BUSCA.robots_permite(regras, "http://h" + caminho), permite)
        proprio = "User-agent: *\nDisallow: /\n\nUser-agent: agy-busca\nAllow: /\n"
        self.assertTrue(BUSCA.robots_permite(BUSCA.regras_do_robots(proprio), "http://h/x"))

    def test_403_vazia_tipo_e_tamanho(self):
        casos = {
            "HTTP 403": pagina("não", status=403),
            "vazia": pagina("<html><body><div id=app></div><script>x()</script></body></html>"),
            "tipo não suportado": pagina(b"\x00" * 1000, "application/octet-stream"),
            "passa de 5 MB": pagina("x" * 5_000_001, "text/plain"),
        }
        for motivo, rota in casos.items():
            with self.subTest(motivo):
                self.assertIn(motivo, self.motivo("http://a.teste/ruim", {"/ruim": rota}))

    def test_pagina_lenta_passa_do_tempo(self):
        def lenta(endereco, timeout=None, origem=None):
            if endereco[0] == "lenta.teste":
                escuta = socket.socket()
                escuta.bind(("127.0.0.1", 0))
                escuta.listen()
                self.addCleanup(escuta.close)
                return socket.create_connection(escuta.getsockname(), timeout)
            return Base.conecta(self, endereco, timeout, origem)

        self.conecta = lenta
        inicio = time.monotonic()
        with mock.patch.object(BUSCA, "PRAZO_PAGINA", 1):
            self.assertIn("tempo limite", self.motivo("http://lenta.teste/x"))
        self.assertLess(time.monotonic() - inicio, 10)

    def test_pdf_e_gzip(self):
        self.servidor.rotas["/doc"] = pagina(b"%PDF-1.4 dados", "application/pdf")
        self.servidor.rotas["/z"] = pagina(gzip.compress(HTML.encode()), **{"Content-Encoding": "gzip"})
        rc, _, err = self.rodar(urls=["http://a.teste/doc", "http://a.teste/z"])
        self.assertEqual(rc, 0, err)
        arquivos = self.paginas_entregues()
        self.assertEqual(sorted(arquivos), ["0.txt", "1.txt"])
        self.assertIn("tirado do PDF", arquivos["0.txt"])
        self.assertIn(FRASE, arquivos["1.txt"])

    def test_pdf_sem_pdftotext(self):
        with mock.patch.object(BUSCA.shutil, "which",
                               lambda n: None if n == "pdftotext" else str(self.fakebin / n)):
            self.assertIn("não há pdftotext", self.motivo(
                "http://a.teste/doc", {"/doc": pagina(b"%PDF-1.4", "application/pdf")}))

    def test_sem_porta_dos_fundos_na_linha_de_comando(self):
        """O script de verdade, como processo, não busca no loopback."""
        passos = {"usage": cota(), "busca": sucesso(f"http://127.0.0.1:{self.porta}/p")}
        r = subprocess.run(
            [sys.executable, "-I", str(SCRIPT), "x"], capture_output=True, text=True,
            env={"PATH": f"{self.fakebin}:/usr/bin:/bin", "LOG_DIR": str(self.log),
                 "FAKE_AGY": json.dumps(passos), "HOME": str(self.tmp),
                 "http_proxy": f"http://127.0.0.1:{self.porta}"})
        self.assertEqual(r.returncode, BUSCA.USE_O_CLAUDE, r.stderr)
        self.assertIn("não público", r.stdout)
        self.assertEqual(self.servidor.pedidos, [])


class Urls(unittest.TestCase):
    def test_extrai_da_resposta_sem_repetir_e_ate_oito(self):
        texto = ("URLS:\n- [http://a.example/x](http://a.example/x).\n"
                 "- https://pt.wikipedia.org/wiki/Python_(linguagem)\n(ver http://b.example/y),")
        self.assertEqual(BUSCA.urls_da_resposta(texto), [
            "http://a.example/x", "https://pt.wikipedia.org/wiki/Python_(linguagem)",
            "http://b.example/y"])
        muitas = " ".join(f"http://c.example/{n}" for n in range(12))
        self.assertEqual(len(BUSCA.urls_da_resposta(muitas)), 8)


class Citacoes(Base):
    def linhas(self, *achados):
        rc, out, err = self.rodar(ler=leitura(*achados))
        self.assertEqual(rc, 0, err)
        return [linha for linha in out.splitlines() if linha.startswith("- ")][:len(achados)], out

    def test_citacao_falsa_e_url_errada_marcadas(self):
        (falsa, outra, vazia), out = self.linhas(
            achado("o botão destrutivo é sempre azul"),
            achado(FRASE, url="http://inventada.teste/p"),
            achado(""))
        self.assertIn("[CITAÇÃO NÃO CONFERE]", falsa)
        self.assertIn("[URL NÃO ESTÁ ENTRE AS PÁGINAS LIDAS]", outra)
        self.assertIn("[CITAÇÃO NÃO CONFERE]", vazia)
        self.assertIn("Citações conferidas: 0 de 3", out)

    def test_aspas_caixa_pontuacao_espaco_e_reticencias(self):
        linhas, out = self.linhas(
            achado(FRASE),
            achado("o botão “excluir”  usa\no estilo destrutivo"),
            achado("O botão [...] em vermelho"),
            achado("O botão ... estilo destrutivo", url="http://a.teste/p/"))
        self.assertIn("Citações conferidas: 4 de 4", out)

    def test_reticencias_fora_de_ordem_e_pedaco_de_palavra_nao_batem(self):
        _, out = self.linhas(achado("em vermelho ... O botão Excluir"), achado("botão Exclu"))
        self.assertIn("Citações conferidas: 0 de 2", out)


class Hook(unittest.TestCase):
    def hook(self, comando):
        evento = {"tool_name": "Bash", "tool_input": {"command": comando}}
        return subprocess.run([sys.executable, "-I", str(SCRIPT), "--valida-hook"],
                              input=json.dumps(evento), capture_output=True, text=True)

    def test_libera_a_chamada_simples(self):
        for cmd in ('agy-busca "quanto custa abrir conta? (B2; 2026)"',
                    "agy-busca --timeout 2m 'o que é | isso'"):
            with self.subTest(cmd):
                r = self.hook(cmd)
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_bloqueia_o_resto(self):
        for cmd in ("ls", "agy-midia a.mp3 x", "agy-busca x; ls", "agy-busca x && ls",
                    "agy-busca x | sh", "agy-busca x > ~/o", 'agy-busca "$HOME"', "agy-busca `id`",
                    "agy-busca x\nls", "./agy-busca x", "agy-busca --valida-hook", "agy-busca2 x"):
            with self.subTest(cmd):
                r = self.hook(cmd)
                self.assertEqual(r.returncode, 2, f"{cmd!r} passou")
                self.assertIn('Forma aceita: agy-busca [--timeout 90s] "<pergunta>"', r.stderr)

    def test_help_documenta_o_codigo_de_volta(self):
        r = subprocess.run([sys.executable, "-I", str(SCRIPT), "--help"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        self.assertIn("3  use a busca do Claude", r.stdout)


if __name__ == "__main__":
    unittest.main()
