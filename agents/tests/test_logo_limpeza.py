"""Aceite da limpeza de SVG do comando `logo` (task `logos-nos-documentos`): todo SVG baixado é não confiável e
passa pela limpeza antes de ir para o cache; o que não passa não é guardado.

Testado pela interface: cada SVG de agents/tests/fixtures/logo/limpeza/ vira uma entrada do índice do
`gilbarbara` servido pelo servidor de teste, o comando é pedido pelo nome dela, e o arquivo que ficou no cache é
relido com um parser XML. Confere-se que nada do que a spec manda tirar ficou, que o desenho bom (o círculo
`id="bom"`) continua lá, que a raiz tem `viewBox`, `width` e `height`, e o `limpeza` da ficha."""

import json
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures" / "logo"))
import apoio_logo as A  # noqa: E402

BOM = '<circle id="bom" cx="16" cy="16" r="12" fill="#00aa00"/>'
CABECA = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'

# arquivo -> textos que o `limpeza` da ficha tem de ter (o formato vem da spec: "elemento script", "atributo onload")
ATAQUES = {
    "script": ["elemento script"],
    "foreignobject": ["elemento foreignObject"],
    "eventos": ["atributo onload", "atributo onclick", "atributo onmouseover"],
    "a-javascript": ["elemento a"],
    "image-externa": ["elemento image"],
    "use-externo": ["atributo href"],
    "xlink-javascript": [],
    "style-import": ["elemento style"],
    "style-url": ["elemento style"],
    "atributo-style": ["atributo style"],
    "atributo-url": ["atributo fill"],
    "set-href": ["elemento set"],
    "animate": ["elemento animate", "elemento animateTransform", "elemento animateMotion"],
    "xml-stylesheet": [],
    "outro-namespace": [],
    "metadata-iframe": ["elemento metadata", "elemento iframe"],
    "feimage": ["elemento feImage"],
    "tudo": ["elemento script", "elemento foreignObject", "atributo onload", "atributo onclick", "elemento a",
             "elemento image", "elemento set", "elemento animate", "elemento style", "atributo style",
             "elemento metadata"],
}

RECUSAS = ["doctype-entity", "doctype-svg11", "sem-tamanho", "tamanho-nao-numerico", "raiz-html", "sem-namespace",
           "quebrado", "latin1"]


def chave(nome):
    return nome.replace("-", "").lower()


def por_id(raiz, ident):
    return next((e for e in raiz.iter() if e.get("id") == ident), None)


class Limpeza(unittest.TestCase):
    def setUp(self):
        self.p = A.Pastas()
        self.addCleanup(self.p.limpar)
        rotas = {}
        entradas = []
        arquivos = {f.stem: f.read_bytes() for f in sorted(A.LIMPEZA.glob("*.svg"))}
        arquivos["grande"] = (CABECA + "<desc>" + "a" * (513 * 1024) + "</desc>" + BOM + "</svg>").encode()
        arquivos["quase-grande"] = (CABECA + "<desc>" + "a" * (500 * 1024) + "</desc>" + BOM + "</svg>").encode()
        for nome, dados in arquivos.items():
            entradas.append({"name": nome, "shortname": nome, "url": f"https://{nome}.localhost/",
                             "files": [f"{nome}.svg"]})
            rotas[f"/{A.GIL}/logos/{nome}.svg"] = A.rota(dados, "image/svg+xml")
        rotas[A.INDICES["gilbarbara"]] = A.indice_json(entradas)
        rotas[A.INDICES["devicon"]] = A.indice_json([])
        rotas[A.INDICES["simple-icons"]] = A.indice_json([])
        self.esp = A.Servidor(rotas)
        self.addCleanup(self.esp.parar)

    def logo(self, *args, pastas=None):
        return A.rodar(*args, xdg=(pastas or self.p).xdg, espelho=self.esp.url)

    def limpo(self, nome):
        """Pede `nome`, confere o código 0 e devolve (bytes do cache, raiz, ficha)."""
        r = self.logo(nome)
        self.assertEqual(r.returncode, 0, f"{nome}: {r.stderr}")
        caminho = Path(r.stdout.strip())
        self.assertEqual(caminho, self.p.cache / "cor" / f"{chave(nome)}.svg")
        dados = caminho.read_bytes()
        ficha = json.loads(caminho.with_suffix(".json").read_text(encoding="utf-8"))
        self.assertEqual(A.problemas_do_svg(dados), [], f"{nome}: sobrou o que a limpeza tira")
        raiz = ET.fromstring(dados)
        bom = por_id(raiz, "bom")
        self.assertIsNotNone(bom, f"{nome}: o desenho bom sumiu")
        self.assertEqual(bom.tag, f"{{{A.SVG_NS}}}circle")
        return dados, raiz, ficha

    def test_cada_ataque_sai_e_o_desenho_bom_fica(self):
        for nome, textos in ATAQUES.items():
            with self.subTest(arquivo=nome):
                _, _, ficha = self.limpo(nome)
                self.assertIsInstance(ficha["limpeza"], list)
                self.assertTrue(ficha["limpeza"], f"{nome}: algo saiu, a limpeza não pode estar vazia")
                for t in textos:
                    self.assertIn(t, ficha["limpeza"])

    def test_o_que_esta_dentro_do_elemento_que_sai_sai_junto(self):
        _, raiz, _ = self.limpo("a-javascript")
        self.assertIsNone(por_id(raiz, "dentro-do-a"), "o retângulo dentro do <a> sai com ele")

    def test_comentario_e_instrucao_de_processamento_saem(self):
        dados, _, _ = self.limpo("xml-stylesheet")
        self.assertNotIn(b"xml-stylesheet", dados)
        self.assertNotIn(b"<!--", dados)
        self.assertNotIn(b"atacante", dados)

    def test_filtro_fica_sem_feImage(self):
        _, raiz, _ = self.limpo("feimage")
        borrao = por_id(raiz, "borrao")
        self.assertIsNotNone(borrao, "feGaussianBlur fica")
        self.assertFalse([e for e in raiz.iter() if A.localname(e.tag) == "feImage"])

    def test_referencias_internas_ficam(self):
        _, raiz, ficha = self.limpo("referencias-internas")
        self.assertEqual(ficha["limpeza"], [])
        self.assertEqual(por_id(raiz, "uso-href").get("href"), "#s")
        self.assertEqual(por_id(raiz, "uso-xlink").get(A.XLINK_HREF), "#s")
        bom = por_id(raiz, "bom")
        self.assertEqual(bom.get("fill"), "url(#g)")
        self.assertEqual(bom.get("clip-path"), "url(#c)")
        self.assertEqual(por_id(raiz, "texto").get(A.XML_SPACE), "preserve")
        estilos = [e for e in raiz.iter() if A.localname(e.tag) == "style"]
        self.assertEqual(len(estilos), 1, "style com url(#...) fica")
        self.assertIn("url(#g)", estilos[0].text)

    def test_svg_limpo_passa_sem_nada_na_limpeza(self):
        _, raiz, ficha = self.limpo("limpo")
        self.assertEqual(ficha["limpeza"], [])
        nomes = {A.localname(e.tag) for e in raiz.iter()}
        self.assertLessEqual({"svg", "title", "desc", "g", "circle", "path"}, nomes)

    def test_so_viewbox_ganha_width_e_height(self):
        _, raiz, _ = self.limpo("so-viewbox")
        self.assertEqual(A.numeros(raiz.get("viewBox")), [0, 0, 24, 12])
        w, h = A.numeros(raiz.get("width"))[0], A.numeros(raiz.get("height"))[0]
        self.assertGreater(h, 0)
        self.assertAlmostEqual(w / h, 2, places=2)

    def test_so_width_e_height_ganha_viewbox(self):
        _, raiz, _ = self.limpo("so-tamanho")
        self.assertEqual(A.numeros(raiz.get("width"))[0], 64)
        self.assertEqual(A.numeros(raiz.get("height"))[0], 32)
        vb = A.numeros(raiz.get("viewBox"))
        self.assertEqual(len(vb), 4)
        self.assertAlmostEqual(vb[2] / vb[3], 2, places=2)

    def test_ate_512_KiB_passa(self):
        self.limpo("quase-grande")

    def test_recusa_inteira_nao_guarda_nada(self):
        for nome in RECUSAS + ["grande"]:
            with self.subTest(arquivo=nome):
                pastas = A.Pastas()
                self.addCleanup(pastas.limpar)
                r = self.logo(nome, pastas=pastas)
                self.assertIn(f"/{A.GIL}/logos/{nome}.svg", self.esp.caminhos(), "o candidato foi baixado")
                self.assertEqual(r.returncode, 1, f"{nome}: {r.stdout!r} {r.stderr!r}")
                self.assertEqual(r.stdout, "")
                self.assertEqual([a for a in A.arquivos_do_cache(pastas.cache) if not a.startswith("indices/")], [],
                                 f"{nome}: o que não passa não é guardado")

    def test_recusado_da_lugar_a_fonte_seguinte(self):
        self.esp.rotas[A.INDICES["devicon"]] = A.indice_json([{
            "name": "doctype-entity", "altnames": [], "tags": [], "versions": {"svg": ["original"], "font": []},
            "color": "#00aa00", "aliases": []}])
        self.esp.rotas[f"/{A.DEV}/icons/doctype-entity/doctype-entity-original.svg"] = A.rota(
            CABECA + BOM + "</svg>", "image/svg+xml")
        _, _, ficha = self.limpo("doctype-entity")
        self.assertEqual(ficha["fonte"], "devicon")

    def test_svg_do_simple_icons_tambem_passa_pela_limpeza(self):
        self.esp.rotas[A.INDICES["simple-icons"]] = A.indice_json([
            {"title": "Perigoso", "slug": "perigoso", "hex": "00AA00", "source": "https://perigoso.localhost/"}])
        self.esp.rotas[f"/{A.SI}/icons/perigoso.svg"] = A.rota(
            '<svg role="img" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg" onload="alert(1)">'
            '<title>Perigoso</title><script>alert(1)</script><circle id="bom" cx="12" cy="12" r="10"/></svg>',
            "image/svg+xml")
        _, raiz, ficha = self.limpo("Perigoso")
        self.assertEqual(ficha["fonte"], "simple-icons")
        self.assertIn("elemento script", ficha["limpeza"])
        self.assertIn("atributo onload", ficha["limpeza"])


if __name__ == "__main__":
    unittest.main()
