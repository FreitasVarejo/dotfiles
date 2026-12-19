"""Testes do modo genérico do `vault/.local/bin/livro-para-md` (EPUB sem a marcação
HTMLBook da O'Reilly), do 0 capítulo como erro e do caminho da O'Reilly, que não muda.
Os .epub são montados aqui, pequenos, no estilo do Calibre. Precisa do pandoc: sem
ele os testes que convertem são pulados."""

import importlib.machinery
import importlib.util
import io
import shutil
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
SCRIPT = Path(__file__).resolve().parents[1] / ".local" / "bin" / "livro-para-md"
TEM_PANDOC = shutil.which("pandoc") is not None


def load():
    loader = importlib.machinery.SourceFileLoader("livro_para_md", str(SCRIPT))
    spec = importlib.util.spec_from_loader("livro_para_md", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


L = load()

PROSA = "Esta frase enche o capítulo com texto suficiente para passar do mínimo. " * 3


def html(corpo):
    return f'<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>x</title></head><body>{corpo}</body></html>'


def epub(caminho, docs, ncx=None, guia=None, extra=None, tipos=None):
    """docs: {nome: html}; ncx: [(rótulo, nome)]; guia: [(tipo, nome)]."""
    itens = "".join(f'<item id="d{i}" href="{n}" media-type="application/xhtml+xml"/>' for i, n in enumerate(docs))
    refs = "".join(f'<itemref idref="d{i}"/>' for i in range(len(docs)))
    if ncx is not None:
        itens += '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
    g = "".join(f'<reference type="{t}" href="{n}"/>' for t, n in (guia or []))
    opf = (
        '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Livro de Teste</dc:title></metadata>'
        f'<manifest>{itens}</manifest><spine toc="ncx">{refs}</spine><guide>{g}</guide></package>'
    )
    with zipfile.ZipFile(caminho, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">'
            '<rootfiles><rootfile full-path="content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        z.writestr("content.opf", opf)
        if ncx is not None:
            pontos = "".join(
                f'<navPoint id="n{i}" playOrder="{i}"><navLabel><text>{r}</text></navLabel><content src="{n}"/></navPoint>'
                for i, (r, n) in enumerate(ncx, 1)
            )
            z.writestr(
                "toc.ncx",
                f'<?xml version="1.0"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><navMap>{pontos}</navMap></ncx>',
            )
        for nome, conteudo in docs.items():
            z.writestr(nome, conteudo)
        for nome, conteudo in (extra or {}).items():
            z.writestr(nome, conteudo)


def rodar(*args):
    out, err = io.StringIO(), io.StringIO()
    codigo = 0
    with mock.patch.object(sys, "argv", ["livro-para-md", *map(str, args)]), redirect_stdout(out), redirect_stderr(err):
        try:
            codigo = L.main()
        except SystemExit as e:
            codigo = e.code
    return codigo, out.getvalue(), err.getvalue()


class Agrupamento(unittest.TestCase):
    """As partes puras do modo genérico: quem é capítulo, sem pandoc."""

    def docs(self, n):
        return [(f"t/p{i}.html", html("<p>x</p>").encode()) for i in range(n)]

    def test_sumario_junta_as_continuacoes(self):
        docs = self.docs(6)
        sumario = [("t/p1.html", "Um"), ("t/p4.html", "Dois")]
        grupos = L.agrupar(docs, {}, sumario)
        self.assertEqual([(g["rotulo"], g["docs"]) for g in grupos], [("Um", [1, 2, 3]), ("Dois", [4, 5])])

    def test_guia_fecha_o_capitulo_anterior(self):
        docs = self.docs(6)
        sumario = [("t/p0.html", "Um"), ("t/p3.html", "Dois")]
        grupos = L.agrupar(docs, {"t/p2.html": "copyright-page"}, sumario)
        self.assertEqual([g["docs"] for g in grupos], [[0, 1], [3, 4, 5]])

    def test_sem_sumario_cada_documento_e_um_capitulo(self):
        grupos = L.agrupar(self.docs(3), {"t/p0.html": "cover"}, [("t/p1.html", "so um")])
        self.assertEqual([g["docs"] for g in grupos], [[1], [2]])

    def test_pagina_de_links_e_sumario(self):
        links = "".join(f'<li><a href="c{i}.html">Capítulo número {i}</a></li>' for i in range(8))
        self.assertTrue(L.parece_sumario(html(f"<h1>Contents</h1><ul>{links}</ul>").encode()))
        self.assertFalse(L.parece_sumario(html(f"<p>{PROSA}</p><p><a href='x'>um link</a></p>").encode()))

    def test_grupo_curto_ou_de_capa_nao_vale(self):
        curto = [L.no("Header", [1, L.VAZIO, L.inlines("Epígrafe")]), L.no("Para", L.inlines("Pouco texto."))]
        self.assertIsNone(L.montar_grupo(curto, None))
        capa = [L.no("Header", [1, L.VAZIO, L.inlines("Sumário")]), L.no("Para", L.inlines(PROSA))]
        self.assertIsNone(L.montar_grupo(capa, None))

    def test_niveis_e_titulo_repetido(self):
        b = [
            L.no("Header", [2, L.VAZIO, L.inlines("A Tar Pit")]),
            L.no("Header", [2, L.VAZIO, L.inlines("A Tar Pit")]),
            L.no("Para", L.inlines(PROSA)),
            L.no("Header", [3, L.VAZIO, L.inlines("Secao")]),
        ]
        titulo, blocos = L.montar_grupo(b, "rótulo do sumário")
        self.assertEqual(titulo, "A Tar Pit")
        self.assertEqual([(x["t"], x["c"][0] if x["t"] == "Header" else None) for x in blocos], [("Header", 1), ("Para", None), ("Header", 2)])

    def test_sem_cabecalho_o_titulo_vem_do_sumario(self):
        titulo, blocos = L.montar_grupo([L.no("Para", L.inlines(PROSA))], "Livro III")
        self.assertEqual(titulo, "Livro III")
        self.assertEqual(blocos[0]["t"], "Header")


@unittest.skipUnless(TEM_PANDOC, "sem pandoc")
class Conversao(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def calibre(self):
        """Capa, rosto, sumário, dois capítulos partidos em dois arquivos e os créditos."""
        docs = {
            "titlepage.xhtml": html('<div><img src="cover.jpeg" alt=""/></div>'),
            "p0.html": html("<h1>Rosto</h1>"),
            "p1.html": html('<h1>Sumário</h1><ul>' + "".join(f'<li><a href="p{i}.html">Parte {i}</a></li>' for i in range(2, 8)) + "</ul>"),
            "p2.html": html(f"<h1>Primeiro</h1><p>{PROSA}</p>"),
            "p3.html": html(f"<p>Continuação do primeiro.</p><p>{PROSA}</p>"),
            "p4.html": html(f"<h1>Segundo</h1><p>{PROSA}</p><h2>Seção</h2><p>{PROSA}</p>"),
            "p5.html": html(f"<p>{PROSA}</p>"),
            "p6.html": html("<p>Copyright 2020. Todos os direitos reservados e mais algum texto aqui para passar.</p>"),
            "p7.html": html(f"<h2>Anúncio de outro livro</h2><p>{PROSA}</p>"),
        }
        ncx = [("Rosto", "p0.html"), ("Sumário", "p1.html"), ("Primeiro", "p2.html"), ("Segundo", "p4.html"), ("Créditos", "p6.html")]
        guia = [("cover", "titlepage.xhtml"), ("toc", "p1.html"), ("copyright-page", "p6.html")]
        caminho = self.tmp / "calibre.epub"
        epub(caminho, docs, ncx=ncx, guia=guia, extra={"cover.jpeg": "jpeg"})
        return caminho

    def test_capitulos_pelo_sumario(self):
        saida = self.tmp / "book"
        codigo, out, _ = rodar(self.calibre(), "-o", saida)
        self.assertEqual(codigo, 0)
        self.assertIn("modo genérico", out)
        self.assertEqual(sorted(p.name for p in saida.glob("*.md")), ["00-index.md", "01-primeiro.md", "02-segundo.md"])
        primeiro = (saida / "01-primeiro.md").read_text()
        self.assertIn('title: "Primeiro"', primeiro)
        self.assertIn("chapter: 1", primeiro)
        self.assertIn("# Primeiro", primeiro)
        self.assertIn("Continuação do primeiro.", primeiro)  # o arquivo partido voltou inteiro
        self.assertNotIn("Anúncio", "".join(p.read_text() for p in saida.glob("*.md")))
        self.assertIn("## Seção", (saida / "02-segundo.md").read_text())
        self.assertIn("- [2. Segundo](02-segundo.md)", (saida / "00-index.md").read_text())

    def test_rodar_de_novo_nao_regrava(self):
        saida = self.tmp / "book"
        livro = self.calibre()
        rodar(livro, "-o", saida)
        marcas = {p.name: p.stat().st_mtime_ns for p in saida.glob("*.md")}
        codigo, out, _ = rodar(livro, "-o", saida)
        self.assertEqual(codigo, 0)
        self.assertIn("0 capítulo(s) gravado(s), 2 igual(is)", out)
        self.assertEqual(marcas, {p.name: p.stat().st_mtime_ns for p in saida.glob("*.md")})

    def test_sem_sumario_um_capitulo_por_documento(self):
        docs = {
            "a.html": html(f"<h1>Alfa</h1><p>{PROSA}</p>"),
            "b.html": html(f"<h1>Beta</h1><p>{PROSA}</p>"),
            "c.html": html("<p>pouco</p>"),
        }
        livro = self.tmp / "sem-sumario.epub"
        epub(livro, docs)
        codigo, _, _ = rodar(livro, "-o", self.tmp / "b")
        self.assertEqual(codigo, 0)
        self.assertEqual(sorted(p.name for p in (self.tmp / "b").glob("*.md")), ["00-index.md", "01-alfa.md", "02-beta.md"])

    def test_zero_capitulo_e_erro_e_nao_grava(self):
        livro = self.tmp / "vazio.epub"
        epub(livro, {"a.html": html("<p>pouco</p>"), "b.html": html("")})
        codigo, _, err = rodar(livro, "-o", self.tmp / "b")
        self.assertEqual(codigo, 2)
        self.assertIn("nenhum capítulo", err)
        self.assertFalse((self.tmp / "b").exists())

    def test_oreilly_nao_muda(self):
        """Com data-type de capítulo o modo genérico nem entra: título pelo label, número do rótulo."""
        cap = (
            '<body data-type="book"><section data-type="chapter">'
            '<h1><span class="label">Chapter 3. </span>Modularity</h1>'
            f"<p>{PROSA}</p></section></body>"
        )
        livro = self.tmp / "oreilly.epub"
        epub(livro, {"ch03.html": f'<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>x</title></head>{cap}</html>'})
        codigo, out, _ = rodar(livro, "-o", self.tmp / "b")
        self.assertEqual(codigo, 0)
        self.assertNotIn("genérico", out)
        self.assertTrue((self.tmp / "b" / "03-modularity.md").is_file())
        self.assertIn("chapter: 3", (self.tmp / "b" / "03-modularity.md").read_text())

    def test_oreilly_so_com_part_tambem_e_erro(self):
        part = (
            '<body data-type="book"><div data-type="part">'
            '<h1><span class="label">Part I. </span>Basics</h1></div></body>'
        )
        livro = self.tmp / "so-part.epub"
        epub(livro, {"p1.html": f'<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>x</title></head>{part}</html>'})
        codigo, _, err = rodar(livro, "-o", self.tmp / "b")
        self.assertEqual(codigo, 2)
        self.assertIn("nenhum capítulo", err)
        self.assertFalse((self.tmp / "b").exists())


if __name__ == "__main__":
    unittest.main()
