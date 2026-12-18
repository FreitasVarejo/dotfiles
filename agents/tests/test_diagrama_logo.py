"""Aceite do selo de logo no gerador da skill diagrama-de-arquitetura (task `logos-nos-documentos`): `logo=` numa
peça ou fronteira põe o arquivo do cache num selo no canto da forma; sem o arquivo, a peça sai igual à de quem não
passou `logo=`, com o aviso na saída de erro. O gerador só lê o cache: nunca vai à rede.

Nos testes do selo o cache é montado à mão numa pasta temporária (o arquivo e a ficha, no formato da spec) e
`d.logos_dir` aponta para ela: não dependem do comando. Um teste a mais faz o caminho inteiro (o comando enche o
cache e o gerador acha o arquivo pelo mesmo texto de pedido). Os que rodam o CLI do Excalidraw (`check` e
`render`) pulam, com a razão, quando falta o binário ou o navegador."""

import base64
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures" / "logo"))
import apoio_logo as A  # noqa: E402


def carregar(nome):
    spec = importlib.util.spec_from_file_location(nome, A.GERADOR)
    m = importlib.util.module_from_spec(spec)
    sys.modules[nome] = m
    spec.loader.exec_module(m)
    return m


rf = carregar("gerador_diagrama_logo")

SVG_QUADRADO = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10" width="10" height="10">'
                '<circle cx="5" cy="5" r="5" fill="#ff0000"/></svg>').encode()
SVG_LARGO = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 10" width="20" height="10">'
             '<rect x="0" y="0" width="20" height="10" fill="#ff0000"/></svg>').encode()
PNG_ALTO = A.png(1, 2, (0, 255, 0, 255))
PNG_VERDE = A.png(2, 2, (0, 255, 0, 255))
ICO_AZUL = A.ico(A.png(2, 2, (0, 0, 255, 255)))
PLACA, FOLGA, DENTRO = 32, 4, 8


def guardar(pasta, chave, dados, ext="svg", mime="image/svg+xml", variante="cor", pedido=None, arquivo=None):
    """Põe no cache (à mão, no formato da spec) o arquivo `<variante>/<chave>.<ext>` e a ficha ao lado dele."""
    d = Path(pasta) / variante
    d.mkdir(parents=True, exist_ok=True)
    nome = arquivo or f"{chave}.{ext}"
    if arquivo is None:
        (d / nome).write_bytes(dados)
    ficha = {
        "pedido": pedido or chave, "chave": chave, "variante": variante, "fonte": "gilbarbara",
        "versao": A.COMMIT_GIL, "titulo": pedido or chave, "slug": chave,
        "url": f"https://cdn.jsdelivr.net/{A.GIL}/logos/{chave}.{ext}", "licenca": "CC0-1.0", "aviso": A.AVISO,
        "data": "2026-12-13", "sha256": hashlib.sha256(dados).hexdigest(), "mime": mime, "arquivo": nome,
        "limpeza": [],
    }
    (d / f"{chave}.json").write_text(json.dumps(ficha, ensure_ascii=False), encoding="utf-8")


def geometria(els, fora=()):
    ids = {e["id"] for e in fora}
    return sorted((e["type"], round(e["x"], 1), round(e["y"], 1), round(e["width"], 1), round(e["height"], 1),
                   e.get("text") or "") for e in els if e["id"] not in ids)


def placas(d):
    return [e for e in d.els if e["type"] == "rectangle" and abs(e["width"] - PLACA) < 0.01
            and abs(e["height"] - PLACA) < 0.01 and str(e["backgroundColor"]).lower() == "#ffffff"]


def imagens(d):
    return [e for e in d.els if e["type"] == "image"]


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name)
        self.logos = self.tmp / "logos"
        self.logos.mkdir()

    @contextlib.contextmanager
    def aceita_logo(self):
        try:
            yield
        except TypeError as e:
            if "logo" in str(e):
                self.fail(f"o gerador não aceita logo=: {e}")
            raise

    def construir(self, logos, variante=None, forma=None, fronteira=None, legenda=False, pasta="padrao"):
        """Uma peça por item de `logos` (o `logo=` dela; None é sem logo), na raia 1. `fronteira`: None (sem),
        "sem" (fronteira sem logo) ou o logo= dela. Devolve (d, pecas, fronteira, stderr)."""
        forma = forma or rf.servico
        d = rf.Doc()
        if pasta == "padrao":
            d.logos_dir = self.logos
        elif pasta is not None:
            d.logos_dir = pasta
        if variante is not None:
            d.logos = variante
        g = rf.Grade(d)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.aceita_logo():
            pecas = [g.peca(forma, 1, i + 1, rotulo=f"P{i + 1}", **({"logo": lg} if lg is not None else {}))
                     for i, lg in enumerate(logos)]
            f = None
            if fronteira is not None:
                f = g.fronteira(rf.host, pecas, "pi01", **({} if fronteira == "sem" else {"logo": fronteira}))
            if legenda:
                g.legenda()
            g.montar()
        return d, pecas, f, err.getvalue()

    def salvar(self, d, nome="cena.excalidraw"):
        caminho = self.tmp / nome
        rf.salvar_cena(d, caminho)
        return caminho, json.loads(caminho.read_text(encoding="utf-8"))

    def um_selo(self, d):
        ps, ims = placas(d), imagens(d)
        self.assertEqual(len(ps), 1, "uma placa branca de 32 por 32")
        self.assertEqual(len(ims), 1, "uma imagem")
        return ps[0], ims[0]

    def sem_selo(self, d):
        self.assertEqual(placas(d), [])
        self.assertEqual(imagens(d), [])


class SeloComArquivo(Base):
    def test_placa_no_canto_de_cima_a_direita(self):
        guardar(self.logos, "docker", SVG_QUADRADO)
        d, (p,), _, _ = self.construir(["Docker"], forma=rf.componente)
        placa, img = self.um_selo(d)
        x, y, w, h = p.caixa
        self.assertAlmostEqual(placa["x"] + PLACA / 2, x + w - DENTRO, delta=0.5)
        self.assertAlmostEqual(placa["y"] + PLACA / 2, y + DENTRO, delta=0.5)
        self.assertEqual(str(placa["strokeColor"]).lower(), "#1e1e1e")
        self.assertEqual(placa["strokeWidth"], 1)
        self.assertIsNotNone(placa["roundness"], "cantos arredondados")
        self.assertEqual(placa["roughness"], 0, "sem traço à mão")
        self.assertAlmostEqual(img["x"], placa["x"] + FOLGA, delta=0.5)
        self.assertAlmostEqual(img["y"], placa["y"] + FOLGA, delta=0.5)
        self.assertAlmostEqual(img["width"], PLACA - 2 * FOLGA, delta=0.5)
        self.assertAlmostEqual(img["height"], PLACA - 2 * FOLGA, delta=0.5)

    def test_proporcao_mantida_e_centrada(self):
        guardar(self.logos, "largo", SVG_LARGO)
        guardar(self.logos, "alto", PNG_ALTO, ext="png", mime="image/png")
        for logo, (w, h) in (("largo", (24, 12)), ("alto", (12, 24))):
            with self.subTest(logo=logo):
                d, _, _, _ = self.construir([logo], forma=rf.componente)
                placa, img = self.um_selo(d)
                self.assertAlmostEqual(img["width"], w, delta=0.5)
                self.assertAlmostEqual(img["height"], h, delta=0.5)
                self.assertAlmostEqual(img["x"] + img["width"] / 2, placa["x"] + PLACA / 2, delta=0.5)
                self.assertAlmostEqual(img["y"] + img["height"] / 2, placa["y"] + PLACA / 2, delta=0.5)

    def test_forma_rotulo_e_legenda_nao_mudam(self):
        guardar(self.logos, "docker", SVG_QUADRADO)
        com, (p1,), _, _ = self.construir(["Docker"], legenda=True)
        sem, (p0,), _, _ = self.construir([None], legenda=True)
        self.assertEqual(p1.caixa, p0.caixa)
        placa, img = self.um_selo(com)
        self.assertEqual(geometria(com.els, fora=(placa, img)), geometria(sem.els),
                         "fora o selo, a cena é a mesma: a forma, o rótulo e a legenda (sem item de logo)")
        self.assertEqual(com.usados, sem.usados, "o selo não conta como tipo usado")

    def test_selo_no_grupo_da_peca_e_acima_dela(self):
        guardar(self.logos, "docker", SVG_QUADRADO)
        d, (p,), _, _ = self.construir(["Docker"])
        placa, img = self.um_selo(d)
        self.assertTrue(p.el["groupIds"], "a peça tem grupo")
        externo = p.el["groupIds"][-1]
        self.assertIn(externo, placa["groupIds"])
        self.assertIn(externo, img["groupIds"])
        indice = {e["id"]: i for i, e in enumerate(d.els)}
        da_peca = [e for e in d.els if externo in e["groupIds"] and e["id"] not in (placa["id"], img["id"])]
        self.assertGreater(indice[placa["id"]], max(indice[e["id"]] for e in da_peca))
        self.assertGreater(indice[img["id"]], indice[placa["id"]])

    def test_image_com_fileId_sha1_e_files_na_cena(self):
        guardar(self.logos, "docker", SVG_QUADRADO)
        d, _, _, _ = self.construir(["Docker"])
        _, img = self.um_selo(d)
        sha1 = hashlib.sha1(SVG_QUADRADO).hexdigest()
        self.assertEqual(img["fileId"], sha1)
        _, cena = self.salvar(d)
        self.assertEqual(list(cena["files"]), [sha1])
        f = cena["files"][sha1]
        self.assertEqual(f["id"], sha1)
        self.assertEqual(f["mimeType"], "image/svg+xml")
        prefixo = "data:image/svg+xml;base64,"
        self.assertTrue(f["dataURL"].startswith(prefixo))
        self.assertEqual(base64.b64decode(f["dataURL"][len(prefixo):]), SVG_QUADRADO)
        for k in ("created", "lastRetrieved"):
            self.assertIsInstance(f[k], (int, float))

    def test_mesmo_logo_em_duas_pecas_usa_uma_entrada_de_files(self):
        guardar(self.logos, "docker", SVG_QUADRADO)
        d, _, _, _ = self.construir(["Docker", "Docker"])
        ims = imagens(d)
        self.assertEqual(len(ims), 2)
        self.assertEqual(len({i["fileId"] for i in ims}), 1)
        _, cena = self.salvar(d)
        self.assertEqual(len(cena["files"]), 1)

    def test_fronteira_com_logo(self):
        guardar(self.logos, "raspberrypi", PNG_VERDE, ext="png", mime="image/png")
        d, _, f, _ = self.construir([None], fronteira="Raspberry Pi")
        placa, img = self.um_selo(d)
        x, y, w, h = f.rect
        self.assertAlmostEqual(placa["x"] + PLACA / 2, x + w - DENTRO, delta=0.5)
        self.assertAlmostEqual(placa["y"] + PLACA / 2, y + DENTRO, delta=0.5)
        indice = {e["id"]: i for i, e in enumerate(d.els)}
        self.assertGreater(indice[placa["id"]], indice[f.el["id"]])
        _, cena = self.salvar(d)
        self.assertEqual(cena["files"][img["fileId"]]["mimeType"], "image/png")

    def test_chave_do_pedido_como_no_comando(self):
        casos = [("C#", "csharp"), (".NET", "dotnet"), ("Node.js", "nodedotjs"), ("C++", "cplusplus"),
                 ("Raspberry Pi", "raspberrypi"), ("AT&T", "atandt"), ("Café", "cafe"), ("grafana.com", "grafanadotcom"),
                 ("https://grafana.com/painel", "grafanadotcom")]
        for i, (_, chave) in enumerate(casos):
            guardar(self.logos, chave, A.png(2, 2, (i, 0, 0, 255)), ext="png", mime="image/png")
        d, _, _, err = self.construir([pedido for pedido, _ in casos])
        self.assertEqual(d.logos_faltando, [], err)
        self.assertEqual(len(imagens(d)), len(casos))


class SemArquivo(Base):
    def aviso(self, pedido, variante):
        return f'logo: "{pedido}" não está no cache ({variante}); rode: logo "{pedido}" --variante {variante}'

    def test_logos_faltando_comeca_vazia(self):
        self.assertEqual(getattr(rf.Doc(), "logos_faltando", None), [])

    def test_sem_cache_a_peca_sai_igual_e_avisa(self):
        com, _, _, err = self.construir(["Docker"])
        sem, _, _, _ = self.construir([None])
        self.sem_selo(com)
        self.assertEqual(geometria(com.els), geometria(sem.els))
        self.assertIn(self.aviso("Docker", "cor"), err.splitlines())
        self.assertEqual(com.logos_faltando, ["Docker"])
        _, cena = self.salvar(com)
        self.assertEqual(cena["files"], {})

    def test_mono_le_a_pasta_mono(self):
        guardar(self.logos, "docker", SVG_QUADRADO)
        d, _, _, err = self.construir(["Docker"], variante="mono")
        self.sem_selo(d)
        self.assertIn(self.aviso("Docker", "mono"), err.splitlines())
        mono = SVG_QUADRADO.replace(b"#ff0000", b"#1e1e1e")
        guardar(self.logos, "docker", mono, variante="mono")
        d, _, _, _ = self.construir(["Docker"], variante="mono")
        _, img = self.um_selo(d)
        self.assertEqual(img["fileId"], hashlib.sha1(mono).hexdigest())

    def test_nunca_usa_outro_arquivo(self):
        guardar(self.logos, "docker", SVG_QUADRADO)
        d, _, _, err = self.construir(["Docker Compose", "Dock"])
        self.sem_selo(d)
        self.assertEqual(sorted(d.logos_faltando), ["Dock", "Docker Compose"])
        self.assertIn(self.aviso("Docker Compose", "cor"), err.splitlines())

    def test_ficha_sem_o_arquivo_ao_lado(self):
        guardar(self.logos, "docker", SVG_QUADRADO)
        (self.logos / "cor" / "docker.svg").unlink()
        d, _, _, err = self.construir(["Docker"])
        self.sem_selo(d)
        self.assertIn(self.aviso("Docker", "cor"), err.splitlines())

    def test_arquivo_da_ficha_com_pasta_nao_vale(self):
        for arquivo in ("../fora.svg", "sub/docker.svg"):
            with self.subTest(arquivo=arquivo):
                destino = (self.logos / "cor" / arquivo).resolve()
                destino.parent.mkdir(parents=True, exist_ok=True)
                destino.write_bytes(SVG_QUADRADO)
                guardar(self.logos, "docker", SVG_QUADRADO, arquivo=arquivo)
                try:
                    d, _, _, _ = self.construir(["Docker"])
                except ValueError:
                    continue
                self.sem_selo(d)


class Variante(Base):
    def test_cor_e_o_padrao(self):
        guardar(self.logos, "docker", SVG_QUADRADO)
        d, _, _, _ = self.construir(["Docker"])
        self.um_selo(d)

    def test_outro_valor_e_value_error_na_peca_com_logo(self):
        guardar(self.logos, "docker", SVG_QUADRADO)
        d, _, _, _ = self.construir([None], variante="roxo")   # sem logo=, não há erro
        self.sem_selo(d)
        with self.assertRaises(ValueError):
            self.construir(["Docker"], variante="roxo")


class PastaPadrao(Base):
    def gerador_com_ambiente(self, definir, remover=()):
        """Carrega o gerador de novo, com o ambiente trocado, e monta uma peça com logo= sem `d.logos_dir`."""
        with mock.patch.dict(os.environ, definir):
            for k in remover:
                os.environ.pop(k, None)
            m = carregar("gerador_diagrama_logo_ambiente")
            d = m.Doc()
            g = m.Grade(d)
            with self.aceita_logo():
                g.peca(m.servico, 1, 1, rotulo="API", logo="Docker")
                g.montar()
        return d

    def test_sem_logos_dir_usa_XDG_DATA_HOME(self):
        guardar(self.tmp / "xdg" / "logos", "docker", SVG_QUADRADO)
        d = self.gerador_com_ambiente({"XDG_DATA_HOME": str(self.tmp / "xdg")})
        self.um_selo(d)

    def test_sem_XDG_DATA_HOME_usa_home_local_share(self):
        guardar(self.tmp / "casa" / ".local" / "share" / "logos", "docker", SVG_QUADRADO)
        d = self.gerador_com_ambiente({"HOME": str(self.tmp / "casa")}, remover=("XDG_DATA_HOME",))
        self.um_selo(d)


class NuncaVaiARede(Base):
    def test_montar_nao_abre_conexao(self):
        srv = A.Servidor(A.rotas_do_espelho())
        self.addCleanup(srv.parar)
        guardar(self.logos, "docker", SVG_QUADRADO)
        tentativas = []
        conectar = socket.socket.connect

        def anotar(sock, endereco, *a):
            tentativas.append(endereco)
            return conectar(sock, endereco, *a)

        with mock.patch.dict(os.environ, {"LOGO_ESPELHO": srv.url + "/"}), \
                mock.patch.object(socket.socket, "connect", anotar), \
                mock.patch.object(socket, "create_connection", side_effect=lambda *a, **k: tentativas.append(a)):
            d, _, _, _ = self.construir(["Docker", "Kubernetes", "C#"], fronteira="Docker")
        self.assertEqual(tentativas, [])
        self.assertEqual(srv.recebidas, [])
        self.assertEqual(sorted(d.logos_faltando), ["C#", "Kubernetes"])



class Documentacao(unittest.TestCase):
    PASTA = A.GERADOR.parent

    def test_leiame_tem_a_referencia_do_logo(self):
        self.assertIn("logo=", (self.PASTA / "LEIAME.md").read_text(encoding="utf-8"))

    def test_skill_aponta_para_a_skill_logos(self):
        self.assertRegex((self.PASTA / "SKILL.md").read_text(encoding="utf-8"), r"\blogos\b")

CLI = A.excalidraw_cli()
NAVEGADOR = A.navegador()
SEM_EXCALIDRAW = ("CLI do excalidraw (PATH ou ~/.nvm/versions/node/*/bin) ou navegador (EXCALIDRAW_BROWSER_PATH ou "
                  "~/.cache/ms-playwright/chromium_headless_shell-*) não encontrado")


@unittest.skipUnless(CLI and NAVEGADOR, SEM_EXCALIDRAW)
class NoExcalidraw(Base):
    def cenas(self):
        guardar(self.logos, "vermelho", SVG_QUADRADO)
        guardar(self.logos, "verde", PNG_VERDE, ext="png", mime="image/png")
        guardar(self.logos, "azul", ICO_AZUL, ext="ico", mime="image/x-icon")
        com, _, _, _ = self.construir(["vermelho", "verde", None], fronteira="azul", legenda=True)
        sem, _, _, _ = self.construir([None, None, None], fronteira="sem", legenda=True)
        self.assertEqual(len(imagens(com)), 3)
        return self.salvar(com, "com.excalidraw")[0], self.salvar(sem, "sem.excalidraw")[0]

    def test_check_sem_erro_e_sem_tipo_novo(self):
        com, sem = self.cenas()
        r_com, r_sem = A.rodar_excalidraw("check", str(com)), A.rodar_excalidraw("check", str(sem))
        i_com = json.loads(r_com.stdout)["issues"]
        i_sem = json.loads(r_sem.stdout)["issues"]
        self.assertEqual([i for i in i_com if i.get("severity") == "error"], [])
        self.assertEqual(r_com.returncode, 0, r_com.stdout + r_com.stderr)
        self.assertLessEqual({i["type"] for i in i_com}, {i["type"] for i in i_sem},
                             "a cena com selos não pode ter tipo de issue que a sem selos não tem")

    def test_render_mostra_as_imagens(self):
        com, sem = self.cenas()
        contagens = {}
        for nome, cena in (("com", com), ("sem", sem)):
            png = self.tmp / f"{nome}.png"
            r = A.rodar_excalidraw("render", str(cena), "--out", str(png), "--scale", "2")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            _, _, px = A.ler_png(png.read_bytes())
            contagens[nome] = {c: A.contar_cor(px, rgb) for c, rgb in
                               (("svg", (255, 0, 0)), ("png", (0, 255, 0)), ("ico", (0, 0, 255)))}
        for c in ("svg", "png", "ico"):
            with self.subTest(formato=c):
                self.assertEqual(contagens["sem"][c], 0)
                self.assertGreater(contagens["com"][c], 50, f"a imagem {c} não apareceu no PNG")


class CaminhoInteiro(Base):
    """O comando enche o cache e o gerador acha o arquivo pelo mesmo texto de pedido: os dois calculam a mesma
    chave."""

    PEDIDOS = ["C#", ".NET", "Node.js", "grafana.localhost", "Rubi Puro"]

    def encher(self):
        self.p = A.Pastas()
        self.addCleanup(self.p.limpar)
        esp = A.Servidor(A.rotas_do_espelho())
        self.addCleanup(esp.parar)
        for pedido, variante in [(p, "cor") for p in self.PEDIDOS] + [("Docker", "mono")]:
            r = A.rodar(pedido, "--variante", variante, xdg=self.p.xdg, espelho=esp.url)
            self.assertEqual(r.returncode, 0, f"logo {pedido}: {r.stderr}")
        return self.p.cache

    def test_o_gerador_acha_o_que_o_comando_guardou(self):
        cache = self.encher()
        d, _, _, err = self.construir(self.PEDIDOS, pasta=cache)
        self.assertEqual(d.logos_faltando, [], err)
        self.assertEqual(len(imagens(d)), len(self.PEDIDOS))
        d, _, _, err = self.construir(["Docker"], variante="mono", pasta=cache)
        self.assertEqual(d.logos_faltando, [], err)
        _, img = self.um_selo(d)
        self.assertEqual(img["fileId"], hashlib.sha1((cache / "mono" / "docker.svg").read_bytes()).hexdigest())

    @unittest.skipUnless(CLI and NAVEGADOR, SEM_EXCALIDRAW)
    def test_svg_do_simple_icons_aparece_no_render(self):
        cache = self.encher()
        d, _, _, err = self.construir(["Rubi Puro"], pasta=cache)
        self.assertEqual(d.logos_faltando, [], err)
        cena, _ = self.salvar(d)
        png = self.tmp / "rubi.png"
        r = A.rodar_excalidraw("render", str(cena), "--out", str(png), "--scale", "2")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        _, _, px = A.ler_png(png.read_bytes())
        self.assertGreater(A.contar_cor(px, (255, 0, 0)), 50,
                           "o SVG tingido some do PNG: a raiz ficou sem width e height?")


if __name__ == "__main__":
    unittest.main()
