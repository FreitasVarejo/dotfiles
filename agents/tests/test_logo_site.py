"""Aceite do pedido por site do comando `logo` (task `logos-nos-documentos`): o casamento por nome antes do site,
o host contra o `url` das entradas do `gilbarbara` e o favicon lido do próprio site (a ordem de tentativa, o
`<base href>`, o manifest, o reconhecimento pelos primeiros bytes, o candidato que falha, o redirecionamento, os
códigos 1 e 3, a ficha e a privacidade: nenhum serviço de terceiros recebe o domínio).

Dois servidores de teste: o espelho das fontes (LOGO_ESPELHO) e o site, que serve as páginas de
agents/tests/fixtures/logo/sites/ e as imagens geradas em bytes por cada teste. Cada caso é pedido pela URL
inteira. Os hosts com forma de nome de host terminam em `.localhost`, que resolve para a própria máquina."""

import base64
import hashlib
import json
import re
import sys
import unittest
import urllib.parse
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures" / "logo"))
import apoio_logo as A  # noqa: E402

VERMELHO = A.png(2, 2, (255, 0, 0, 255))
VERDE = A.png(2, 2, (0, 255, 0, 255))
AZUL = A.png(2, 2, (0, 0, 255, 255))
AMARELO = A.png(3, 3, (255, 255, 0, 255))
SVG_BOM = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
           '<circle cx="16" cy="16" r="12" fill="#00aa00"/></svg>').encode()
MIME_ICO = {"image/x-icon", "image/vnd.microsoft.icon"}


class Base(unittest.TestCase):
    def setUp(self):
        self.p = A.Pastas()
        self.addCleanup(self.p.limpar)
        self.esp = A.Servidor(A.rotas_do_espelho())
        self.addCleanup(self.esp.parar)
        self.site = A.Servidor(pasta=A.SITES)
        self.addCleanup(self.site.parar)

    def servir(self, **rotas):
        """`servir(caminho=bytes)`: o nome do argumento é o caminho, com `__` no lugar de `/` e `_png`, `_svg` e
        `_ico` no fim no lugar de `.png`, `.svg` e `.ico` (`tamanhos__i96_png` é `/tamanhos/i96.png`)."""
        for nome, corpo in rotas.items():
            caminho = "/" + re.sub(r"_(png|svg|ico)$", r".\1", nome).replace("__", "/")
            self.site.rotas[caminho] = corpo if isinstance(corpo, tuple) else A.rota(corpo)

    def pagina(self, caso):
        return f"{self.site.url}/{caso}/"

    def logo(self, *args, pastas=None):
        return A.rodar(*args, xdg=(pastas or self.p).xdg, espelho=self.esp.url)

    def achar(self, *args, pastas=None):
        pastas = pastas or self.p
        r = self.logo(*args, pastas=pastas)
        self.assertEqual(r.returncode, 0, f"logo {args}: {r.stderr}")
        caminho = Path(r.stdout.strip())
        self.assertTrue(caminho.is_file(), caminho)
        self.assertEqual(caminho.parent.parent, pastas.cache)
        return caminho, json.loads(caminho.with_suffix(".json").read_text(encoding="utf-8"))

    def escolhido(self, caso, caminho_esperado, **kw):
        _, f = self.achar(self.pagina(caso), **kw)
        self.assertEqual(f["fonte"], "site")
        self.assertEqual(urllib.parse.unquote(f["url"]), self.site.url + caminho_esperado)
        return f

    def nao_achar(self, *args, codigo=1):
        r = self.logo(*args)
        self.assertEqual(r.returncode, codigo, f"logo {args}: {r.stdout!r} {r.stderr!r}")
        self.assertEqual(r.stdout, "")
        self.assertTrue(r.stderr.strip())
        self.assertEqual([a for a in A.arquivos_do_cache(self.p.cache) if not a.startswith("indices/")], [],
                         "'não achei' não é guardado")
        return r


class OrdemDeTentativa(Base):
    def test_1_icone_svg_pelo_type(self):
        self.servir(svg__i96_png=VERMELHO, svg__apple_png=VERDE, svg__semtam_png=AZUL,
                    svg__vetor=A.rota(SVG_BOM, "image/svg+xml"))
        f = self.escolhido("svg", "/svg/vetor")
        self.assertEqual(f["mime"], "image/svg+xml")
        self.assertTrue(f["arquivo"].endswith(".svg"))

    def test_1_icone_svg_pelo_caminho(self):
        self.servir(**{"svg-caminho__i96.png": VERMELHO, "svg-caminho__logo.svg": SVG_BOM,
                       "svg-caminho__semtam.png": AZUL})
        self.escolhido("svg-caminho", "/svg-caminho/logo.svg")

    def test_2_a_menor_com_64_ou_mais(self):
        self.servir(tamanhos__i32_png=VERMELHO, tamanhos__i192_png=VERDE, tamanhos__i96_png=AZUL,
                    tamanhos__apple152_png=AMARELO, tamanhos__semtam_png=VERMELHO)
        self.escolhido("tamanhos", "/tamanhos/i96.png")

    def test_2_sem_nenhuma_de_64_a_maior(self):
        self.servir(pequenos__i16_png=VERMELHO, pequenos__i32_png=VERDE, pequenos__i24_png=AZUL,
                    pequenos__semtam_png=AMARELO)
        self.escolhido("pequenos", "/pequenos/i32.png")

    def test_2_apple_touch_icon_sem_sizes_conta_180(self):
        self.servir(apple__i256_png=VERMELHO, apple__apple_png=VERDE, apple__i48_png=AZUL)
        self.escolhido("apple", "/apple/apple.png")

    def test_2_apple_touch_icon_precomposed_entra(self):
        self.servir(precomposto__i512_png=VERMELHO, precomposto__pre120_png=VERDE)
        self.escolhido("precomposto", "/precomposto/pre120.png")

    def test_3_sem_tamanho_do_ultimo_para_o_primeiro(self):
        self.servir(**{"sem-tamanho__primeiro.png": VERMELHO, "sem-tamanho__ultimo.png": VERDE})
        self.escolhido("sem-tamanho", "/sem-tamanho/ultimo.png")   # o último é rel="SHORTCUT ICON"

    def test_3_o_que_falha_da_lugar_ao_seguinte(self):
        self.servir(**{"sem-tamanho-falha__primeiro.png": VERMELHO,
                       "sem-tamanho-falha__ultimo.png": A.rota(b"erro", "text/plain", status=500)})
        self.escolhido("sem-tamanho-falha", "/sem-tamanho-falha/primeiro.png")

    def test_4_favicon_ico_na_origem(self):
        self.servir(favicon_ico=A.ico(AZUL))
        f = self.escolhido("sem-link", "/favicon.ico")
        self.assertIn(f["mime"], MIME_ICO)
        self.assertTrue(f["arquivo"].endswith(".ico"))

    def test_4_depois_que_todos_falham(self):
        self.servir(**{"tudo-falha__vetor.svg": A.rota(b"<html><body>nao e svg</body></html>", "image/svg+xml"),
                       "tudo-falha__semtam.png": A.rota(b"nada disso", "image/png"),
                       "favicon.ico": A.ico(AZUL)})
        self.escolhido("tudo-falha", "/favicon.ico")
        caminhos = self.site.caminhos()
        for tentado in ("/tudo-falha/vetor.svg", "/tudo-falha/i96.png", "/tudo-falha/semtam.png"):
            self.assertIn(tentado, caminhos)


class ResolucaoDosEnderecos(Base):
    def test_base_href(self):
        self.servir(estaticos__b_png=VERDE, base__b_png=VERMELHO)
        self.escolhido("base", "/estaticos/b.png")

    def test_redirecionamento_e_href_contra_a_url_final(self):
        self.servir(redir__=A.redirecionar("/meio/", 302), meio__=A.redirecionar("/destino/pagina/", 301),
                    destino__pagina__r_png=VERDE, redir__r_png=VERMELHO, meio__r_png=VERMELHO)
        _, f = self.achar(f"{self.site.url}/redir/")
        self.assertEqual(urllib.parse.unquote(f["url"]), self.site.url + "/destino/pagina/r.png")

    def test_manifest_com_purpose_e_src_contra_a_url_do_manifest(self):
        self.servir(manifesto__m__mascara96_png=VERMELHO, manifesto__m__any128_png=VERDE,
                    manifesto__m__sem512_png=AZUL, manifesto__m__mono80_png=AMARELO, manifesto__semtam_png=VERMELHO)
        self.escolhido("manifesto", "/manifesto/m/any128.png")

    def test_mask_icon_nao_entra(self):
        self.servir(mascara__m_svg=SVG_BOM)
        self.nao_achar(self.pagina("mascara"))
        self.assertNotIn("/mascara/m.svg", self.site.caminhos())

    def test_so_http_e_https(self):
        self.servir(esquema__bom_png=VERDE)
        self.escolhido("esquema", "/esquema/bom.png")

    def test_corpo_da_pagina_lido_ate_1_MiB(self):
        corpo = ("<!doctype html><html><head><!-- " + "x" * (1100 * 1024)
                 + ' --><link rel="icon" href="/grande/alem.png"></head><body></body></html>')
        self.site.rotas["/grande/"] = A.rota(corpo, "text/html")
        self.servir(grande__alem_png=VERDE)
        self.logo(self.pagina("grande"))
        self.assertNotIn("/grande/alem.png", self.site.caminhos())


class ReconhecimentoPelosBytes(Base):
    def test_content_type_mentiroso(self):
        self.servir(mentira__falso_png=A.rota(b"<html><body>sou html</body></html>", "image/png"),
                    mentira__verdadeiro=A.rota(VERDE, "text/html"))
        f = self.escolhido("mentira", "/mentira/verdadeiro")
        self.assertEqual(f["mime"], "image/png")
        self.assertTrue(f["arquivo"].endswith(".png"))

    def test_cada_formato(self):
        casos = [
            (VERDE, "png", {"image/png"}),
            (A.ico(AZUL), "ico", MIME_ICO),
            (A.JPEG, "jpg", {"image/jpeg"}),
            (A.GIF, "gif", {"image/gif"}),
            (A.WEBP, "webp", {"image/webp"}),
            (SVG_BOM, "svg", {"image/svg+xml"}),
        ]
        for dados, ext, mimes in casos:
            with self.subTest(formato=ext):
                pastas = A.Pastas()
                self.addCleanup(pastas.limpar)
                self.site.rotas["/formato/arquivo"] = A.rota(dados, "application/octet-stream")
                caminho, f = self.achar(self.pagina("formato"), pastas=pastas)
                self.assertEqual(caminho.suffix, "." + ext)
                self.assertIn(f["mime"], mimes)
                if ext != "svg":
                    self.assertEqual(caminho.read_bytes(), dados, "imagem que não é SVG é guardada como veio")

    def test_svg_do_site_passa_pela_limpeza(self):
        self.servir(**{"svg-mal__mal.svg": (A.LIMPEZA / "tudo.svg").read_bytes()})
        caminho, f = self.achar(self.pagina("svg-mal"))
        self.assertEqual(A.problemas_do_svg(caminho.read_bytes()), [])
        self.assertIn("elemento script", f["limpeza"])


class Codigos(Base):
    def test_pagina_sem_icone_e_codigo_1(self):
        r = self.nao_achar(self.pagina("sem-icone"), codigo=1)
        self.assertIn(self.pagina("sem-icone").rstrip("/"), r.stderr)

    def test_pagina_que_nao_responde_e_codigo_3(self):
        self.nao_achar(f"http://127.0.0.1:{A.porta_fechada()}/", codigo=3)

    def test_mono_nao_tem_favicon_e_diz_que_ha_em_cor(self):
        self.servir(tamanhos__i96_png=AZUL)
        self.achar(self.pagina("tamanhos"))
        r = self.logo(self.pagina("tamanhos"), "--variante", "mono")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertIn("favicon", r.stderr.lower())
        self.assertRegex(r.stderr, r"\bcor\b")
        self.assertFalse((self.p.cache / "mono").is_dir() and any((self.p.cache / "mono").iterdir()))


class FichaDoSite(Base):
    def test_ficha(self):
        self.servir(tamanhos__i96_png=AZUL)
        url = self.pagina("tamanhos")
        caminho, f = self.achar(url)
        self.assertEqual(f["pedido"], url)
        self.assertEqual(f["variante"], "cor")
        self.assertEqual(f["fonte"], "site")
        self.assertIsNone(f["versao"])
        self.assertTrue(f["titulo"].startswith("127.0.0.1"), f["titulo"])
        self.assertEqual(f["licenca"], "desconhecida")
        self.assertEqual(f["aviso"], A.AVISO)
        self.assertEqual(f["mime"], "image/png")
        self.assertEqual(f["arquivo"], caminho.name)
        self.assertEqual(f["chave"], caminho.stem)
        self.assertTrue(f["chave"].startswith("127dot0dot0dot1"), "de URL, a chave do host")
        self.assertEqual(f["sha256"], hashlib.sha256(caminho.read_bytes()).hexdigest())
        self.assertEqual(f["limpeza"], [])
        self.assertNotIn("tingido", f)

    def test_formatos_e_segundo_pedido_sem_rede(self):
        self.servir(tamanhos__i96_png=AZUL)
        url = self.pagina("tamanhos")
        _, f = self.achar(url)
        self.site.limpar()
        self.esp.limpar()
        r = self.logo(url, "--formato", "data-uri")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "data:image/png;base64," + base64.b64encode(AZUL).decode())
        r = self.logo(url, "--formato", "img")
        self.assertEqual(r.stdout.strip(), f'<img src="{f["url"]}" alt="{f["titulo"]}" height="20">')
        self.assertEqual(self.site.recebidas, [])
        self.assertEqual(self.esp.recebidas, [])


class Privacidade(Base):
    def test_ninguem_alem_do_site_recebe_o_dominio(self):
        self.servir(tamanhos__i32_png=VERMELHO, tamanhos__i192_png=VERDE, tamanhos__i96_png=AZUL,
                    tamanhos__apple152_png=AMARELO, tamanhos__semtam_png=VERMELHO)
        self.achar(self.pagina("tamanhos"))
        for metodo, caminho, _ in self.esp.recebidas:
            with self.subTest(espelho=caminho):
                self.assertEqual(metodo, "GET")
                self.assertIn(urllib.parse.unquote(caminho), set(A.INDICES.values()),
                              "o espelho das fontes só recebe os três índices")
                for pedaco in ("127.0.0.1", str(self.site.porta), "tamanhos"):
                    self.assertNotIn(pedaco, urllib.parse.unquote(caminho))
        apontados = {"/tamanhos/", "/tamanhos/i32.png", "/tamanhos/i192.png", "/tamanhos/i96.png",
                     "/tamanhos/apple152.png", "/tamanhos/semtam.png", "/favicon.ico"}
        self.assertLessEqual(set(self.site.caminhos()), apontados)

    def test_user_agent_e_sem_cookies(self):
        self.site.rotas["/cookie/"] = A.rota((A.SITES / "cookie" / "index.html").read_bytes(), "text/html",
                                             Set_Cookie="sessao=segredo; Path=/")
        self.servir(cookie__c_png=VERDE)
        self.escolhido("cookie", "/cookie/c.png")
        self.assertTrue(self.site.recebidas)
        for _, caminho, cab in self.site.recebidas:
            with self.subTest(caminho=caminho):
                cab = {k.lower(): v for k, v in cab.items()}
                self.assertEqual(cab.get("user-agent"), "logo/1")
                self.assertNotIn("cookie", cab)


class NomeDepoisHostDepoisFavicon(Base):
    def test_pedido_http_pula_o_casamento_por_nome(self):
        url = self.pagina("sem-icone")
        indice = json.loads(A.rotas_do_espelho()[A.INDICES["simple-icons"]][2])
        indice.append({"title": url, "slug": "armadilha", "hex": "FF0000", "source": url})
        self.esp.rotas[A.INDICES["simple-icons"]] = A.indice_json(indice)
        self.esp.rotas[f"/{A.SI}/icons/armadilha.svg"] = A.rota(SVG_BOM, "image/svg+xml")
        self.nao_achar(url, codigo=1)   # casado por nome, sairia 0 com o arquivo "armadilha"

    def test_host_contra_o_url_do_gilbarbara(self):
        caminho, f = self.achar("grafana.localhost")
        self.assertEqual(caminho, self.p.cache / "cor" / "grafanadotlocalhost.svg")
        self.assertEqual(f["chave"], "grafanadotlocalhost")
        self.assertEqual(f["pedido"], "grafana.localhost")
        self.assertEqual(f["fonte"], "gilbarbara")
        self.assertEqual(urllib.parse.unquote(f["url"]), f"{self.esp.url}/{A.GIL}/logos/grafana.svg")

    def test_www_sai_dos_dois_lados(self):
        for pedido, arquivo in (("www.grafana.localhost", "grafana.svg"), ("www.ordem.localhost", "ordem-icon.svg")):
            with self.subTest(pedido=pedido):
                _, f = self.achar(pedido)
                self.assertEqual(f["fonte"], "gilbarbara")
                self.assertEqual(urllib.parse.unquote(f["url"]), f"{self.esp.url}/{A.GIL}/logos/{arquivo}")

    def test_url_usa_a_chave_do_host(self):
        caminho, f = self.achar("https://grafana.localhost/qualquer/caminho?x=1")
        self.assertEqual(caminho, self.p.cache / "cor" / "grafanadotlocalhost.svg")
        self.assertEqual(f["fonte"], "gilbarbara")
        self.esp.limpar()
        de_novo, _ = self.achar("grafana.localhost")
        self.assertEqual(de_novo, caminho)
        self.assertEqual(self.esp.recebidas, [])

    def test_host_casa_por_igualdade_nao_por_sufixo(self):
        r = self.logo("painel.grafana.localhost")
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertEqual(r.stdout, "")
        self.assertNotIn(f"/{A.GIL}/logos/grafana.svg", self.esp.caminhos())

    def test_mono_procura_o_nome_da_entrada_nas_fontes_da_mono(self):
        caminho, f = self.achar("grafana.localhost", "--variante", "mono")
        self.assertEqual(caminho, self.p.cache / "mono" / "grafanadotlocalhost.svg")
        self.assertEqual(f["fonte"], "simple-icons")
        self.assertEqual(urllib.parse.unquote(f["url"]), f"{self.esp.url}/{A.SI}/icons/grafana.svg")


if __name__ == "__main__":
    unittest.main()
