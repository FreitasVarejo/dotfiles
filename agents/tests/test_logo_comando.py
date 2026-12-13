"""Aceite do comando `logo` (bash/.local/bin/logo), da task `logos-nos-documentos`: o nome, as variantes, a ordem
das fontes, a chave, o cache e a ficha, os formatos, os códigos de saída, o "não achei", `--offline`,
`--atualizar` e `--lista`. Cobre também a existência da skill `logos`.

O comando roda como processo, pelo caminho do arquivo. As fontes vêm do servidor de teste (LOGO_ESPELHO), que
serve índices pequenos no formato real de cada fonte (agents/tests/fixtures/logo/espelho/) e conta o que recebe;
o cache vai para uma pasta temporária (XDG_DATA_HOME). Nenhum teste vai à internet."""

import base64
import datetime
import hashlib
import json
import os
import re
import sys
import tempfile
import unittest
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures" / "logo"))
import apoio_logo as A  # noqa: E402

FONTES = ("gilbarbara", "devicon", "simple-icons")


class Base(unittest.TestCase):
    def setUp(self):
        self.p = A.Pastas()
        self.addCleanup(self.p.limpar)
        self.esp = A.Servidor(A.rotas_do_espelho())
        self.addCleanup(self.esp.parar)

    def logo(self, *args, **kw):
        return A.rodar(*args, xdg=self.p.xdg, espelho=self.esp.url, **kw)

    def achar(self, *args):
        """Roda o comando no formato padrão (caminho) e devolve (caminho, ficha)."""
        r = self.logo(*args)
        self.assertEqual(r.returncode, 0, f"logo {args}: código {r.returncode}; stderr: {r.stderr}")
        linhas = r.stdout.splitlines()
        self.assertEqual(len(linhas), 1, f"o caminho sai numa linha: {r.stdout!r}")
        caminho = Path(linhas[0])
        self.assertTrue(caminho.is_absolute(), caminho)
        self.assertTrue(caminho.is_file(), caminho)
        ficha_arq = caminho.with_suffix(".json")
        self.assertTrue(ficha_arq.is_file(), f"a ficha fica ao lado do arquivo: {ficha_arq}")
        return caminho, json.loads(ficha_arq.read_text(encoding="utf-8"))

    def nao_achar(self, *args, codigo=1):
        r = self.logo(*args)
        self.assertEqual(r.returncode, codigo, f"logo {args}: stdout {r.stdout!r}; stderr {r.stderr!r}")
        self.assertEqual(r.stdout, "", "em 1, 2 e 3 a saída padrão fica vazia")
        self.assertTrue(r.stderr.strip(), "a mensagem vai para a saída de erro")
        return r

    def url(self, caminho):
        return f"{self.esp.url}/{caminho}"

    def assertUrl(self, url, caminho):
        self.assertEqual(urllib.parse.unquote(url), self.url(caminho))

    def nada_guardado(self, variante="cor"):
        pasta = self.p.cache / variante
        self.assertEqual(sorted(pasta.iterdir()) if pasta.is_dir() else [], [],
                         f"'não achei' não é guardado em {variante}/")


class Interface(Base):
    def test_arquivo_executavel_com_a_primeira_linha_da_spec(self):
        A.conferir_comando()
        primeira = A.COMANDO.read_text(encoding="utf-8").splitlines()[0]
        self.assertEqual(primeira, "#!/usr/bin/env -S python3 -I")

    def test_roda_isolado_sem_ler_PYTHONPATH(self):
        plantado = self.p.raiz / "plantado"
        plantado.mkdir()
        marca = self.p.raiz / "marca"
        (plantado / "sitecustomize.py").write_text(f"open({str(marca)!r}, 'w').write('importou')\n")
        env = A.ambiente(self.p.xdg, self.esp.url, PYTHONPATH=str(plantado))
        r = A.rodar("--help", xdg=self.p.xdg, env=env, cwd=str(plantado))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(marca.exists(), "o comando leu o PYTHONPATH: não roda com -I (sys.flags.isolated != 1)")

    def test_help_sai_0_e_mostra_as_opcoes(self):
        r = self.logo("--help")
        self.assertEqual(r.returncode, 0, r.stderr)
        for opcao in ("--variante", "--formato", "--offline", "--atualizar", "--lista"):
            self.assertIn(opcao, r.stdout)

    def test_uso_errado_sai_2_com_saida_vazia(self):
        casos = [
            (),
            ("Docker", "--variante", "roxo"),
            ("Docker", "--formato", "xml"),
            ("Docker", "--nao-existe"),
            ("Docker", "--variante"),
        ]
        for args in casos:
            with self.subTest(args=args):
                self.nao_achar(*args, codigo=2)
        self.nada_guardado()


class OrdemDasFontesCor(Base):
    def test_gilbarbara_primeiro_e_o_arquivo_icon(self):
        caminho, f = self.achar("Docker")
        self.assertEqual(caminho, self.p.cache / "cor" / "docker.svg")
        self.assertEqual(f["fonte"], "gilbarbara")
        self.assertUrl(f["url"], f"{A.GIL}/logos/docker-icon.svg")

    def test_gilbarbara_o_primeiro_que_termina_em_icon(self):
        _, f = self.achar("Ordem")
        self.assertUrl(f["url"], f"{A.GIL}/logos/ordem-icon.svg")

    def test_gilbarbara_sem_icon_fica_com_o_primeiro(self):
        _, f = self.achar("AWS")
        self.assertEqual(f["fonte"], "gilbarbara")
        self.assertUrl(f["url"], f"{A.GIL}/logos/aws.svg")

    def test_gilbarbara_arquivo_que_nao_leva_o_shortname(self):
        _, f = self.achar("DigitalOcean")
        self.assertUrl(f["url"], f"{A.GIL}/logos/digital-ocean-icon.svg")

    def test_devicon_original(self):
        _, f = self.achar("C#")
        self.assertEqual(f["fonte"], "devicon")
        self.assertUrl(f["url"], f"{A.DEV}/icons/csharp/csharp-original.svg")

    def test_devicon_plain_quando_nao_ha_original(self):
        _, f = self.achar(".NET")
        self.assertEqual(f["fonte"], "devicon")
        self.assertUrl(f["url"], f"{A.DEV}/icons/dot-net/dot-net-plain.svg")

    def test_devicon_nunca_wordmark_nem_line(self):
        self.nao_achar("soline")
        _, f = self.achar("Linha e Simple")
        self.assertEqual(f["fonte"], "simple-icons")
        pedidos = [c for c in self.esp.caminhos() if "/icons/" in c and c.startswith(f"/{A.DEV}/")]
        self.assertEqual([c for c in pedidos if "wordmark" in c or c.endswith("-line.svg")], [])

    def test_simple_icons_tingido_com_o_hex_da_entrada(self):
        caminho, f = self.achar("Traefik Proxy")
        self.assertEqual(f["fonte"], "simple-icons")
        self.assertUrl(f["url"], f"{A.SI}/icons/traefikproxy.svg")
        self.assertEqual(f["tingido"].lstrip("#").upper(), "24A1C1")
        raiz = ET.fromstring(caminho.read_bytes())
        self.assertEqual(raiz.get("fill", "").lower(), "#24a1c1")

    def test_so_baixa_o_indice_que_precisa(self):
        self.achar("Docker")
        caminhos = self.esp.caminhos()
        self.assertIn(A.INDICES["gilbarbara"], caminhos)
        self.assertNotIn(A.INDICES["devicon"], caminhos, "o gilbarbara respondeu: o índice do devicon não era preciso")
        self.assertNotIn(A.INDICES["simple-icons"], caminhos)


class ArquivoLargo(Base):
    def test_largo_passa_para_a_fonte_seguinte(self):
        _, f = self.achar("Largona")
        self.assertEqual(f["fonte"], "devicon")
        self.assertUrl(f["url"], f"{A.DEV}/icons/largona/largona-original.svg")

    def test_largo_nas_duas_primeiras_vai_ao_simple_icons(self):
        _, f = self.achar("Duplalarga")
        self.assertEqual(f["fonte"], "simple-icons")

    def test_largo_sem_alternativa_fica_com_o_largo(self):
        _, f = self.achar("Faixa")
        self.assertEqual(f["fonte"], "gilbarbara")
        self.assertUrl(f["url"], f"{A.GIL}/logos/faixa.svg")

    def test_exatamente_2_5_vezes_nao_e_largo(self):
        _, f = self.achar("Limite")
        self.assertEqual(f["fonte"], "gilbarbara")
        self.assertUrl(f["url"], f"{A.GIL}/logos/limite.svg")


class VarianteMono(Base):
    def conferir_tinta(self, caminho):
        raiz = ET.fromstring(caminho.read_bytes())
        self.assertEqual(raiz.get("fill", "").lower(), A.TINTA, "a raiz ganha fill com a tinta")
        for el in raiz.iter():
            for attr in ("fill", "stroke"):
                v = el.get(attr)
                if v is not None and v.lower() != "none":
                    self.assertEqual(v.lower(), A.TINTA, f"{attr} de {A.localname(el.tag)}")
        return raiz

    def test_simple_icons_primeiro(self):
        caminho, f = self.achar("Docker", "--variante", "mono")
        self.assertEqual(caminho, self.p.cache / "mono" / "docker.svg")
        self.assertEqual(f["fonte"], "simple-icons")
        self.assertEqual(f["variante"], "mono")
        self.assertUrl(f["url"], f"{A.SI}/icons/docker.svg")
        self.assertEqual(f["diretrizes"], "https://docker.localhost/diretrizes")
        self.conferir_tinta(caminho)

    def test_devicon_plain_com_toda_cor_trocada_pela_tinta(self):
        caminho, f = self.achar("C#", "--variante", "mono")
        self.assertEqual(f["fonte"], "devicon")
        self.assertUrl(f["url"], f"{A.DEV}/icons/csharp/csharp-plain.svg")
        raiz = self.conferir_tinta(caminho)
        circulo = next(e for e in raiz.iter() if A.localname(e.tag) == "circle")
        self.assertEqual(circulo.get("fill"), "none", "fill='none' continua none")
        self.assertEqual(circulo.get("stroke", "").lower(), A.TINTA)
        retangulo = next(e for e in raiz.iter() if A.localname(e.tag) == "rect")
        self.assertEqual(retangulo.get("fill", "").lower(), A.TINTA)
        self.assertEqual(retangulo.get("stroke"), "none")

    def test_devicon_mono_e_plain_mesmo_havendo_original(self):
        _, f = self.achar("Postgres", "--variante", "mono")
        self.assertUrl(f["url"], f"{A.DEV}/icons/postgresql/postgresql-plain.svg")

    def test_gilbarbara_nao_entra_e_a_mensagem_diz_que_ha_em_cor(self):
        r = self.nao_achar("Só Cor", "--variante", "mono")
        self.assertRegex(r.stderr, r"\bcor\b", "o logo existe na outra variante: a mensagem diz")
        self.nada_guardado("mono")

    def test_devicon_so_com_original_nao_serve_a_mono(self):
        r = self.nao_achar("soorig", "--variante", "mono")
        self.assertRegex(r.stderr, r"\bcor\b")
        self.nada_guardado("mono")

    def test_mensagem_da_mono_diz_variante_e_onde_procurou(self):
        r = self.nao_achar("Nada Disso", "--variante", "mono")
        self.assertIn("Nada Disso", r.stderr)
        self.assertIn("mono", r.stderr)
        for fonte in ("simple-icons", "devicon"):
            self.assertIn(fonte, r.stderr)


class Chave(Base):
    def test_chave_do_pedido_e_o_nome_do_arquivo(self):
        casos = [
            ("C#", "csharp", "devicon"),
            (".NET", "dotnet", "devicon"),
            ("Node.js", "nodedotjs", "gilbarbara"),
            ("C++", "cplusplus", "devicon"),
            ("Raspberry Pi", "raspberrypi", "gilbarbara"),
            ("AT&T", "atandt", "devicon"),
            ("Café", "cafe", "devicon"),
        ]
        for pedido, chave, fonte in casos:
            with self.subTest(pedido=pedido):
                caminho, f = self.achar(pedido)
                self.assertEqual(caminho, self.p.cache / "cor" / f"{chave}.svg")
                self.assertEqual(f["chave"], chave)
                self.assertEqual(f["pedido"], pedido)
                self.assertEqual(f["fonte"], fonte)

    def test_chave_solta_casa_sem_o_ponto(self):
        caminho, f = self.achar("Vue.js")
        self.assertEqual(caminho, self.p.cache / "cor" / "vuedotjs.svg")
        self.assertUrl(f["url"], f"{A.DEV}/icons/vuejs/vuejs-original.svg")

    def test_chave_solta_nao_vale_com_mais_cerquilha_ou_ponto_no_comeco(self):
        self.nao_achar(".Foo")      # "foo" existe no devicon; ".Foo" não tem chave solta
        self.nao_achar("Ab.c+")     # "abcplus" existe no devicon; com "+" não há chave solta
        self.nao_achar("ENV")       # ".ENV" (simple-icons) começa por ponto: não tem chave solta
        self.nada_guardado()

    def test_nomes_de_cada_entrada(self):
        casos = [
            ("Postgres", "devicon", f"{A.DEV}/icons/postgresql/postgresql-original.svg"),        # altnames
            ("elasticsearch", "gilbarbara", f"{A.GIL}/logos/elasticsearch.svg"),                 # shortname
            ("VS Code", "simple-icons", f"{A.SI}/icons/visualstudiocode.svg"),                   # aliases.aka
            ("Elastic Cloud", "simple-icons", f"{A.SI}/icons/elasticstack.svg"),                 # aliases.dup[].title
            ("Exemplo Localizado", "simple-icons", f"{A.SI}/icons/exemplolocal.svg"),            # aliases.loc
            (".ENV", "simple-icons", f"{A.SI}/icons/dotenv.svg"),                                # title
        ]
        for pedido, fonte, caminho in casos:
            with self.subTest(pedido=pedido):
                _, f = self.achar(pedido)
                self.assertEqual(f["fonte"], fonte)
                self.assertUrl(f["url"], caminho)

    def test_mesma_chave_e_o_mesmo_arquivo_sem_rede(self):
        primeiro, _ = self.achar("Docker")
        self.esp.limpar()
        for pedido in ("DOCKER", "docker", " Docker "):
            with self.subTest(pedido=pedido):
                caminho, _ = self.achar(pedido)
                self.assertEqual(caminho, primeiro)
        self.assertEqual(self.esp.recebidas, [])


class NaoAchou(Base):
    def test_pedaco_de_nome_nao_vira_outro_logo(self):
        for pedido in ("Traefik", "Dock", "Docker Compose", "Grafo"):
            with self.subTest(pedido=pedido):
                self.nao_achar(pedido)
        self.nada_guardado()

    def test_mensagem_diz_o_pedido_a_variante_e_onde_procurou(self):
        r = self.nao_achar("Coisa Nenhuma")
        self.assertIn("Coisa Nenhuma", r.stderr)
        self.assertRegex(r.stderr, r"\bcor\b")
        for fonte in FONTES:
            self.assertIn(fonte, r.stderr)

    def test_parecidos_com_a_fonte(self):
        r = self.nao_achar("Traefik")
        self.assertIn("parecido", r.stderr.lower())
        self.assertIn("Traefik Proxy", r.stderr)
        self.assertIn("simple-icons", r.stderr)

    def test_no_maximo_5_parecidos(self):
        r = self.nao_achar("Grafo")
        nomes = ("Um", "Dois", "Tres", "Quatro", "Cinco", "Seis", "Sete")
        listados = [n for n in nomes if f"Grafo {n}" in r.stderr or f"grafo{n.lower()}" in r.stderr]
        self.assertGreaterEqual(len(listados), 1, r.stderr)
        self.assertLessEqual(len(listados), 5, r.stderr)


class Ficha(Base):
    def hoje(self):
        return {datetime.date.today().isoformat()}

    def conferir_comum(self, caminho, f, pedido, chave, variante):
        self.assertEqual(f["pedido"], pedido)
        self.assertEqual(f["chave"], chave)
        self.assertEqual(f["variante"], variante)
        self.assertEqual(f["aviso"], A.AVISO)
        self.assertRegex(f["data"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual(f["sha256"], hashlib.sha256(caminho.read_bytes()).hexdigest())
        self.assertEqual(f["mime"], "image/svg+xml")
        self.assertEqual(f["arquivo"], caminho.name)
        self.assertEqual(f["limpeza"], [])
        self.assertIn("slug", f)

    def test_ficha_do_gilbarbara(self):
        antes = self.hoje()
        caminho, f = self.achar("Docker")
        self.conferir_comum(caminho, f, "Docker", "docker", "cor")
        self.assertIn(f["data"], antes | self.hoje())
        self.assertEqual(f["fonte"], "gilbarbara")
        self.assertEqual(f["versao"], A.COMMIT_GIL)
        self.assertEqual(f["titulo"], "Docker")
        self.assertEqual(f["licenca"], "CC0-1.0")
        self.assertNotIn("tingido", f, "tingido só quando houve")

    def test_ficha_do_devicon(self):
        caminho, f = self.achar("C#")
        self.conferir_comum(caminho, f, "C#", "csharp", "cor")
        self.assertEqual(f["fonte"], "devicon")
        self.assertEqual(f["versao"], "2.18.0")
        self.assertEqual(f["titulo"], "csharp")
        self.assertEqual(f["licenca"], "MIT")
        self.assertNotIn("tingido", f)

    def test_ficha_do_simple_icons(self):
        caminho, f = self.achar("Traefik Proxy")
        self.conferir_comum(caminho, f, "Traefik Proxy", "traefikproxy", "cor")
        self.assertEqual(f["fonte"], "simple-icons")
        self.assertEqual(f["versao"], "16.41.0")
        self.assertEqual(f["titulo"], "Traefik Proxy")
        self.assertEqual(f["slug"], "traefikproxy")
        self.assertEqual(f["licenca"], "CC0-1.0")

    def test_licenca_da_entrada_do_simple_icons(self):
        _, f = self.achar("Licenciado")
        self.assertEqual(f["licenca"], "CC-BY-4.0")
        self.assertEqual(f["licenca_url"], "https://creativecommons.org/licenses/by/4.0/")


class Formatos(Base):
    def test_caminho_e_o_padrao(self):
        r1 = self.logo("Docker")
        r2 = self.logo("Docker", "--formato", "caminho")
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertEqual(r1.stdout.strip(), str(self.p.cache / "cor" / "docker.svg"))
        self.assertEqual(r2.stdout, r1.stdout)

    def test_data_uri(self):
        caminho, f = self.achar("Docker")
        r = self.logo("Docker", "--formato", "data-uri")
        self.assertEqual(r.returncode, 0, r.stderr)
        linhas = r.stdout.splitlines()
        self.assertEqual(len(linhas), 1)
        prefixo = f"data:{f['mime']};base64,"
        self.assertTrue(linhas[0].startswith(prefixo), linhas[0][:60])
        self.assertEqual(base64.b64decode(linhas[0][len(prefixo):]), caminho.read_bytes())

    def test_img_para_corpo_de_pr(self):
        _, f = self.achar("Docker")
        r = self.logo("Docker", "--formato", "img")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), f'<img src="{f["url"]}" alt="{f["titulo"]}" height="20">')

    def test_json_e_a_ficha(self):
        _, f = self.achar("C#")
        r = self.logo("C#", "--formato", "json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), f)


class Cache(Base):
    def test_pastas_e_nomes_do_cache(self):
        self.nao_achar("Coisa Nenhuma")   # precisa dos três índices
        self.achar("Docker")
        self.achar("Docker", "--variante", "mono")
        self.assertEqual(A.arquivos_do_cache(self.p.cache), sorted([
            f"indices/gilbarbara@{A.COMMIT_GIL}.json",
            "indices/devicon@2.18.0.json",
            "indices/simple-icons@16.41.0.json",
            "cor/docker.json", "cor/docker.svg",
            "mono/docker.json", "mono/docker.svg",
        ]))
        for f in (self.p.cache / "indices").iterdir():
            json.loads(f.read_text(encoding="utf-8"))

    def test_cada_indice_baixado_uma_vez(self):
        for pedido in ("Docker", "C#", "Traefik Proxy", "Coisa Nenhuma", "Outra Coisa"):
            self.logo(pedido)
        caminhos = self.esp.caminhos()
        for fonte, indice in A.INDICES.items():
            self.assertEqual(caminhos.count(indice), 1, fonte)

    def test_segundo_pedido_responde_do_cache_sem_rede(self):
        primeiro = self.logo("Docker")
        self.esp.limpar()
        segundo = self.logo("Docker")
        self.assertEqual(segundo.returncode, 0, segundo.stderr)
        self.assertEqual(segundo.stdout, primeiro.stdout)
        self.assertEqual(self.esp.recebidas, [])

    def test_atualizar_baixa_de_novo(self):
        caminho, _ = self.achar("Docker")
        self.esp.limpar()
        r = self.logo("Docker", "--atualizar")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), str(caminho))
        self.assertIn(f"/{A.GIL}/logos/docker-icon.svg", self.esp.caminhos())

    def test_troca_atomica_nao_deixa_temporario_e_ficha_anda_com_o_arquivo(self):
        for args in (("Docker",), ("C#",), ("Traefik Proxy",), ("Docker", "--variante", "mono"),
                     ("Coisa Nenhuma",), ("Docker", "--atualizar")):
            self.logo(*args)
        indice = re.compile(r"(gilbarbara@[0-9a-f]{40}|devicon@[0-9.]+|simple-icons@[0-9.]+)\.json")
        for rel in A.arquivos_do_cache(self.p.cache):
            pasta, nome = rel.split("/", 1) if "/" in rel else ("", rel)
            with self.subTest(arquivo=rel):
                self.assertIn(pasta, ("indices", "cor", "mono"), "nada fora das três pastas")
                if pasta == "indices":
                    self.assertRegex(nome, indice)
                    continue
                self.assertRegex(nome, r"^[a-z0-9]+\.(json|svg|png|ico|jpg|gif|webp)$", "sobrou temporário?")
        for variante in ("cor", "mono"):
            for chave, f in A.fichas(self.p.cache, variante).items():
                with self.subTest(variante=variante, chave=chave):
                    arq = self.p.cache / variante / f["arquivo"]
                    self.assertTrue(arq.is_file())
                    self.assertEqual(arq.stem, chave)
                    self.assertEqual(hashlib.sha256(arq.read_bytes()).hexdigest(), f["sha256"])
            pasta = self.p.cache / variante
            if pasta.is_dir():
                for arq in pasta.iterdir():
                    if arq.suffix != ".json":
                        self.assertTrue(arq.with_suffix(".json").is_file(), f"{arq.name} sem ficha")

    def test_nao_achei_nao_e_guardado(self):
        self.nao_achar("Coisa Nenhuma")
        self.nada_guardado()
        self.esp.limpar()
        self.nao_achar("Coisa Nenhuma")
        self.assertTrue(self.esp.recebidas == [] or all(c in A.INDICES.values() for c in self.esp.caminhos()))

    def test_sem_XDG_DATA_HOME_o_cache_fica_em_home_local_share(self):
        env = A.ambiente(self.p.xdg, self.esp.url, XDG_DATA_HOME=None)
        r = A.rodar("Docker", xdg=self.p.xdg, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        casa = Path(env["HOME"])
        self.assertEqual(r.stdout.strip(), str(casa / ".local" / "share" / "logos" / "cor" / "docker.svg"))

    @unittest.skipIf(os.geteuid() == 0, "como root a permissão da pasta não vale")
    def test_cache_sem_permissao_e_codigo_3(self):
        self.p.xdg.chmod(0o500)
        self.nao_achar("Docker", codigo=3)


class Offline(Base):
    def test_offline_responde_do_cache_sem_conexao(self):
        caminho, _ = self.achar("Docker")
        self.esp.limpar()
        r = self.logo("Docker", "--offline")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), str(caminho))
        self.assertEqual(self.esp.recebidas, [])

    def test_offline_com_cache_vazio_nao_abre_conexao(self):
        r = self.logo("Docker", "--offline")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")
        self.assertEqual(self.esp.recebidas, [])
        self.nada_guardado()

    def test_offline_procura_nos_indices_do_cache(self):
        self.nao_achar("Coisa Nenhuma")   # baixa os três índices
        self.esp.limpar()
        self.nao_achar("Outra Coisa", "--offline", codigo=1)
        self.assertEqual(self.esp.recebidas, [])

    def test_offline_nao_baixa_o_arquivo_que_falta(self):
        self.nao_achar("Coisa Nenhuma")
        self.esp.limpar()
        r = self.logo("C#", "--offline")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")
        self.assertEqual(self.esp.recebidas, [])
        self.nada_guardado()


class NaoConseguiuProcurar(Base):
    def test_espelho_que_nao_responde_e_codigo_3(self):
        env = A.ambiente(self.p.xdg, f"http://127.0.0.1:{A.porta_fechada()}/")
        r = A.rodar("Docker", xdg=self.p.xdg, env=env)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertTrue(r.stderr.strip())
        self.nada_guardado()

    def test_fontes_fora_do_ar_e_codigo_3(self):
        for indice in A.INDICES.values():
            self.esp.rotas[indice] = A.rota("fora do ar", "text/plain", status=503)
        self.nao_achar("Docker", codigo=3)
        self.nada_guardado()


class Lista(Base):
    def test_uma_linha_por_arquivo_com_variante_chave_fonte_e_pedido(self):
        self.achar("Docker")
        self.achar("C#")
        self.achar("Docker", "--variante", "mono")
        self.esp.limpar()
        r = self.logo("--lista")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.esp.recebidas, [])
        linhas = [l for l in r.stdout.splitlines() if l.strip()]
        self.assertEqual(len(linhas), 3, r.stdout)
        esperadas = [("cor", "docker", "gilbarbara", "Docker"), ("cor", "csharp", "devicon", "C#"),
                     ("mono", "docker", "simple-icons", "Docker")]
        for campos in esperadas:
            padrao = r"\b" + r"\b.*".join(re.escape(c) for c in campos[:3]) + r"\b.*" + re.escape(campos[3])
            with self.subTest(campos=campos):
                self.assertTrue(any(re.search(padrao, l) for l in linhas), f"{campos} em {linhas}")


class SkillLogos(unittest.TestCase):
    def test_skill_existe_com_front_matter(self):
        skill = A.REPO / "agents" / "skills" / "logos" / "SKILL.md"
        self.assertTrue(skill.is_file(), f"{skill} não existe")
        texto = skill.read_text(encoding="utf-8")
        m = re.match(r"---\n(.*?)\n---\n", texto, re.S)
        self.assertIsNotNone(m, "SKILL.md começa pelo front matter")
        self.assertRegex(m.group(1), r"(?m)^name: logos\s*$")
        self.assertRegex(m.group(1), r"(?m)^description: \S")


if __name__ == "__main__":
    unittest.main()
