"""Testes do `vault/.local/bin/bookorbit-para-vault`: nome da pasta, README dividido
(chaves do script e seção do diário; o resto byte a byte), não regravar arquivo
igual, casamento de pasta e título, a API (servidor local) e o fluxo de criar e
atualizar contra um vault de mentira. Nada aqui chama o docker nem o BookOrbit."""

import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
SCRIPT = Path(__file__).resolve().parents[1] / ".local" / "bin" / "bookorbit-para-vault"


def load():
    loader = importlib.machinery.SourceFileLoader("bookorbit_para_vault", str(SCRIPT))
    spec = importlib.util.spec_from_loader("bookorbit_para_vault", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


P = load()
os.environ["BOOKORBIT_TZ"] = "America/Sao_Paulo"


def livro(**kw):
    base = {"id": 4, "library": "Computação", "title": "Fundamentals of Software Architecture",
            "lockedFields": ["title"], "authors": ["Mark Richards", "Neal Ford"],
            "files": [{"path": "/bibliotecas/Computação/Mark Richards/F.epub", "format": "epub"}]}
    base.update(kw)
    return base


def detalhe(**kw):
    base = {"readStatus": {"status": "reading", "source": "auto", "startedAt": "2026-09-28T21:00:00-03:00",
                           "finishedAt": None, "updatedAt": "2026-12-10T20:55:23Z"},
            "rating": None, "ratingExact": None, "tags": [], "diario": []}
    base.update(kw)
    return base


def entrada(**kw):
    base = {"id": 1, "body": "Boa ideia.", "quote": None, "chapterTitle": None, "positionPercent": None,
            "createdAt": "2026-12-05T21:14:00Z", "deletedAt": None}
    base.update(kw)
    return base


README_DONO = """---
id: fundamentals-of-software-architecture-README
aliases: [Fundamentals of Software Architecture]
tags: []
outra: valor do dono
---

# Fundamentals of Software Architecture

Texto do dono, com `código` e uma lista:

- um
- dois
"""


class Nomes(unittest.TestCase):
    def test_slug_pasta(self):
        self.assertEqual(P.slug_pasta("Confissões"), "confissoes")
        self.assertEqual(P.slug_pasta("The Pragmatic Programmer: From Journeyman to Master"),
                         "the-pragmatic-programmer")
        self.assertEqual(P.slug_pasta("System Design Interview – an Insider's Guide: Volume 2"),
                         "system-design-interview-an-insiders-guide")
        self.assertEqual(P.slug_pasta("Domain Storytelling: A Collaborative, Visual, and Agile Way"),
                         "domain-storytelling")
        self.assertEqual(P.slug_pasta(": Só subtítulo"), "so-subtitulo")

    def test_slug_longo_corta_na_palavra(self):
        s = P.slug_pasta("How the Catholic Church Built Western Civilization and Everything Else in Europe Too")
        self.assertLessEqual(len(s), P.SLUG_MAX)
        self.assertEqual(s, "how-the-catholic-church-built-western-civilization-and")
        self.assertFalse(s.endswith("-"))

    def test_categoria(self):
        self.assertEqual([P.categoria_de(b) for b in P.BIBLIOTECAS],
                         ["computacao", "filosofia", "religiao", "politica", "literatura", "artigos"])

    def test_arquivo_prefere_epub(self):
        l = livro(files=[{"path": "/bibliotecas/A/a.pdf", "format": "pdf"}, {"path": "/bibliotecas/A/a.epub", "format": "EPUB"}])
        with mock.patch.object(P, "RAIZ_CONTAINER", "/bibliotecas"), mock.patch.object(P, "RAIZ_HOST", "/h"):
            self.assertEqual(P.escolher_arquivo(l), ("/h/A/a.epub", "epub"))
        self.assertEqual(P.escolher_arquivo(livro(files=[])), (None, None))


class Ficha(unittest.TestCase):
    def test_renderiza_as_nove_chaves(self):
        f = P.renderizar_ficha(livro(), detalhe(rating=5, tags=["arquitetura", 'com "aspas"']))
        self.assertEqual(list(f), P.CHAVES_DO_SCRIPT)
        self.assertEqual(f["bookorbit_id"], "bookorbit_id: 4\n")
        self.assertEqual(f["autor"], 'autor: "Mark Richards; Neal Ford"\n')
        self.assertEqual(f["categoria"], "categoria: computacao\n")
        self.assertEqual(f["nota"], "nota: 5\n")
        self.assertEqual(f["tags"], 'tags: ["arquitetura", "com \\"aspas\\""]\n')
        self.assertEqual(f["iniciado"], "iniciado: 2026-09-28\n")
        self.assertEqual(f["terminado"], "terminado:\n")

    def test_nota_meia_estrela_e_sem_status(self):
        self.assertEqual(P.renderizar_ficha(livro(), detalhe(rating=5, ratingExact=4.5))["nota"], "nota: 4.5\n")
        f = P.renderizar_ficha(livro(), {"readStatus": None})
        self.assertEqual((f["status"], f["nota"], f["tags"]), ("status: unread\n", "nota:\n", "tags: []\n"))

    def test_data_no_fuso_do_dono(self):
        d = detalhe()
        d["readStatus"]["startedAt"] = "2026-09-29T01:30:00Z"  # 22:30 do dia 28 em São Paulo
        self.assertEqual(P.renderizar_ficha(livro(), d)["iniciado"], "iniciado: 2026-09-28\n")

    def test_chaves_do_dono_e_o_texto_ficam_byte_a_byte(self):
        novo = P.aplicar_ficha(README_DONO, P.renderizar_ficha(livro(), detalhe(tags=["a"])))
        fm, corpo = P.dividir(novo)
        self.assertEqual(corpo, P.dividir(README_DONO)[1])
        linhas = fm.splitlines()
        self.assertEqual(linhas[:2], ["id: fundamentals-of-software-architecture-README", "aliases: [Fundamentals of Software Architecture]"])
        self.assertEqual(linhas[2], 'tags: ["a"]')  # a chave que já existia mudou no lugar
        self.assertEqual(linhas[3], "outra: valor do dono")
        self.assertEqual(linhas[4:], [l.rstrip("\n") for l in P.renderizar_ficha(livro(), detalhe(tags=["a"])).values() if not l.startswith("tags")])

    def test_aplicar_duas_vezes_nao_muda(self):
        ficha = P.renderizar_ficha(livro(), detalhe())
        uma = P.aplicar_ficha(README_DONO, ficha)
        self.assertEqual(P.aplicar_ficha(uma, ficha), uma)

    def test_chave_multilinha_do_script_e_trocada_inteira(self):
        texto = "---\ntags:\n  - velha\n  - outra\nid: x\n---\ncorpo\n"
        novo = P.aplicar_ficha(texto, P.renderizar_ficha(livro(), detalhe(tags=["nova"])))
        self.assertIn('tags: ["nova"]\nid: x\n', novo)
        self.assertNotIn("velha", novo)

    def test_sem_frontmatter_ganha_um_e_o_texto_fica(self):
        novo = P.aplicar_ficha("# Titulo\n\ncorpo\n", P.renderizar_ficha(livro(), detalhe()))
        self.assertTrue(novo.startswith("---\nbookorbit_id: 4\n"))
        self.assertTrue(novo.endswith("---\n# Titulo\n\ncorpo\n"))

    def test_bookorbit_id_de(self):
        self.assertEqual(P.bookorbit_id_de(README_DONO), None)
        self.assertEqual(P.bookorbit_id_de("---\nbookorbit_id: 12\n---\n"), 12)
        self.assertEqual(P.bookorbit_id_de("---\nbookorbit_id: abc\n---\n"), None)
        self.assertEqual(P.bookorbit_id_de("bookorbit_id: 12\n"), None)  # fora do frontmatter

    def test_mudancas(self):
        antes = README_DONO
        depois = P.aplicar_ficha(antes, P.renderizar_ficha(livro(), detalhe()))
        chaves = [k for k, _, _ in P.mudancas_da_ficha(antes, depois)]
        self.assertIn("status", chaves)
        self.assertNotIn("outra", chaves)
        self.assertEqual(P.mudancas_da_ficha(depois, depois), [])


class Diario(unittest.TestCase):
    def test_entrada(self):
        e = entrada(quote="Linha um.\n\nLinha dois.", chapterTitle="Introduction", positionPercent=12.4, body="Meu comentário.")
        self.assertEqual(
            P.renderizar_entrada(e),
            "### 2026-12-05 18:14 · Introduction · 12%\n\n> Linha um.\n>\n> Linha dois.\n\nMeu comentário.\n",
        )

    def test_ordem_por_data_e_comentario_html_neutralizado(self):
        miolo = P.renderizar_diario([entrada(id=2, createdAt="2026-12-06T10:00:00Z", body="depois <!-- fim -->"),
                                     entrada(id=1, body="antes")])
        self.assertLess(miolo.index("antes"), miolo.index("depois"))
        self.assertNotIn("<!--", miolo)

    def test_sem_marcadores_e_sem_entradas_nada_muda(self):
        self.assertEqual(P.aplicar_diario(README_DONO, ""), README_DONO)

    def test_sem_marcadores_a_secao_entra_no_fim(self):
        miolo = P.renderizar_diario([entrada()])
        novo = P.aplicar_diario(README_DONO, miolo)
        self.assertTrue(novo.startswith(README_DONO))
        self.assertEqual(novo[len(README_DONO):], f"\n## Diário\n\n{P.INI}\n{miolo}{P.FIM}\n")

    def test_com_marcadores_so_o_miolo_muda(self):
        miolo1 = P.renderizar_diario([entrada()])
        base = P.aplicar_diario(README_DONO, miolo1) + "\nTexto do dono depois do diário.\n"
        miolo2 = P.renderizar_diario([entrada(), entrada(id=2, createdAt="2026-12-07T10:00:00Z", body="segunda")])
        novo = P.aplicar_diario(base, miolo2)
        self.assertIn("segunda", novo)
        self.assertTrue(novo.endswith("\nTexto do dono depois do diário.\n"))
        self.assertTrue(novo.startswith(README_DONO))
        self.assertEqual(P.aplicar_diario(novo, miolo2), novo)

    def test_todas_as_entradas_apagadas_esvazia_a_secao(self):
        base = P.aplicar_diario(README_DONO, P.renderizar_diario([entrada()]))
        self.assertEqual(P.aplicar_diario(base, ""), README_DONO + f"\n## Diário\n\n{P.INI}\n{P.FIM}\n")

    def test_marcador_quebrado_e_erro(self):
        with self.assertRaises(P.MarcadorQuebrado):
            P.aplicar_diario(README_DONO + P.INI + "\n", "x\n")
        with self.assertRaises(P.MarcadorQuebrado):
            P.aplicar_diario(README_DONO + P.FIM + "\n", "x\n")


class Casamento(unittest.TestCase):
    def test_casa_pelo_nome_da_pasta(self):
        for pasta, titulo in [
            ("diataxis", "Diátaxis: A Systematic Approach to Technical Documentation Authoring"),
            ("the-c4-model", "The C4 Model: Visualizing Software Architecture"),
            ("google-tech-writing", "Google Technical Writing — For Students"),
            ("kcs-v6", "KCS v6 Practices Guide"),
            ("fundamentals-of-software-architecture", "Fundamentals of Software Architecture"),
        ]:
            self.assertTrue(P.casa_titulo([pasta], titulo), pasta)

    def test_nao_casa(self):
        self.assertFalse(P.casa_titulo(["claude-academy"], "Fundamentals of Software Architecture"))
        self.assertFalse(P.casa_titulo(["fundamentals-of-software-architecture"], "Software Architecture: The Hard Parts"))
        self.assertFalse(P.casa_titulo([""], "Qualquer"))

    def test_chaves_da_pasta_leem_alias_e_titulo(self):
        chaves = P.chaves_da_pasta(Path("x/diataxis"), "---\naliases: [Diátaxis, Outro Nome]\n---\n# O Titulo\n")
        self.assertEqual(chaves, ["diataxis", "Diátaxis", "Outro Nome", "O Titulo"])


class Api(unittest.TestCase):
    """Um servidor local no lugar do BookOrbit."""

    def setUp(self):
        respostas = {
            "/api/v1/books/4": (200, {"readStatus": None, "tags": ["x"]}),
            "/api/v1/auth/me": (200, {"id": 7, "username": "dono"}),
            "/api/v1/books/5": (500, {"message": "quebrou"}),
        }
        vistos = self.vistos = []
        caminhos = self.caminhos = []
        P._DONO.clear()
        self.addCleanup(P._DONO.clear)
        chamadas = self.chamadas = []

        def falso_run(cmd, input=None, **k):
            chamadas.append((cmd, input))
            return mock.Mock(returncode=0, stdout=json.dumps([entrada()]), stderr="")

        rp = mock.patch.object(P.subprocess, "run", side_effect=falso_run)
        rp.start()
        self.addCleanup(rp.stop)

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                vistos.append(self.headers.get("X-Api-Key"))
                caminhos.append(self.path)
                if self.headers.get("X-Api-Key") != "boa":
                    self.send_response(401)
                    self.end_headers()
                    return
                codigo, corpo = respostas.get(self.path, (404, {}))
                self.send_response(codigo)
                self.end_headers()
                self.wfile.write(json.dumps(corpo).encode())

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        p = mock.patch.object(P, "URL", f"http://127.0.0.1:{self.srv.server_port}")
        p.start()
        self.addCleanup(p.stop)

    def test_detalhar_manda_a_chave_e_le_o_diario_do_banco(self):
        d = P.detalhar("boa", 4)
        self.assertEqual(d["tags"], ["x"])
        self.assertEqual([e["id"] for e in d["diario"]], [1])
        self.assertEqual(set(self.vistos), {"boa"})
        # a rota do diário recusa chave de API no BookOrbit: o script não a chama
        self.assertFalse(any("journal" in c for c in self.caminhos))
        cmd, sql = self.chamadas[0]
        self.assertIn("usuario=7", cmd)
        self.assertIn("livro=4", cmd)
        self.assertIn("deleted_at is null", sql)
        self.assertIn("book_journal_entries", sql)

    def test_dono_da_chave_e_lido_uma_vez(self):
        P.detalhar("boa", 4)
        P.detalhar("boa", 4)
        self.assertEqual(self.caminhos.count("/api/v1/auth/me"), 1)

    def test_falha_do_banco_no_diario_e_erro_do_livro(self):
        with mock.patch.object(P.subprocess, "run", return_value=mock.Mock(returncode=1, stdout="", stderr="relation does not exist")):
            with self.assertRaises(RuntimeError) as c:
                P.detalhar("boa", 4)
        self.assertNotIsInstance(c.exception, P.ApiRecusou)
        self.assertIn("diário", str(c.exception))

    def test_chave_recusada_e_erro_do_plano_inteiro(self):
        with self.assertRaises(P.ApiRecusou):
            P.detalhar("ruim", 4)

    def test_erro_do_servidor_e_erro_do_livro(self):
        with self.assertRaises(RuntimeError) as c:
            P.detalhar("boa", 5)
        self.assertNotIsInstance(c.exception, P.ApiRecusou)

    def test_chave_com_modo_aberto_e_recusada(self):
        with tempfile.TemporaryDirectory() as t:
            arq = Path(t) / "chave"
            arq.write_text("boa")
            arq.chmod(0o644)
            with mock.patch.object(P, "CHAVE_ARQ", arq):
                with self.assertRaises(PermissionError):
                    P.ler_chave()
                arq.chmod(0o600)
                self.assertEqual(P.ler_chave(), "boa")


class Vault(unittest.TestCase):
    """O fluxo contra um vault de mentira, com o banco, o texto e a API trocados."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))
        self.vault = self.tmp / "vault"
        (self.vault / "study" / "computacao" / "fundamentals-of-software-architecture").mkdir(parents=True)
        (self.vault / "study" / "computacao" / "_arquivo" / "velho").mkdir(parents=True)
        (self.vault / "study" / "computacao" / "_arquivo" / "velho" / "README.md").write_text("---\nbookorbit_id: 4\n---\n")
        self.readme = self.vault / "study" / "computacao" / "fundamentals-of-software-architecture" / "README.md"
        self.readme.write_text(README_DONO)
        for nome, valor in [("VAULT", self.vault), ("ESTADO_DIR", self.tmp / "estado"),
                            ("CHAVE_ARQ", self.tmp / "chave")]:
            p = mock.patch.object(P, nome, valor)
            p.start()
            self.addCleanup(p.stop)
        (self.tmp / "chave").write_text("boa")
        (self.tmp / "chave").chmod(0o600)
        self.livros = [livro()]
        self.det = {4: detalhe(rating=5, tags=["arquitetura"], diario=[entrada()])}
        for alvo, novo in [("consultar", lambda ids=(), bibliotecas=(), travados=True: [l for l in self.livros if not ids or l["id"] in ids]),
                           ("detalhar", lambda chave, i: self.det[i]),
                           ("converter_epub", self.converter),
                           ("existe", lambda arquivo: True)]:
            p = mock.patch.object(P, alvo, novo)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch("shutil.which", lambda x: f"/usr/bin/{x}")
        p.start()
        self.addCleanup(p.stop)
        self.capitulos = 3

    def converter(self, epub, destino):
        if self.capitulos == 0:
            raise RuntimeError("0 capítulo no EPUB")
        destino.mkdir(parents=True)
        for i in range(self.capitulos):
            (destino / f"{i + 1:02d}-x.md").write_text("texto")
        (destino / "00-index.md").write_text("indice")
        return self.capitulos

    def rodar(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            codigo = P.main(list(args))
        return codigo, out.getvalue(), err.getvalue()

    def lista(self):
        return sorted(str(p.relative_to(self.vault)) for p in (self.vault / "study").rglob("*") if p.is_file())

    def test_dry_run_nao_escreve_nada(self):
        self.livros.append(livro(id=14, library="Religião", title="Confissões"))
        self.det[14] = detalhe()
        antes = self.lista()
        codigo, out, _ = self.rodar()
        self.assertEqual(self.lista(), antes)
        self.assertEqual(self.readme.read_text(), README_DONO)
        self.assertIn("criar study/religiao/confissoes/", out)
        self.assertFalse((self.tmp / "estado" / "estado.json").exists())

    def test_pasta_sem_id_e_parecida_recusa_e_nao_cria(self):
        codigo, _, err = self.rodar("--apply")
        self.assertEqual(codigo, 1)
        self.assertIn("RECUSADO", err)
        self.assertIn("--vincular computacao/fundamentals-of-software-architecture 4", err)
        self.assertEqual(self.readme.read_text(), README_DONO)

    def test_vincular_grava_so_o_id(self):
        with mock.patch.object(P, "pastas_do_vault", wraps=P.pastas_do_vault):
            codigo, _, _ = self.rodar("--vincular", "computacao/fundamentals-of-software-architecture", "4", "--apply")
        self.assertEqual(codigo, 0)
        fm, corpo = P.dividir(self.readme.read_text())
        self.assertIn("bookorbit_id: 4\n", fm)
        self.assertEqual(fm.replace("bookorbit_id: 4\n", ""), P.dividir(README_DONO)[0])
        self.assertEqual(corpo, P.dividir(README_DONO)[1])

    def test_vincular_sem_apply_e_dry_run_e_recusa_id_ja_ligado(self):
        codigo, out, _ = self.rodar("--vincular", "computacao/fundamentals-of-software-architecture", "4")
        self.assertEqual(codigo, 0)
        self.assertIn("dry-run", out)
        self.assertEqual(self.readme.read_text(), README_DONO)
        self.readme.write_text(README_DONO.replace("outra:", "bookorbit_id: 4\noutra:"))
        outra = self.vault / "study" / "computacao" / "outra"
        outra.mkdir()
        (outra / "README.md").write_text("---\nid: o\n---\n")
        codigo, _, err = self.rodar("--vincular", "computacao/outra", "4", "--apply")
        self.assertEqual(codigo, 1)
        self.assertIn("já está ligado", err)

    def test_vincular_com_o_timer_rodando_espera(self):
        import fcntl
        P.preparar_estado()
        fd = os.open(P.ESTADO_DIR / "lock", os.O_WRONLY | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        codigo, _, err = self.rodar("--vincular", "computacao/fundamentals-of-software-architecture", "4", "--apply")
        self.assertEqual(codigo, 1)
        self.assertIn("está rodando", err)
        self.assertEqual(self.readme.read_text(), README_DONO)

    def test_atualiza_a_ficha_e_nao_regrava_igual(self):
        self.readme.write_text(README_DONO.replace("outra:", "bookorbit_id: 4\noutra:"))
        codigo, out, _ = self.rodar("--apply")
        self.assertEqual(codigo, 0)
        self.assertIn("fichas atualizadas: 1", out)
        texto = self.readme.read_text()
        self.assertIn("status: reading", texto)
        self.assertIn("nota: 5", texto)
        self.assertIn(P.INI, texto)
        self.assertIn("Texto do dono, com `código` e uma lista:", texto)
        marca = self.readme.stat().st_mtime_ns
        inode = self.readme.stat().st_ino
        codigo, out, _ = self.rodar("--apply")
        self.assertIn("fichas atualizadas: 0  iguais: 1", out)
        self.assertEqual((self.readme.stat().st_mtime_ns, self.readme.stat().st_ino), (marca, inode))

    def test_o_arquivo_pula_o_arquivo_morto(self):
        # o id 4 também está em _arquivo/velho e isso não conta como duplicado
        self.readme.write_text(README_DONO.replace("outra:", "bookorbit_id: 4\noutra:"))
        codigo, _, err = self.rodar("--apply")
        self.assertEqual(codigo, 0, err)

    def test_cria_a_pasta_com_readme_e_book(self):
        self.livros.append(livro(id=14, library="Religião", title="Confissões", authors=["Santo Agostinho"]))
        self.det[14] = detalhe(diario=[entrada(body="Livro VIII é o melhor.")])
        codigo, out, _ = self.rodar("--apply", "--livro", "14")
        self.assertEqual(codigo, 0)
        pasta = self.vault / "study" / "religiao" / "confissoes"
        self.assertEqual(sorted(p.name for p in pasta.iterdir()), ["README.md", "book"])
        self.assertEqual(len(list((pasta / "book").glob("*.md"))), 4)
        texto = (pasta / "README.md").read_text()
        self.assertIn("bookorbit_id: 14\n", texto)
        self.assertIn("categoria: religiao\n", texto)
        self.assertIn("## Regras de estudo", texto)
        self.assertIn("Livro VIII é o melhor.", texto)
        self.assertIn("3 capítulo(s)", out)
        self.assertEqual(os.listdir(self.tmp / "estado") and [n for n in os.listdir(self.tmp / "estado") if n not in ("lock", "estado.json")], [])

    def test_nome_ja_existente_recusa_sem_sufixo(self):
        self.livros.append(livro(id=14, library="Religião", title="Confissões"))
        self.det[14] = detalhe()
        (self.vault / "study" / "religiao" / "confissoes").mkdir(parents=True)
        codigo, _, err = self.rodar("--apply", "--livro", "14")
        self.assertEqual(codigo, 1)
        self.assertIn("RECUSADO", err)
        self.assertEqual(sorted(p.name for p in (self.vault / "study" / "religiao").iterdir()), ["confissoes"])

    def test_zero_capitulo_e_erro_do_livro_e_nao_derruba_os_outros(self):
        self.readme.write_text(README_DONO.replace("outra:", "bookorbit_id: 4\noutra:"))
        self.livros.append(livro(id=14, library="Religião", title="Confissões"))
        self.livros.append(livro(id=15, library="Filosofia", title="Outro Livro"))
        self.det.update({14: detalhe(), 15: detalhe()})
        self.capitulos = 0
        codigo, _, err = self.rodar("--apply")
        self.assertEqual(codigo, 1)
        self.assertIn("0 capítulo", err)
        self.assertFalse((self.vault / "study" / "religiao").exists())  # nenhuma pasta pela metade
        self.assertIn("status: reading", self.readme.read_text())  # o livro com pasta foi atualizado mesmo assim
        estado = json.loads((self.tmp / "estado" / "estado.json").read_text())
        self.assertEqual(sorted(estado["falhas"]), ["14", "15"])
        # a falha não se repete a cada rodada, e --livro tenta de novo
        self.capitulos = 2
        _, out, _ = self.rodar("--apply")
        self.assertIn("pulado: a conversão falhou há pouco", out)
        codigo, _, _ = self.rodar("--apply", "--livro", "14")
        self.assertEqual(codigo, 0)
        self.assertTrue((self.vault / "study" / "religiao" / "confissoes" / "book" / "01-x.md").is_file())

    def test_pdf_fora_de_artigos_aguarda_o_epub_e_em_artigos_usa_pdftotext(self):
        pdf = [{"path": "/bibliotecas/X/y.pdf", "format": "pdf"}]
        self.livros.append(livro(id=40, library="Filosofia", title="Breve História", files=pdf))
        self.livros.append(livro(id=1, library="Artigos", title="Attention Is All You Need", files=pdf))
        self.det.update({40: detalhe(), 1: detalhe()})
        feito = []

        def pdf_para_md(arq, destino, titulo):
            feito.append(titulo)
            destino.mkdir(parents=True)
            (destino / "01-x.md").write_text("t")
            return 1

        with mock.patch.object(P, "converter_pdf", pdf_para_md):
            codigo, out, _ = self.rodar("--apply", "--livro", "40", "--livro", "1")
        self.assertEqual(codigo, 0)
        self.assertEqual(feito, ["Attention Is All You Need"])
        self.assertIn("PDF fora de Artigos", out)
        self.assertFalse((self.vault / "study" / "filosofia").exists())
        self.assertTrue((self.vault / "study" / "artigos" / "attention-is-all-you-need" / "README.md").is_file())

    def test_sem_chave_o_dry_run_mostra_o_plano_e_o_apply_recusa(self):
        (self.tmp / "chave").unlink()
        self.readme.write_text(README_DONO.replace("outra:", "bookorbit_id: 4\noutra:"))
        codigo, out, err = self.rodar()
        self.assertEqual(codigo, 0)
        self.assertIn("sem chave", out)
        codigo, _, err = self.rodar("--apply")
        self.assertEqual(codigo, 1)
        self.assertIn("chave de leitura ausente", err)

    def test_id_repetido_em_duas_pastas_e_erro(self):
        for nome in ("a", "b"):
            d = self.vault / "study" / "computacao" / nome
            d.mkdir()
            (d / "README.md").write_text("---\nbookorbit_id: 4\n---\n")
        codigo, _, err = self.rodar("--apply")
        self.assertEqual(codigo, 1)
        self.assertIn("mais de uma pasta", err)


class Pdf(unittest.TestCase):
    def test_pdf_sem_texto_e_zero_capitulo(self):
        with tempfile.TemporaryDirectory() as t, mock.patch("subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="  \f \n", stderr="")
            with self.assertRaises(RuntimeError) as c:
                P.converter_pdf("x.pdf", Path(t) / "book", "T")
            self.assertIn("0 capítulo", str(c.exception))
            self.assertFalse((Path(t) / "book").exists())

    def test_pdf_com_texto(self):
        with tempfile.TemporaryDirectory() as t, mock.patch("subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="palavra " * 40 + "\f" + "outra " * 40, stderr="")
            self.assertEqual(P.converter_pdf("x.pdf", Path(t) / "book", "Meu Artigo"), 1)
            self.assertEqual(sorted(p.name for p in (Path(t) / "book").iterdir()), ["00-index.md", "01-meu-artigo.md"])
            self.assertIn("source: pdf", (Path(t) / "book" / "01-meu-artigo.md").read_text())


if __name__ == "__main__":
    unittest.main()
