"""A camada de grade do gerador da skill diagrama-de-arquitetura: o agente declara raia e coluna, o
gerador calcula as coordenadas. Cobre as medidas de coluna e raia, o span, a rota pelos vãos, as
fronteiras por membros (inclusive o erro de peça intrusa) e o vão que cresce sozinho até caber o que passa
por ele. Cobre também o traço declarado (o par (estilo, cor) que não repete um fixo, o nome único) e a
legenda, que sai do que a cena usou: sem lista mostra exatamente os tipos desenhados, e com lista exige
exatamente esses. Cobre também os cinco papéis fixos de módulo e o papel declarado para estado e etapa (contorno
que separa sem a cor, recusas, legenda)."""

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
GERADOR = Path(__file__).resolve().parents[1] / "skills" / "diagrama-de-arquitetura" / "gerador.py"
spec = importlib.util.spec_from_file_location("gerador_diagrama", GERADOR)
rf = importlib.util.module_from_spec(spec)
sys.modules["gerador_diagrama"] = rf
spec.loader.exec_module(rf)


def nova(**kw):
    d = rf.Doc()
    return d, rf.Grade(d, **kw)


def retos(pts):
    """Todo segmento da polilinha é horizontal ou vertical."""
    return all(abs(a[0] - b[0]) < 0.01 or abs(a[1] - b[1]) < 0.01 for a, b in zip(pts, pts[1:]))


def pontos(seta):
    return [(seta["x"] + px, seta["y"] + py) for px, py in seta["points"]]


class TamanhoDaGrade(unittest.TestCase):
    def test_coluna_tem_a_largura_da_maior_peca(self):
        d, g = nova(vao_col=100)
        pequena = g.peca(rf.componente, 1, 1, rotulo="a", w=80, h=40)
        grande = g.peca(rf.componente, 2, 1, rotulo="b", w=200, h=40)
        vizinha = g.peca(rf.componente, 1, 2, rotulo="c", w=80, h=40)
        g.montar()
        self.assertEqual(g.larg[0], 200)
        # as duas da coluna 1 ficam centradas nela; a coluna 2 começa depois do vão
        self.assertAlmostEqual(pequena.caixa[0] + 40, grande.caixa[0] + 100)
        self.assertAlmostEqual(vizinha.caixa[0], g.x + 200 + 100)

    def test_raia_tem_a_altura_da_maior_peca(self):
        d, g = nova(vao_raia=70)
        g.peca(rf.componente, 1, 1, rotulo="a", w=80, h=40)
        alta = g.peca(rf.componente, 1, 2, rotulo="b", w=80, h=120)
        baixa = g.peca(rf.componente, 2, 1, rotulo="c", w=80, h=40)
        g.montar()
        self.assertEqual(g.alt[0], 120)
        self.assertAlmostEqual(baixa.caixa[1], alta.caixa[1] + 120 + 70)

    def test_span_estica_a_peca_e_nao_conta_para_a_coluna(self):
        d, g = nova(vao_col=100)
        a = g.peca(rf.componente, 2, 1, rotulo="a", w=100, h=40)
        b = g.peca(rf.componente, 2, 2, rotulo="b", w=100, h=40)
        larga = g.peca(rf.servico, 1, 1, span=2, rotulo="larga", w=150)
        g.montar()
        self.assertEqual(g.larg, [100, 100])      # a larga não conta: nem os 150 dela alargaram as colunas
        self.assertAlmostEqual(larga.caixa[2], 100 + 100 + 100)  # cobre as duas colunas e o vão
        self.assertAlmostEqual(larga.caixa[0], a.caixa[0])
        self.assertAlmostEqual(larga.caixa[0] + larga.caixa[2], b.caixa[0] + b.caixa[2])

    def test_span_que_nao_cabe_alarga_a_ultima_coluna_em_vez_de_invadir_a_vizinha(self):
        d, g = nova(vao_col=100)
        g.peca(rf.componente, 2, 1, rotulo="a", w=100, h=40)
        g.peca(rf.componente, 2, 2, rotulo="b", w=100, h=40)
        g.peca(rf.componente, 2, 3, rotulo="c", w=100, h=40)
        larga = g.peca(rf.servico, 1, 1, span=2, rotulo="larga", w=500)
        g.montar()
        self.assertEqual(g.larg, [100, 300, 100])
        self.assertAlmostEqual(larga.caixa[2], 500)

    def test_peca_sem_span_fica_centrada_com_o_tamanho_padrao(self):
        d, g = nova()
        g.peca(rf.componente, 1, 1, rotulo="larga", w=300, h=60)
        p = g.peca(rf.estado_inicial, 2, 1)
        g.montar()
        self.assertEqual(p.caixa[2:], (26, 26))
        self.assertAlmostEqual(p.caixa[0] + 13, g.x + 150)

    def test_rotulo_grande_faz_a_peca_crescer_so_ate_caber(self):
        d, g = nova()
        p = g.peca(rf.servico, 1, 1, rotulo="um rótulo bem comprido para caber (~/docker/network)")
        q = g.peca(rf.servico, 2, 1, rotulo="x")
        g.montar()
        self.assertGreater(p.caixa[2], 120)
        self.assertEqual(q.caixa[2], 120)

    def test_anotacao_ocupa_celula_e_quebra_no_span(self):
        d, g = nova()
        a = g.peca(rf.componente, 2, 1, rotulo="a", w=100, h=40)
        g.peca(rf.componente, 2, 2, rotulo="b", w=100, h=40)
        nota = g.peca(rf.anotacao, 1, 1, span=2, texto="palavra " * 40)
        g.montar()
        self.assertLessEqual(nota.caixa[2], g.larg[0] + g.vaos_col[0] + g.larg[1])
        self.assertGreater(nota.caixa[3], 20)  # quebrou em várias linhas
        self.assertLess(nota.caixa[1], a.caixa[1])

    def test_celula_repetida_e_erro_com_os_nomes(self):
        d, g = nova()
        g.peca(rf.componente, 1, 1, rotulo="um")
        g.peca(rf.componente, 1, 1, rotulo="dois")
        with self.assertRaisesRegex(ValueError, "'um' e 'dois'"):
            g.montar()

    def test_salvar_sem_montar_e_erro(self):
        d, g = nova()
        g.peca(rf.componente, 1, 1, rotulo="a")
        with tempfile.TemporaryDirectory() as t, self.assertRaisesRegex(ValueError, "montar"):
            rf.salvar_cena(d, Path(t) / "x.excalidraw")

    def test_titulo_fica_fora_e_acima_da_grade_e_a_legenda_abaixo(self):
        d, g = nova()
        g.titulo("T", "sub")
        p = g.peca(rf.componente, 1, 1, rotulo="a")
        g.legenda(pos="baixo-dir")
        g.montar()
        textos = {e["text"]: e for e in d.els if e["type"] == "text" and not e["containerId"]}
        self.assertLess(textos["T"]["y"] + textos["T"]["height"], p.caixa[1])
        caixa_legenda = [e for e in d.els if e["type"] == "rectangle" and e["roundness"] and e["width"] > 100][-1]
        self.assertGreater(caixa_legenda["y"], p.caixa[1] + p.caixa[3])


class RotaPelosVaos(unittest.TestCase):
    def test_vao_vira_cotovelos_retos(self):
        pts = rf._ortogonal((0, 100), (500, 100), "s", "s", [("h", 250)])
        self.assertEqual(pts, [(0, 100), (0, 250), (500, 250), (500, 100)])
        pts = rf._ortogonal((0, 0), (400, 300), "e", "w", [("v", 200)])
        self.assertEqual(pts, [(0, 0), (200, 0), (200, 300), (400, 300)])
        self.assertTrue(retos(rf._ortogonal((0, 0), (400, 300), "e", "w", [("v", 100), ("h", 150), ("v", 300)])))

    def test_vaos_seguidos_da_mesma_direcao_sao_erro(self):
        with self.assertRaisesRegex(ValueError, "alterna"):
            rf._ortogonal((0, 0), (400, 300), "e", "w", [("v", 100), ("v", 300)])

    def test_seta_pelo_vao_entre_raias_passa_no_meio_do_vao(self):
        d, g = nova(vao_raia=100)
        a = g.peca(rf.servico, 1, 1, rotulo="A")
        g.peca(rf.servico, 1, 2, rotulo="B")
        c = g.peca(rf.servico, 1, 3, rotulo="C")
        g.peca(rf.servico, 2, 2, rotulo="X")
        rf.sincrono(d, a, c, pelo=[rf.vao_raias(1, 2)])
        g.montar()
        seta = [e for e in d.els if e["type"] == "arrow"][0]
        pts = pontos(seta)
        meio = g.ys[0] + g.alt[0] + 50
        self.assertTrue(retos(pts))
        self.assertEqual(len(pts), 4)
        self.assertAlmostEqual(pts[1][1], meio)
        self.assertAlmostEqual(pts[2][1], meio)
        self.assertEqual(seta["startBinding"]["elementId"], a.el["id"])   # presa às duas peças
        self.assertEqual(seta["endBinding"]["elementId"], c.el["id"])

    def test_seta_pelo_vao_entre_colunas_escolhe_os_lados_sozinha(self):
        d, g = nova(vao_col=120)
        a = g.peca(rf.servico, 1, 1, rotulo="A")
        g.peca(rf.servico, 2, 1, rotulo="Y")
        b = g.peca(rf.servico, 2, 2, rotulo="B")
        rf.sincrono(d, a, b, pelo=[rf.vao_cols(1, 2)])
        g.montar()
        pts = pontos([e for e in d.els if e["type"] == "arrow"][0])
        self.assertTrue(retos(pts))
        self.assertAlmostEqual(pts[1][0], g.xs[0] + g.larg[0] + 60)   # desce pelo meio do vão

    def test_duas_setas_no_mesmo_vao_se_afastam_pela_ordem(self):
        d, g = nova(vao_col=120)
        a = g.peca(rf.servico, 1, 1, rotulo="A")
        b = g.peca(rf.servico, 2, 2, rotulo="B")
        rf.sincrono(d, a, b, pelo=[rf.vao_cols(1, 2)])
        rf.sincrono(d, a, b, pelo=[rf.vao_cols(1, 2)])
        g.montar()
        setas = [e for e in d.els if e["type"] == "arrow"]
        x1, x2 = pontos(setas[0])[1][0], pontos(setas[1])[1][0]
        self.assertAlmostEqual(x2 - x1, rf.DESLOC_VAO)

    def test_vao_que_nao_existe_ou_nao_e_vizinho_e_erro(self):
        d, g = nova()
        a = g.peca(rf.servico, 1, 1, rotulo="A")
        b = g.peca(rf.servico, 2, 2, rotulo="B")
        rf.sincrono(d, a, b, pelo=[rf.vao_cols(1, 3)])
        with self.assertRaisesRegex(ValueError, "vão inválido"):
            g.montar()

    def test_uma_fracao_so_deixa_a_seta_reta_se_cabe(self):
        d = rf.Doc()
        a = d.retangulo(0, 0, 400, 50)
        b = d.retangulo(100, 200, 100, 50)
        rf.sincrono(d, a, b, para=("n", 0.5))
        pts = pontos([e for e in d.els if e["type"] == "arrow"][0])
        self.assertEqual(len(pts), 2)
        self.assertAlmostEqual(pts[0][0], pts[1][0])


class Fronteiras(unittest.TestCase):
    def montar_quatro(self):
        """a b / c d, em duas raias e duas colunas, sem vão entre as setas que importe."""
        d, g = nova(vao_col=100, vao_raia=100)
        ps = {n: g.peca(rf.componente, r, c, rotulo=n, w=100, h=40) for n, r, c in
              (("a", 1, 1), ("b", 1, 2), ("c", 2, 1), ("d", 2, 2))}
        return d, g, ps

    def test_retangulo_sai_das_celulas_dos_membros_mais_a_margem(self):
        d, g, ps = self.montar_quatro()
        f = g.fronteira(rf.quantum, [ps["a"], ps["b"]], "")
        g.montar()
        x, y, w, h = f.rect
        m = g.margem
        self.assertAlmostEqual(x, g.xs[0] - m)
        self.assertAlmostEqual(w, 100 + 100 + 100 + 2 * m)           # duas colunas e o vão entre elas
        self.assertAlmostEqual(y, g.ys[0] - m)
        self.assertAlmostEqual(h, 40 + 2 * m)

    def test_fronteira_desenha_antes_das_pecas(self):
        d, g, ps = self.montar_quatro()
        g.fronteira(rf.host, list(ps.values()), "H")
        g.montar()
        ordem = [e["id"] for e in d.els]
        self.assertLess(ordem.index(g.fronteiras[0].el["id"]), ordem.index(ps["a"].el["id"]))

    def test_peca_fora_dos_membros_que_cai_dentro_e_erro_com_os_nomes(self):
        d, g, ps = self.montar_quatro()
        g.fronteira(rf.quantum, [ps["a"], ps["d"]], "rede x")   # o retângulo cobre também b e c
        with self.assertRaises(ValueError) as e:
            g.montar()
        msg = str(e.exception)
        self.assertIn("'b'", msg)
        self.assertIn("'rede x'", msg)

    def test_peca_vizinha_fora_do_retangulo_nao_e_intrusa(self):
        d, g, ps = self.montar_quatro()
        g.fronteira(rf.quantum, [ps["a"], ps["b"]], "topo")
        g.fronteira(rf.quantum, [ps["c"], ps["d"]], "base")
        g.montar()   # não levanta

    def test_peca_em_duas_fronteiras_fica_na_intersecao(self):
        d, g = nova(vao_col=100, vao_raia=100)
        a = g.peca(rf.componente, 1, 1, rotulo="a", w=100, h=40)
        api = g.peca(rf.componente, 1, 2, rotulo="api", w=100, h=40)
        b = g.peca(rf.componente, 1, 3, rotulo="b", w=100, h=40)
        f1 = g.fronteira(rf.quantum, [a, api], "proxy_net")
        f2 = g.fronteira(rf.quantum, [api, b], "interna")
        g.montar()
        inter = (max(f1.rect[0], f2.rect[0]), min(f1.rect[0] + f1.rect[2], f2.rect[0] + f2.rect[2]))
        self.assertLess(inter[0], api.caixa[0])
        self.assertGreater(inter[1], api.caixa[0] + api.caixa[2])
        self.assertTrue(rf._cruzam(f1.rect, f2.rect))

    def test_fronteira_aninhada_da_margem_a_mais_ao_que_a_contem(self):
        d, g, ps = self.montar_quatro()
        dentro = g.fronteira(rf.quantum, [ps["a"], ps["b"]], "dentro")
        fora = g.fronteira(rf.host, list(ps.values()), "fora")
        g.montar()
        # o lado esquerdo é dividido: a de fora fica um passo além da de dentro
        self.assertAlmostEqual(dentro.rect[0] - fora.rect[0], rf.PASSO_ANINHADO)
        # o de cima também, e ali cabe o rótulo da de fora
        self.assertGreaterEqual(dentro.rect[1] - fora.rect[1], rf.altura("fora", 16) + 24)
        # embaixo a de dentro não divide lado com a de fora (ela só tem a raia 1)
        self.assertAlmostEqual(fora.margens[3], g.margem)
        # e a de fora é desenhada antes
        ordem = [e["id"] for e in d.els]
        self.assertLess(ordem.index(fora.el["id"]), ordem.index(dentro.el["id"]))

    def test_fronteiras_que_dividem_um_lado_sem_se_conter_nao_se_fundem(self):
        d, g = nova(vao_col=100, vao_raia=100)
        a = g.peca(rf.componente, 1, 1, rotulo="a", w=100, h=40)
        api = g.peca(rf.componente, 1, 2, rotulo="api", w=100, h=40)
        b = g.peca(rf.componente, 1, 3, rotulo="b", w=100, h=40)
        f1 = g.fronteira(rf.quantum, [a, api], "f1")
        f2 = g.fronteira(rf.quantum, [api, b], "f2")
        g.montar()
        topo1, topo2 = f1.rect[1], f2.rect[1]
        self.assertNotAlmostEqual(topo1 + f1.rect[3], topo2 + f2.rect[3])

    def test_fronteira_sem_membro_e_erro(self):
        d, g = nova()
        with self.assertRaisesRegex(ValueError, "sem membros|não tem membros"):
            g.fronteira(rf.quantum, [], "vazia")

    def test_rotulo_embaixo_vai_para_o_fim_da_moldura(self):
        d, g, ps = self.montar_quatro()
        f = g.fronteira(rf.quantum, [ps["a"]], "r", rotulo_em="baixo")
        g.montar()
        rot = [e for e in d.els if e["type"] == "text" and e["containerId"] == f.el["id"]][0]
        self.assertGreater(rot["y"], f.rect[1] + f.rect[3] / 2)


def rotulo_da(d, seta):
    return [e for e in d.els if e["type"] == "text" and e["containerId"] == seta["id"]][0]


def setas(d):
    return [e for e in d.els if e["type"] == "arrow"]


class VaoAutomatico(unittest.TestCase):
    """O vão entre colunas (e entre raias) é medido à parte e cresce até caber o que passa por ele; `vao_col` e
    `vao_raia` são só o mínimo."""

    LONGO = "um rótulo bem comprido de seta"

    def duas_colunas(self, rotulo, **kw):
        d, g = nova(**kw)
        a = g.peca(rf.componente, 1, 1, rotulo="a", w=100, h=40)
        b = g.peca(rf.componente, 1, 2, rotulo="b", w=100, h=40)
        rf.sincrono(d, a, b, rotulo=rotulo)
        return d, g, a, b

    def test_vao_cresce_pelo_rotulo_horizontal(self):
        d, g, a, b = self.duas_colunas(self.LONGO)
        g.montar()
        esperado = rf.largura(self.LONGO, 14) + 2 * rf.FOLGA_ROTULO
        self.assertGreater(esperado, rf.VAO_COL)
        self.assertAlmostEqual(g.vaos_col[0], esperado, places=1)
        self.assertAlmostEqual(b.caixa[0] - (a.caixa[0] + a.caixa[2]), esperado, places=1)
        t = rotulo_da(d, setas(d)[0])
        # o rótulo cabe no vão, com a folga de cada lado
        self.assertGreaterEqual(t["x"] - (a.caixa[0] + a.caixa[2]), rf.FOLGA_ROTULO - 0.5)
        self.assertGreaterEqual(b.caixa[0] - (t["x"] + t["width"]), rf.FOLGA_ROTULO - 0.5)

    def test_vao_cresce_pelo_rotulo_vertical(self):
        d, g = nova()
        a = g.peca(rf.componente, 1, 1, rotulo="a", w=100, h=40)
        b = g.peca(rf.componente, 2, 1, rotulo="b", w=100, h=40)
        rotulo = "um\ndois\ntrês\nquatro"
        rf.sincrono(d, a, b, rotulo=rotulo)
        g.montar()
        esperado = rf.altura(rotulo, 14) + 2 * rf.FOLGA_ROTULO
        self.assertGreater(esperado, rf.VAO_RAIA)
        self.assertAlmostEqual(g.vaos_raia[0], esperado, places=1)
        self.assertEqual(g.vaos_col, [])       # uma coluna só: não há vão entre colunas
        t = rotulo_da(d, setas(d)[0])
        self.assertGreaterEqual(t["y"] - (a.caixa[1] + a.caixa[3]), rf.FOLGA_ROTULO - 0.5)

    def test_rotulo_vertical_nao_alarga_o_vao_entre_colunas(self):
        d, g = nova()
        a = g.peca(rf.componente, 1, 1, rotulo="a", w=100, h=40)
        b = g.peca(rf.componente, 2, 1, rotulo="b", w=100, h=40)
        g.peca(rf.componente, 2, 2, rotulo="c", w=100, h=40)
        rf.sincrono(d, a, b, rotulo=self.LONGO)    # larga, mas a seta é vertical e o rótulo cai no vão entre raias
        g.montar()
        self.assertEqual(g.vaos_col, [rf.VAO_COL])

    def test_dois_vaos_ficam_com_larguras_diferentes(self):
        d, g = nova()
        a = g.peca(rf.componente, 1, 1, rotulo="a", w=100, h=40)
        b = g.peca(rf.componente, 1, 2, rotulo="b", w=100, h=40)
        c = g.peca(rf.componente, 1, 3, rotulo="c", w=100, h=40)
        rf.sincrono(d, a, b, rotulo=self.LONGO)
        rf.sincrono(d, b, c, rotulo="ok")
        g.montar()
        self.assertGreater(g.vaos_col[0], g.vaos_col[1])
        self.assertEqual(g.vaos_col[1], rf.VAO_COL)           # o outro continua no mínimo
        self.assertAlmostEqual(c.caixa[0] - (b.caixa[0] + b.caixa[2]), rf.VAO_COL)

    def test_vaos_entre_raias_tambem_sao_medidos_a_parte(self):
        d, g = nova()
        a = g.peca(rf.componente, 1, 1, rotulo="a", w=100, h=40)
        b = g.peca(rf.componente, 2, 1, rotulo="b", w=100, h=40)
        c = g.peca(rf.componente, 3, 1, rotulo="c", w=100, h=40)
        rf.sincrono(d, a, b, rotulo="um\ndois\ntrês\nquatro")
        rf.sincrono(d, b, c)
        g.montar()
        self.assertGreater(g.vaos_raia[0], rf.VAO_RAIA)
        self.assertEqual(g.vaos_raia[1], rf.VAO_RAIA)

    def test_margem_da_fronteira_entra_na_conta(self):
        d, g, a, b = self.duas_colunas(self.LONGO)
        f = g.fronteira(rf.quantum, [b], "")     # a borda esquerda da moldura cai no vão, a `margem` de b
        g.montar()
        esperado = rf.largura(self.LONGO, 14) + 2 * rf.FOLGA_ROTULO + g.margem
        self.assertAlmostEqual(g.vaos_col[0], esperado, places=1)
        # e o rótulo fica no meio do que sobra entre a peça e a borda, sem encostar nela
        t = rotulo_da(d, setas(d)[0])
        self.assertGreaterEqual(f.rect[0] - (t["x"] + t["width"]), rf.FOLGA_ROTULO - 0.5)
        self.assertGreaterEqual(t["x"] - (a.caixa[0] + a.caixa[2]), rf.FOLGA_ROTULO - 0.5)

    def test_borda_aninhada_soma_o_passo_ao_vao(self):
        d, g, a, b = self.duas_colunas(self.LONGO)
        g.fronteira(rf.quantum, [b], "dentro")
        g.fronteira(rf.host, [a, b], "fora")      # divide o lado esquerdo de `a` e o direito de `b`: fora do vão
        g.montar()
        sem = self.duas_colunas(self.LONGO)
        sem[1].fronteira(rf.quantum, [sem[3]], "dentro")
        sem[1].montar()
        self.assertAlmostEqual(g.vaos_col[0], sem[1].vaos_col[0], places=1)   # a de fora não passa por este vão

    def test_borda_do_topo_com_rotulo_pesa_no_vao_entre_raias(self):
        d, g = nova()
        a = g.peca(rf.componente, 1, 1, rotulo="a", w=100, h=40)
        b = g.peca(rf.componente, 2, 1, rotulo="b", w=100, h=40)
        g.fronteira(rf.quantum, [b], "uma rede\ncom rótulo de duas linhas")   # a moldura de b tem a zona do rótulo no topo
        rf.sincrono(d, a, b, rotulo="a\nb\nc\nd")
        g.montar()
        f = g.fronteiras[0]
        t = rotulo_da(d, setas(d)[0])
        self.assertGreaterEqual(f.rect[1] - (t["y"] + t["height"]), rf.FOLGA_ROTULO - 0.5)   # não encosta na borda
        self.assertGreaterEqual(g.vaos_raia[0], rf.altura("a\nb\nc\nd", 14) + 2 * rf.FOLGA_ROTULO + f.margens[1])

    def test_minimo_vale_sem_seta(self):
        d, g = nova()
        g.peca(rf.componente, 1, 1, rotulo="a", w=100, h=40)
        g.peca(rf.componente, 1, 2, rotulo="b", w=100, h=40)
        g.peca(rf.componente, 2, 1, rotulo="c", w=100, h=40)
        g.montar()
        self.assertEqual(g.vaos_col, [rf.VAO_COL])
        self.assertEqual(g.vaos_raia, [rf.VAO_RAIA])

    def test_valor_forcado_e_respeitado(self):
        d, g, a, b = self.duas_colunas("curto", vao_col=300)
        g.montar()
        self.assertEqual(g.vaos_col[0], 300)
        self.assertAlmostEqual(b.caixa[0] - (a.caixa[0] + a.caixa[2]), 300)
        # o rótulo fica no meio do vão
        t = rotulo_da(d, setas(d)[0])
        self.assertAlmostEqual(t["x"] + t["width"] / 2, a.caixa[0] + a.caixa[2] + 150, places=1)

    def test_minimo_menor_que_o_necessario_cede_ao_rotulo(self):
        d, g, a, b = self.duas_colunas(self.LONGO, vao_col=40)
        g.montar()
        self.assertGreater(g.vaos_col[0], 40)

    def test_rotulo_solto_da_forma_entra_na_conta(self):
        d, g = nova(vao_col=40)
        g.peca(rf.componente, 1, 1, rotulo="a", w=100, h=40)
        v = g.peca(rf.volume, 1, 2, rotulo="uma pasta com nome comprido", pos_rotulo="esq")
        g.montar()
        texto = [e for e in d.els if e["type"] == "text" and e["text"].startswith("uma pasta")][0]
        self.assertGreaterEqual(texto["x"], g.xs[0] + g.larg[0] - 0.5)    # o texto não invade a coluna da esquerda
        self.assertGreaterEqual(g.vaos_col[0], rf.largura("uma pasta com nome comprido", 14) + 6 - 0.5)
        self.assertLess(texto["x"] + texto["width"], v.caixa[0])

    def test_rotulo_solto_e_rotulo_de_seta_em_alturas_diferentes_nao_se_somam(self):
        d, g = nova()
        a = g.peca(rf.componente, 1, 1, rotulo="a", w=100, h=40)
        b = g.peca(rf.componente, 1, 2, rotulo="b", w=100, h=40)
        g.peca(rf.componente, 2, 1, rotulo="c", w=100, h=40)
        g.peca(rf.volume, 2, 2, rotulo="uma pasta com nome comprido", pos_rotulo="esq")
        rf.sincrono(d, a, b, rotulo=self.LONGO)
        g.montar()
        esperado = max(rf.largura(self.LONGO, 14) + 2 * rf.FOLGA_ROTULO, rf.largura("uma pasta com nome comprido", 14) + 6)
        self.assertAlmostEqual(g.vaos_col[0], esperado, places=1)

    def test_rotulo_so_conta_no_vao_em_que_cai(self):
        d, g = nova()
        a = g.peca(rf.componente, 1, 1, rotulo="a", w=100, h=40)
        g.peca(rf.componente, 2, 2, rotulo="vazia", w=100, h=40)
        c = g.peca(rf.componente, 1, 3, rotulo="c", w=100, h=40)
        rf.sincrono(d, a, c, rotulo=self.LONGO)    # reta por cima da coluna 2: o rótulo cai no meio dela, não num vão
        g.montar()
        self.assertEqual(g.vaos_col, [rf.VAO_COL, rf.VAO_COL])
        t = rotulo_da(d, setas(d)[0])
        self.assertAlmostEqual(t["x"] + t["width"] / 2, g.xs[1] + g.larg[1] / 2, places=1)

    def test_rotulo_de_seta_pelo_vao_conta_no_vao_em_que_cai(self):
        d, g = nova()
        a = g.peca(rf.componente, 1, 1, rotulo="a", w=100, h=40)
        b = g.peca(rf.componente, 2, 2, rotulo="b", w=100, h=40)
        rf.sincrono(d, a, b, rotulo=self.LONGO, pelo=[rf.vao_cols(1, 2)])
        g.montar()
        t = rotulo_da(d, setas(d)[0])
        k = g._vao_em("cols", t["x"] + t["width"] / 2)
        self.assertEqual(k, 1)
        self.assertGreaterEqual(g.vaos_col[0], t["width"] + 2 * rf.FOLGA_ROTULO - 0.5)

    def test_rotulo_da_seta_reta_fica_no_meio_do_vao_mesmo_com_peca_estreita(self):
        d, g = nova()
        larga = g.peca(rf.componente, 2, 1, rotulo="larga", w=300, h=40)
        a = g.peca(rf.componente, 1, 1, rotulo="a", w=60, h=40)    # estreita na coluna de 300
        b = g.peca(rf.componente, 1, 2, rotulo="b", w=60, h=40)
        rf.sincrono(d, a, b, rotulo="oi")
        g.montar()
        del larga
        t = rotulo_da(d, setas(d)[0])
        self.assertAlmostEqual(t["x"] + t["width"] / 2, g.xs[0] + g.larg[0] + g.vaos_col[0] / 2, places=1)
        self.assertEqual(len(setas(d)[0]["points"]), 3)       # o ponto a mais, alinhado, que prende o rótulo ali
        self.assertTrue(retos(pontos(setas(d)[0])))

    def test_seta_pelo_vao_passa_no_meio_da_parte_livre(self):
        d, g = nova(vao_raia=100)
        a = g.peca(rf.servico, 1, 1, rotulo="A")
        g.peca(rf.servico, 1, 2, rotulo="B")
        c = g.peca(rf.servico, 1, 3, rotulo="C")
        x = g.peca(rf.servico, 2, 2, rotulo="X")
        g.fronteira(rf.quantum, [x], "rede")   # a moldura de X tem a zona do rótulo no topo: invade o vão
        rf.sincrono(d, a, c, pelo=[rf.vao_raias(1, 2)])
        g.montar()
        f = g.fronteiras[0]
        pts = pontos(setas(d)[0])
        ini, fim = g.ys[0] + g.alt[0], g.ys[1]
        self.assertAlmostEqual(pts[1][1], (ini + f.rect[1]) / 2)   # entre a borda de cima do vão e a da moldura
        self.assertLess(pts[1][1], (ini + fim) / 2)

    def test_conta_converge_e_o_resultado_e_o_mesmo_se_montar_de_novo(self):
        def uma():
            d, g, a, b = self.duas_colunas(self.LONGO)
            g.fronteira(rf.quantum, [a, b], "x")
            g.montar()
            return g.vaos_col, [e["x"] for e in d.els]
        self.assertEqual(uma(), uma())

    def test_scratch_nao_suja_o_doc(self):
        d, g, a, b = self.duas_colunas(self.LONGO)
        n = d.n
        g.montar()
        ids = [e["id"] for e in d.els]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(d.n, n + len(d.els))          # só o desenho final consumiu ids


class TracoDeclarado(unittest.TestCase):
    def cena(self):
        d, g = nova()
        a = g.peca(rf.servico, 1, 1, rotulo="A")
        b = g.peca(rf.servico, 1, 2, rotulo="B")
        return d, g, a, b

    @staticmethod
    def setas(d):
        return [e for e in d.els if e["type"] == "arrow"]

    @staticmethod
    def textos(d):
        return [e["text"] for e in d.els if e["type"] == "text"]

    def test_os_quatro_fixos_desenham_o_que_a_tabela_declara(self):
        for nome, t in rf.TRACOS_FIXOS.items():
            with self.subTest(nome):
                d = rf.Doc()
                a, b = rf.servico(d, 0, 0), rf.servico(d, 300, 0)
                getattr(rf, nome)(d, a, b)
                seta = self.setas(d)[0]
                self.assertEqual(
                    (seta["strokeStyle"], seta["strokeColor"], seta["strokeWidth"], seta["startArrowhead"],
                     seta["endArrowhead"]),
                    (t["estilo"], t["cor"], t["largura"], t["ini"], t["fim"]))

    def test_a_tabela_tem_so_os_quatro_e_o_bidirecional_e_o_sincrono_com_ponta_dupla(self):
        self.assertEqual(set(rf.TRACOS_FIXOS), {"sincrono", "assincrono", "relacao", "acesso_banco"})
        d = rf.Doc()
        rf.bidirecional(d, rf.servico(d, 0, 0), rf.servico(d, 300, 0))
        seta = self.setas(d)[0]
        t = rf.TRACOS_FIXOS["sincrono"]
        self.assertEqual((seta["strokeStyle"], seta["strokeColor"], seta["strokeWidth"]), (t["estilo"], t["cor"], t["largura"]))
        self.assertEqual((seta["startArrowhead"], seta["endArrowhead"]), ("triangle", "triangle"))

    def test_a_amostra_da_legenda_le_da_mesma_tabela(self):
        for nome in (*rf.TRACOS_FIXOS, "bidirecional"):
            with self.subTest(nome):
                d = rf.Doc()
                v = rf._visual(nome)
                rf._amostra(d, nome, 0, 0)
                seta = self.setas(d)[0]
                self.assertEqual(
                    (seta["strokeStyle"], seta["strokeColor"], seta["startArrowhead"], seta["endArrowhead"]),
                    (v["estilo"], v["cor"], v["ini"], v["fim"]))
                self.assertEqual(seta["strokeWidth"], min(v["largura"], rf.LARGURA_MAX_AMOSTRA))

    def test_traco_declarado_desenha_com_o_proprio_estilo_cor_e_ponta_entre_formas_soltas(self):
        d = rf.Doc()
        t = rf.traco(d, "opcional", "etapa que pode não rodar", estilo="dashed", cor="#2E7D32", ponta="ambas", largura=5)
        a, b = rf.servico(d, 0, 0), rf.servico(d, 300, 0)
        t(d, a, b, rotulo="notifica")
        seta = self.setas(d)[0]
        self.assertEqual((seta["strokeStyle"], seta["strokeColor"], seta["strokeWidth"]), ("dashed", "#2E7D32", 5))
        self.assertEqual((seta["startArrowhead"], seta["endArrowhead"]), ("triangle", "triangle"))
        self.assertEqual(seta["startBinding"]["elementId"], a["id"])
        self.assertIn("notifica", self.textos(d))

    def test_traco_declarado_funciona_com_pecas_da_grade_e_aceita_pelo_de_e_para(self):
        d, g, a, b = self.cena()
        c = g.peca(rf.servico, 2, 1, rotulo="C")
        t = rf.traco(d, "opcional", "etapa que pode não rodar", estilo="dotted", cor=rf.CINZA_SETA, ponta="nenhuma")
        self.assertIsNone(t(d, a, c, rotulo="x", pelo=[rf.vao_raias(1, 2)], de="s", para="n"))
        t(d, a, b, de=("e", 0.3))
        g.montar()
        setas = self.setas(d)
        self.assertEqual(len(setas), 2)
        for s in setas:
            self.assertEqual((s["strokeStyle"], s["strokeColor"], s["endArrowhead"]), ("dotted", rf.CINZA_SETA, None))

    def test_traco_de_outro_doc_nao_se_usa(self):
        d, outro = rf.Doc(), rf.Doc()
        t = rf.traco(d, "opcional", "s", estilo="dotted", cor=rf.CINZA_SETA)
        with self.assertRaisesRegex(ValueError, "outro Doc"):
            t(outro, rf.servico(outro, 0, 0), rf.servico(outro, 300, 0))

    def test_traco_que_repete_um_fixo_falha_dizendo_com_qual_colidiu(self):
        casos = {"sincrono": ("solid", rf.PRETO), "assincrono": ("dotted", rf.PRETO),
                 "relacao": ("dashed", rf.CINZA_SETA), "acesso_banco": ("solid", rf.LARANJA)}
        for fixo, (estilo, cor) in casos.items():
            with self.subTest(fixo):
                with self.assertRaisesRegex(ValueError, f"traço fixo `{fixo}`"):
                    rf.traco(rf.Doc(), "novo", "s", estilo=estilo, cor=cor)

    def test_a_colisao_ignora_maiuscula_da_cor(self):
        with self.assertRaisesRegex(ValueError, "traço fixo `acesso_banco`"):
            rf.traco(rf.Doc(), "novo", "s", estilo="solid", cor=rf.LARANJA.lower())

    def test_mudar_so_o_estilo_ou_so_a_cor_de_um_fixo_basta(self):
        d = rf.Doc()
        rf.traco(d, "a", "s", estilo="dashed", cor=rf.PRETO)
        rf.traco(d, "b", "s", estilo="solid", cor=rf.CINZA_SETA)

    def test_traco_que_repete_outro_declarado_falha(self):
        d = rf.Doc()
        rf.traco(d, "opcional", "s", estilo="dashed", cor="#2E7D32")
        with self.assertRaisesRegex(ValueError, "traço declarado 'opcional'"):
            rf.traco(d, "talvez", "s", estilo="dashed", cor="#2e7d32")

    def test_nome_repetido_e_erro_mesmo_com_outra_caixa(self):
        d = rf.Doc()
        rf.traco(d, "opcional", "s", estilo="dashed", cor="#2E7D32")
        with self.assertRaisesRegex(ValueError, "já foi declarado"):
            rf.traco(d, " Opcional ", "outro sentido", estilo="dotted", cor="#1565C0")

    def test_o_mesmo_nome_em_docs_diferentes_vale(self):
        rf.traco(rf.Doc(), "opcional", "s", estilo="dashed", cor="#2E7D32")
        rf.traco(rf.Doc(), "opcional", "s", estilo="dashed", cor="#2E7D32")

    def test_declaracao_invalida_falha(self):
        d = rf.Doc()
        for kw in (dict(nome="", sentido="s"), dict(nome="x", sentido=" "),
                   dict(nome="x", sentido="s", estilo="wavy"), dict(nome="x", sentido="s", cor="verde"),
                   dict(nome="x", sentido="s", ponta="seta")):
            with self.subTest(kw):
                args = dict(nome="x", sentido="s", estilo="dashed", cor="#2E7D32") | kw
                with self.assertRaises(ValueError):
                    rf.traco(d, args.pop("nome"), args.pop("sentido"), **args)

    def test_legenda_padrao_traz_sozinha_o_traco_usado_com_o_proprio_nome_e_a_amostra(self):
        d, g, a, b = self.cena()
        t = rf.traco(d, "opcional", "etapa que pode não rodar", estilo="dashed", cor="#2E7D32")
        t(d, a, b)
        g.legenda()
        g.montar()
        self.assertIn("opcional", self.textos(d))
        amostras = [s for s in self.setas(d) if s["strokeColor"] == "#2E7D32"]
        self.assertEqual(len(amostras), 2)                   # a seta da cena e a amostra da legenda
        self.assertEqual({s["strokeStyle"] for s in amostras}, {"dashed"})

    def test_traco_declarado_e_nao_usado_nao_entra_na_legenda(self):
        d, g, a, b = self.cena()
        rf.traco(d, "opcional", "s", estilo="dashed", cor="#2E7D32")
        rf.sincrono(d, a, b)
        g.legenda()
        g.montar()
        self.assertNotIn("opcional", self.textos(d))

    def test_legenda_com_lista_aceita_o_traco_sozinho_ou_com_texto(self):
        for item, esperado in ((None, "opcional"), ("Etapa opcional", "Etapa opcional")):
            with self.subTest(item):
                d, g, a, b = self.cena()
                t = rf.traco(d, "opcional", "s", estilo="dashed", cor="#2E7D32")
                t(d, a, b)
                g.legenda([("servico", "Serviço"), t if item is None else (t, item)])
                g.montar()
                self.assertIn(esperado, self.textos(d))

    def test_legenda_com_lista_que_esquece_o_traco_usado_falha_dizendo_qual(self):
        d, g, a, b = self.cena()
        t = rf.traco(d, "opcional", "s", estilo="dashed", cor="#2E7D32")
        rf.traco(d, "nunca usado", "s", estilo="dotted", cor="#1565C0")
        t(d, a, b)
        g.legenda([("servico", "Serviço")])
        with self.assertRaises(ValueError) as erro:
            g.montar()
        self.assertIn("'opcional'", str(erro.exception))
        self.assertNotIn("nunca usado", str(erro.exception))

    def test_legenda_livre_confere_o_traco_usado_ate_a_chamada(self):
        d = rf.Doc()
        a, b = rf.servico(d, 0, 0), rf.servico(d, 300, 0)
        t = rf.traco(d, "opcional", "s", estilo="dashed", cor="#2E7D32")
        rf.legenda(d, 0, 200, [("servico", "Serviço")])       # o traço ainda não foi usado: passa
        t(d, a, b)
        with self.assertRaisesRegex(ValueError, "'opcional'"):
            rf.legenda(d, 0, 400, [("servico", "Serviço")])
        rf.legenda(d, 0, 400, [("servico", "Serviço"), t])
        rf.legenda(d, 0, 600)                                  # sem lista: traz o traço sozinho

    def test_a_legenda_cresce_para_o_traco_novo(self):
        def altura_da_legenda(com_traco):
            d, g, a, b = self.cena()
            rf.sincrono(d, a, b)
            if com_traco:
                rf.traco(d, "opcional", "s", estilo="dashed", cor="#2E7D32")(d, a, b)
            g.legenda()
            g.montar()
            return [e for e in d.els if e["type"] == "rectangle" and e["roundness"] and e["width"] > 100][-1]["height"]
        self.assertEqual(altura_da_legenda(True) - altura_da_legenda(False), 38)


class LegendaDoQueFoiUsado(unittest.TestCase):
    """A legenda sem lista mostra exatamente os tipos que a cena desenhou (traços primeiro, depois as formas);
    com lista, ela tem de trazer exatamente esses."""

    @staticmethod
    def textos(d):
        """Os textos da legenda, na ordem: os que vêm depois do título "Legenda"."""
        ts = [e["text"] for e in d.els if e["type"] == "text"]
        return ts[ts.index("Legenda") + 1:]

    @staticmethod
    def tipos(d, itens=None):
        return [t.nome if isinstance(t, rf.Traco) else t for t, _ in rf._itens_da_legenda(d, itens)]

    def cena(self):
        d, g = nova()
        a = g.peca(rf.servico, 1, 1, rotulo="A")
        b = g.peca(rf.banco, 1, 2, rotulo="B")
        return d, g, a, b

    def test_sem_lista_mostra_exatamente_os_tipos_usados_com_os_textos_de_sempre(self):
        d, g, a, b = self.cena()
        rf.acesso_banco(d, a, b)
        rf.sincrono(d, a, b)
        g.legenda()
        g.montar()
        self.assertEqual(self.textos(d), ["Chamada síncrona", "Acesso ao banco", "Serviço", "Banco de dados"])

    def test_tipo_nao_usado_fica_fora_da_legenda(self):
        d, g, a, b = self.cena()
        rf.sincrono(d, a, b)
        g.legenda()
        g.montar()
        for fora in ("Chamada assíncrona", "Evento", "Canal de eventos", "Acesso ao banco", "Relação (não é chamada)"):
            self.assertNotIn(fora, self.textos(d))

    def test_acesso_ao_banco_e_relacao_entram_quando_usados(self):
        d, g, a, b = self.cena()
        rf.relacao(d, a, b)
        rf.acesso_banco(d, b, a)
        g.legenda()
        g.montar()
        self.assertEqual(self.tipos(d), ["acesso_banco", "relacao", "servico", "banco"])
        self.assertEqual(self.textos(d)[:2], ["Acesso ao banco", "Relação (não é chamada)"])

    def test_a_ordem_e_estavel_e_nao_depende_da_ordem_de_desenho(self):
        def tipos(ordem):
            d = rf.Doc()
            a, b = rf.servico(d, 0, 0), rf.banco(d, 300, 0)
            for nome in ordem:
                getattr(rf, nome)(d, a, b)
            return self.tipos(d)
        self.assertEqual(tipos(["relacao", "assincrono", "sincrono"]), tipos(["sincrono", "assincrono", "relacao"]))
        self.assertEqual(tipos(["relacao", "assincrono", "sincrono"])[:3], ["sincrono", "assincrono", "relacao"])

    def test_fronteira_usada_entra_na_legenda(self):
        d, g, a, b = self.cena()
        g.fronteira(rf.quantum, [a], "q")
        g.fronteira(rf.host, [a, b], "h")
        g.legenda()
        g.montar()
        self.assertEqual(self.textos(d), ["Serviço", "Banco de dados", "Fronteira de quantum", "Host"])

    def test_o_traco_declarado_vem_depois_dos_fixos_e_antes_das_formas(self):
        d, g, a, b = self.cena()
        t = rf.traco(d, "opcional", "s", estilo="dashed", cor="#2E7D32")
        t(d, a, b)
        rf.relacao(d, a, b)
        g.montar()
        self.assertEqual(self.tipos(d), ["relacao", "opcional", "servico", "banco"])

    def test_o_que_nao_tem_amostra_fica_de_fora(self):
        d = rf.Doc()
        rf.titulo(d, 0, 0, "T", "sub")
        a = rf.servico(d, 0, 100)
        nota = rf.anotacao(d, 300, 0, "nota")
        rf.anotacao_seta(d, nota, a)
        rf.estrela(d, 0, 300)
        rf.marcador_ok(d, 0, 400)
        rf.camada_larga(d, 0, 500)
        rf.schema(d, 0, 700)
        self.assertEqual(self.tipos(d), ["servico"])

    def test_tabela_tem_amostra_na_legenda_logo_depois_do_banco(self):
        d, g = nova()
        a = g.peca(rf.banco, 1, 1, rotulo="B")
        t = g.peca(rf.tabela, 1, 2, rotulo="outbox")
        g.peca(rf.servico, 1, 3, rotulo="S")
        rf.acesso_banco(d, a, t)
        g.legenda()
        g.montar()
        self.assertEqual(self.tipos(d), ["acesso_banco", "servico", "banco", "tabela"])
        self.assertEqual(self.textos(d)[-1], "Tabela")

    def test_lista_com_tabela_confere_como_os_outros_tipos(self):
        d = rf.Doc()
        rf.tabela(d, 0, 0, rotulo="t")
        self.assertEqual(self.tipos(d, ["tabela"]), ["tabela"])
        with self.assertRaisesRegex(ValueError, "tabela"):
            rf.legenda(d, 0, 200, ["servico"])

    def test_forma_que_chama_outra_registra_cada_tipo_que_desenha(self):
        d = rf.Doc()
        rf.servico_completo(d, 0, 0)
        self.assertEqual(self.tipos(d), ["bidirecional", "servico", "banco"])
        d = rf.Doc()
        rf.biblioteca_compartilhada(d, 0, 0)
        self.assertEqual(self.tipos(d), ["biblioteca"])           # não conta como componente
        d = rf.Doc()
        rf.canal_em_caixa(d, 0, 0)
        self.assertEqual(self.tipos(d), ["canal"])

    def test_as_amostras_da_legenda_nao_contam_como_usadas(self):
        d = rf.Doc()
        rf.servico(d, 0, 0)
        rf.legenda(d, 0, 200)
        self.assertEqual(self.tipos(d), ["servico"])
        rf.legenda(d, 0, 400)
        self.assertEqual(self.textos(d).count("Banco de dados"), 0)

    def test_a_grade_ve_o_que_foi_declarado_depois_da_legenda(self):
        d, g, a, b = self.cena()
        g.legenda()
        rf.assincrono(d, a, b)
        g.montar()
        self.assertEqual(self.textos(d), ["Chamada assíncrona", "Serviço", "Banco de dados"])

    def test_legenda_livre_conta_so_o_que_foi_desenhado_ate_a_chamada(self):
        d = rf.Doc()
        a, b = rf.servico(d, 0, 0), rf.servico(d, 300, 0)
        rf.legenda(d, 0, 200)
        rf.sincrono(d, a, b)
        rf.legenda(d, 0, 400)
        legendas = [e for e in d.els if e["type"] == "text" and e["text"] == "Legenda"]
        self.assertEqual(len(legendas), 2)
        self.assertEqual(self.tipos(d), ["sincrono", "servico"])

    def test_legenda_sem_nada_a_mostrar_e_erro(self):
        d = rf.Doc()
        rf.titulo(d, 0, 0, "T")
        with self.assertRaisesRegex(ValueError, "não tem o que mostrar"):
            rf.legenda(d, 0, 100)

    # -- lista explícita

    def test_lista_que_traz_exatamente_o_usado_vale_na_ordem_dada(self):
        d, g, a, b = self.cena()
        rf.sincrono(d, a, b)
        g.legenda([("banco", "Banco de dados"), "servico", ("sincrono", "Chamada")])
        g.montar()
        self.assertEqual(self.textos(d), ["Banco de dados", "Serviço", "Chamada"])

    def test_lista_troca_o_texto_de_um_tipo(self):
        d, g, a, b = self.cena()
        rf.sincrono(d, a, b)
        g.legenda([("sincrono", "Chamada síncrona"), ("servico", "Container"), "banco"])
        g.montar()
        self.assertEqual(self.textos(d), ["Chamada síncrona", "Container", "Banco de dados"])

    def test_lista_que_esquece_um_tipo_usado_falha_dizendo_qual(self):
        for esquecido, itens in (("banco", ["servico", "sincrono"]), ("sincrono", ["servico", "banco"]),
                                 ("servico", ["banco", "sincrono"])):
            with self.subTest(esquecido):
                d, g, a, b = self.cena()
                rf.sincrono(d, a, b)
                g.legenda(itens)
                with self.assertRaises(ValueError) as erro:
                    g.montar()
                self.assertIn(f"'{esquecido}'", str(erro.exception))
                self.assertIn("não traz o que a cena usa", str(erro.exception))

    def test_lista_com_varios_esquecidos_nomeia_todos(self):
        d, g, a, b = self.cena()
        rf.sincrono(d, a, b)
        g.legenda(["servico"])
        with self.assertRaisesRegex(ValueError, "'sincrono'.*'banco'|'banco'.*'sincrono'"):
            g.montar()

    def test_lista_com_tipo_nao_usado_falha_dizendo_qual(self):
        d, g, a, b = self.cena()
        rf.sincrono(d, a, b)
        g.legenda(["sincrono", "servico", "banco", "evento"])
        with self.assertRaises(ValueError) as erro:
            g.montar()
        self.assertIn("não usa", str(erro.exception))
        self.assertIn("'evento'", str(erro.exception))
        self.assertNotIn("'banco'", str(erro.exception))

    def test_lista_com_traco_declarado_e_nao_usado_falha(self):
        d, g, a, b = self.cena()
        t = rf.traco(d, "opcional", "s", estilo="dashed", cor="#2E7D32")
        g.legenda([t, "servico", "banco"])
        with self.assertRaisesRegex(ValueError, "não usa.*'opcional'"):
            g.montar()

    def test_lista_com_tipo_repetido_ou_desconhecido_falha(self):
        d = rf.Doc()
        rf.servico(d, 0, 0)
        with self.assertRaisesRegex(ValueError, "mais de uma vez"):
            rf.legenda(d, 0, 200, ["servico", ("servico", "Outro")])
        with self.assertRaisesRegex(ValueError, "desconhecido: 'quadrado'"):
            rf.legenda(d, 0, 200, ["servico", "quadrado"])

    def test_lista_explicita_na_legenda_livre_tambem_confere(self):
        d = rf.Doc()
        rf.servico(d, 0, 0)
        with self.assertRaisesRegex(ValueError, "não usa.*'banco'"):
            rf.legenda(d, 0, 200, ["servico", "banco"])
        rf.banco(d, 300, 0)
        rf.legenda(d, 0, 200, ["servico", "banco"])

    # -- a biblioteca e os exemplos

    def test_a_entrada_da_biblioteca_traz_o_modelo_de_seis_itens(self):
        d = rf.Doc()
        rf._legenda_modelo(d)
        self.assertEqual(self.textos(d), ["Chamada síncrona", "Chamada assíncrona", "Serviço", "Banco de dados",
                                           "Evento", "Canal de eventos"])

    def test_o_exemplo_sem_lista_mostra_o_que_ele_desenha(self):
        d = rf.exemplo()
        self.assertEqual(self.textos(d), ["Chamada síncrona", "Chamada assíncrona", "Chamada síncrona nos dois sentidos",
                                           "Serviço", "Sistema externo", "Banco de dados", "Canal de eventos",
                                           "Mudança ou risco"])

    def test_o_exemplo_de_estados_tem_a_lista_completa_com_textos_trocados(self):
        d = rf.exemplo_estados()
        self.assertIn("Transição", self.textos(d))
        self.assertIn("Serviço", self.textos(d))


class TituloEMolduras(unittest.TestCase):
    """O vão entre o título e a grade conta o que sobe acima da primeira raia (molduras, inclusive aninhadas)."""

    def cena(self, aninhar=True):
        d, g = nova()
        g.titulo("Compose da loja", "O que roda em cada rede?")
        a = g.peca(rf.servico, 1, 1, rotulo="API")
        b = g.peca(rf.servico, 1, 2, rotulo="Worker")
        g.fronteira(rf.host, [a, b], "Host")
        if aninhar:
            g.fronteira(rf.quantum, [a, b], "rede interna")
            g.fronteira(rf.quantum, [a], "rede proxy")
        g.montar()
        return d, g

    @staticmethod
    def fim_do_titulo(g):
        return g.y + rf.altura("T", 28) + 4 + rf.altura("S", 16)

    def test_molduras_aninhadas_nao_encostam_no_titulo(self):
        d, g = self.cena()
        topo = min(f.rect[1] for f in g.fronteiras)
        self.assertGreaterEqual(topo - self.fim_do_titulo(g), rf.FOLGA_TITULO - 0.01)
        # nenhum texto do título cruza uma moldura
        for e in d.els:
            if e["type"] == "text" and e["text"] in ("Compose da loja", "O que roda em cada rede?"):
                self.assertLessEqual(e["y"] + e["height"], topo)

    def test_uma_moldura_com_rotulo_em_cima_tambem_conta(self):
        d, g = self.cena(aninhar=False)
        topo = min(f.rect[1] for f in g.fronteiras)
        self.assertGreaterEqual(topo - self.fim_do_titulo(g), rf.FOLGA_TITULO - 0.01)

    def test_mais_aninhamento_desce_mais_a_grade(self):
        _, g2 = self.cena(aninhar=False)
        _, g3 = self.cena(aninhar=True)
        self.assertGreater(g3.ys[0], g2.ys[0])

    def test_sem_fronteira_o_vao_do_titulo_e_o_de_sempre(self):
        d, g = nova()
        g.titulo("T", "S")
        g.peca(rf.servico, 1, 1, rotulo="A")
        g.montar()
        self.assertAlmostEqual(g.ys[0], self.fim_do_titulo(g) + rf.VAO_TITULO)

    def test_moldura_com_rotulo_embaixo_nao_muda_o_vao_de_sempre(self):
        d, g = nova()
        g.titulo("T", "S")
        a = g.peca(rf.servico, 1, 1, rotulo="A")
        g.fronteira(rf.quantum, [a], "q", rotulo_em="baixo")
        g.montar()
        self.assertAlmostEqual(g.ys[0], self.fim_do_titulo(g) + rf.VAO_TITULO)

    def test_texto_solto_em_cima_da_primeira_raia_tambem_conta(self):
        d, g = nova()
        g.titulo("T", "S")
        g.peca(rf.volume, 1, 1, rotulo="dados", pos_rotulo="cima")
        g.montar()
        texto = [e for e in d.els if e["type"] == "text" and e["text"] == "dados"][0]
        self.assertGreaterEqual(texto["y"] - self.fim_do_titulo(g), rf.FOLGA_TITULO - 0.01)

    def test_sem_titulo_a_grade_nao_desce(self):
        d, g = nova()
        a = g.peca(rf.servico, 1, 1, rotulo="A")
        g.fronteira(rf.host, [a], "Host")
        g.montar()
        self.assertAlmostEqual(g.ys[0], g.y)

    def test_o_resultado_e_o_mesmo_se_montar_de_novo(self):
        _, g = self.cena()
        topo = g.ys[0]
        _, g2 = self.cena()
        self.assertAlmostEqual(g2.ys[0], topo)


class AnotacaoSeta(unittest.TestCase):
    """`anotacao_seta` segue o `de=`/`para=`: sem eles é o ponteiro reto, na diagonal; com eles, a rota dos outros."""

    def cena(self, **kw):
        d, g = nova()
        a = g.peca(rf.servico, 2, 2, rotulo="API")
        nota = g.peca(rf.anotacao, 1, 1, texto="nota")
        rf.anotacao_seta(d, nota, a, **kw)
        g.montar()
        return [e for e in d.els if e["type"] == "arrow"][0], nota, a

    def test_sem_de_nem_para_continua_reta_na_diagonal(self):
        seta, _, _ = self.cena()
        pts = pontos(seta)
        self.assertEqual(len(pts), 2)
        self.assertFalse(retos(pts))

    def test_com_de_e_para_perpendiculares_vira_cotovelo_reto_pelos_lados_pedidos(self):
        seta, nota, a = self.cena(de="e", para="n")
        pts = pontos(seta)
        self.assertTrue(retos(pts))
        self.assertGreaterEqual(len(pts), 3)
        self.assertEqual(seta["startBinding"]["fixedPoint"], [1, 0.5])   # sai pelo lado leste da nota
        self.assertEqual(seta["endBinding"]["fixedPoint"], [0.5, 0])     # chega pelo norte da API
        self.assertEqual(seta["strokeWidth"], rf.LARGURA_ANOTACAO)

    def test_so_o_para_basta_para_seguir_a_rota(self):
        seta, _, _ = self.cena(para="w")
        self.assertTrue(retos(pontos(seta)))

    def test_com_fracao_a_seta_chega_na_fracao(self):
        seta, _, a = self.cena(de="s", para=("n", 0.25))
        self.assertEqual(seta["endBinding"]["fixedPoint"], [0.25, 0])
        self.assertTrue(retos(pontos(seta)))

    def test_via_continua_valendo_sobre_o_de_e_o_para(self):
        d = rf.Doc()
        a = d.retangulo(0, 0, 100, 50)
        b = d.retangulo(300, 300, 100, 50)
        rf.anotacao_seta(d, a, b, de="e", para="n", via=[(200, 25), (350, 25)])
        pts = pontos([e for e in d.els if e["type"] == "arrow"][0])
        self.assertEqual(len(pts), 4)


class CanalComRotulo(unittest.TestCase):
    """`canal` aceita `pos_rotulo`, como `volume` e `tabela`."""

    def texto(self, d):
        return [e for e in d.els if e["type"] == "text" and e["text"] == "fila"][0]

    def test_cada_lado_poe_o_texto_do_lado_certo(self):
        achados = {}
        for pos in ("baixo", "cima", "esq", "dir"):
            d = rf.Doc()
            rf.canal(d, 200, 200, rotulo="fila", pos_rotulo=pos)
            achados[pos] = self.texto(d)
        c = (200, 200, 110, 44)
        self.assertGreaterEqual(achados["baixo"]["y"], c[1] + c[3])
        self.assertLessEqual(achados["cima"]["y"] + achados["cima"]["height"], c[1])
        self.assertLessEqual(achados["esq"]["x"] + achados["esq"]["width"], c[0])
        self.assertGreaterEqual(achados["dir"]["x"], c[0] + c[2])

    def test_o_padrao_continua_embaixo(self):
        d = rf.Doc()
        rf.canal(d, 200, 200, rotulo="fila")
        self.assertGreaterEqual(self.texto(d)["y"], 244)

    def test_lado_desconhecido_e_erro(self):
        with self.assertRaisesRegex(ValueError, "pos_rotulo"):
            rf.canal(rf.Doc(), 0, 0, rotulo="fila", pos_rotulo="meio")

    def test_na_grade_o_texto_solto_fica_onde_a_grade_mediu(self):
        for pos in ("cima", "esq", "dir"):
            d, g = nova()
            c = g.peca(rf.canal, 2, 2, rotulo="fila", pos_rotulo=pos)
            g.peca(rf.servico, 1, 1, rotulo="A")
            g.peca(rf.servico, 3, 3, rotulo="B")
            g.montar()
            esperado = rf._rotulo_fora(rf.canal, c.kw, c.caixa)
            t = self.texto(d)
            self.assertAlmostEqual(t["x"], esperado[0], delta=0.6)
            self.assertAlmostEqual(t["y"], esperado[1], delta=0.6)

    def test_rotulo_do_lado_alarga_o_vao_em_que_cai(self):
        d, g = nova(vao_col=10)
        g.peca(rf.canal, 1, 1, rotulo="fila de pedidos criados", pos_rotulo="dir")
        g.peca(rf.servico, 1, 2, rotulo="S")
        g.montar()
        t = self.texto_longo(d)
        self.assertLessEqual(t["x"] + t["width"], g.xs[1])

    @staticmethod
    def texto_longo(d):
        return [e for e in d.els if e["type"] == "text" and e["text"] == "fila de pedidos criados"][0]


class RotuloEmCimaDaBorda(unittest.TestCase):
    """O rótulo de uma seta não pode cair em cima da borda de uma fronteira (parte dentro, parte fora); a seta
    cruzar a borda é legítimo."""
    ROTULO = "enfileira mensagem"

    def cena(self, **seta):
        """API dentro do quantum "Síncrono", Worker fora, na coluna ao lado; seta síncrona API -> Worker."""
        d, g = nova()
        api = g.peca(rf.servico, 1, 1, rotulo="API")
        worker = g.peca(rf.servico, 1, 2, rotulo="Worker")
        f = g.fronteira(rf.quantum, [api], "Síncrono")
        rf.sincrono(d, api, worker, rotulo=self.ROTULO, **seta)
        return d, g, f

    def caixa_do_rotulo(self, d):
        setas = {e["id"] for e in d.els if e["type"] == "arrow"}
        t = [e for e in d.els if e["type"] == "text" and e.get("containerId") in setas][0]
        return t["x"], t["y"], t["width"], t["height"]

    def test_rotulo_sobre_a_borda_direita_e_erro_com_os_nomes_e_o_que_fazer(self):
        d, g, f = self.cena(de="s", para="w")   # sai por baixo e chega pela esquerda: o rótulo cai no trecho que cruza a borda
        with self.assertRaises(ValueError) as e:
            g.montar()
        msg = str(e.exception)
        self.assertIn(repr(self.ROTULO), msg)
        self.assertIn("'Síncrono'", msg)
        self.assertIn("'API'", msg)
        self.assertIn("'Worker'", msg)
        for pista in ("de=", "para=", "via", "pelo", "célula"):
            self.assertIn(pista, msg)

    def test_a_seta_cruza_a_borda_e_o_rotulo_fica_fora_dela_passa(self):
        d, g, f = self.cena()
        g.montar()
        x, y, w, h = f.rect
        setas = [e for e in d.els if e["type"] == "arrow"]
        px = [setas[0]["x"] + p[0] for p in setas[0]["points"]]
        self.assertLess(min(px), x + w)   # a seta nasce dentro da fronteira...
        self.assertGreater(max(px), x + w)   # ...e termina fora: cruza a borda
        tx, _, tw, _ = self.caixa_do_rotulo(d)
        self.assertGreaterEqual(tx, x + w)   # só o rótulo fica inteiro fora

    def test_rotulo_inteiro_dentro_da_fronteira_passa(self):
        d, g = nova()
        a = g.peca(rf.servico, 1, 1, rotulo="API")
        b = g.peca(rf.servico, 1, 2, rotulo="Cache")
        g.fronteira(rf.quantum, [a, b], "Síncrono")
        rf.sincrono(d, a, b, rotulo=self.ROTULO)
        g.montar()   # não levanta

    def test_com_via_o_rotulo_tambem_e_conferido(self):
        d, g, f = self.cena(via=[(100, 100), (260, 100)])   # o meio do trecho do rótulo cai em x = 180, a borda
        with self.assertRaises(ValueError) as e:
            g.montar()
        self.assertIn("'Síncrono'", str(e.exception))

    def test_com_pelo_o_rotulo_tambem_e_conferido(self):
        d, g = nova()
        a = g.peca(rf.servico, 1, 1, rotulo="API")
        b = g.peca(rf.servico, 2, 2, rotulo="Worker")
        g.peca(rf.servico, 1, 3, rotulo="Outro")
        g.fronteira(rf.quantum, [a], "Síncrono")
        rf.sincrono(d, a, b, rotulo=self.ROTULO, pelo=[rf.vao_cols(1, 2)])
        g.montar()   # o rótulo fica no vão, fora da borda: passa

    def direita(self):
        d, g = nova()
        a = g.peca(rf.servico, 1, 1, rotulo="API")
        f = g.fronteira(rf.quantum, [a], "Síncrono")
        g.montar()
        return f.rect[0] + f.rect[2]

    def roca_a_borda(self, avanco):
        """Via que põe o rótulo `avanco` px para dentro da borda direita (a caixa começa em borda - avanco)."""
        borda = self.direita()
        meio = borda - avanco + rf.largura(self.ROTULO, 14) / 2
        d, g, f = self.cena(via=[(meio - 80, 100), (meio + 80, 100)])
        return g

    def test_o_que_so_roca_a_borda_nao_e_erro(self):
        self.roca_a_borda(rf.FOLGA_BORDA_ROTULO - 1).montar()   # não levanta

    def test_a_folga_e_pequena_e_alem_dela_e_erro(self):
        with self.assertRaises(ValueError):
            self.roca_a_borda(rf.FOLGA_BORDA_ROTULO + 2).montar()
        self.assertLessEqual(rf.FOLGA_BORDA_ROTULO, 4)


class PapeisDeModulo(unittest.TestCase):
    """As cinco formas de módulo se separam sem a cor: cada uma tem forma ou contorno só dela."""

    FORMAS = ("modulo_entrada", "modulo_regra", "modulo_modelo", "modulo_caso_de_uso", "modulo_adaptador")

    def assinatura(self, nome):
        d = rf.Doc()
        getattr(rf, nome)(d, 0, 0)
        return {(e["type"], len(e.get("points") or []), e["strokeWidth"], bool(e["roundness"]))
                for e in d.els if e["type"] in ("rectangle", "line") and e["strokeColor"] != "transparent"}

    def test_a_forma_de_cada_papel_difere_das_outras_sem_olhar_a_cor(self):
        assinaturas = [self.assinatura(n) for n in self.FORMAS]
        # o retângulo arredondado de contorno normal (caso de uso) é o único que repete forma com outro papel, o da
        # regra, e o contorno grosso o separa
        self.assertEqual(len({frozenset(a) for a in assinaturas}), len(self.FORMAS))

    def test_altura_minima_84_e_texto_18(self):
        for n in self.FORMAS + ("componente",):
            d = rf.Doc()
            getattr(rf, n)(d, 0, 0)
            self.assertEqual(max(e["height"] for e in d.els if e["type"] in ("rectangle", "line")), 84, n)
            self.assertEqual({e["fontSize"] for e in d.els if e["type"] == "text"}, {18}, n)

    def test_poligono_prende_a_seta_pela_ancora(self):
        d, g = nova()
        a = g.peca(rf.modulo_entrada, 1, 1, rotulo="a")
        b = g.peca(rf.modulo_adaptador, 1, 2, rotulo="b")
        rf.sincrono(d, a, b)
        g.montar()
        seta = [e for e in d.els if e["type"] == "arrow"][0]
        self.assertEqual({seta["startBinding"]["elementId"], seta["endBinding"]["elementId"]}, {a.el["id"], b.el["id"]})
        self.assertIn(a.el["type"], rf.BINDAVEIS)

    def test_hexagono_e_paralelogramo_pedem_mais_folga_que_o_retangulo(self):
        d, g = nova()
        rot = "Um rótulo bem comprido para crescer"
        r = g.peca(rf.modulo_caso_de_uso, 1, 1, rotulo=rot)
        h = g.peca(rf.modulo_adaptador, 2, 1, rotulo=rot)
        pa = g.peca(rf.modulo_entrada, 3, 1, rotulo=rot)
        self.assertGreater(h.nat[0] - r.nat[0], 20)
        self.assertEqual(h.nat[0], pa.nat[0])

    def test_cada_um_entra_sozinho_na_legenda_quando_usado(self):
        d, g = nova()
        g.peca(rf.modulo_regra, 1, 1, rotulo="a")
        g.peca(rf.modulo_modelo, 1, 2, rotulo="b")
        g.legenda()
        g.montar()
        textos = {e["text"] for e in d.els if e["type"] == "text"}
        self.assertIn(rf.TEXTO_LEGENDA["modulo_regra"], textos)
        self.assertIn(rf.TEXTO_LEGENDA["modulo_modelo"], textos)
        self.assertNotIn(rf.TEXTO_LEGENDA["modulo_adaptador"], textos)


class PapelDeclarado(unittest.TestCase):
    def test_sem_papel_a_forma_continua_branca_de_contorno_normal(self):
        d = rf.Doc()
        e = rf.estado(d, 0, 0)
        self.assertEqual((e["backgroundColor"], e["strokeWidth"], e["strokeStyle"]), (rf.BRANCO, rf.TRACO, "solid"))

    def test_padrao_distribui_fundo_e_contorno_diferentes_na_ordem(self):
        d = rf.Doc()
        ps = [rf.papel(d, f"p{i}", "s") for i in range(rf.MAX_PAPEIS)]
        self.assertEqual(len({p.contorno for p in ps}), rf.MAX_PAPEIS)
        self.assertEqual(len({p.fundo for p in ps}), rf.MAX_PAPEIS)
        self.assertNotIn(rf.BRANCO, {p.fundo for p in ps})

    def test_paleta_padrao_nao_colide_com_fundo_fixo(self):
        fixos = {v.lower() for v in rf.FUNDOS_FIXOS.values()}
        self.assertFalse({c.lower() for c in rf.PALETA_PAPEIS} & fixos)

    def test_o_primeiro_papel_sem_contorno_nao_sai_tracejado(self):
        # o tracejado é o da fronteira de quantum: só sai para quem o pede
        d = rf.Doc()
        self.assertEqual(rf.papel(d, "a", "s").contorno, "duplo")
        self.assertEqual(rf.papel(d, "b", "s").contorno, "grosso")
        self.assertEqual(rf.papel(d, "c", "s", contorno="tracejado").contorno, "tracejado")

    def test_papel_com_o_contorno_de_um_modulo_na_mesma_cena_e_recusado_ao_salvar(self):
        for forma, contorno in (("modulo_regra", "grosso"), ("modulo_caso_de_uso", "normal")):
            d, g = nova()
            p = rf.papel(d, "terminal", "s", contorno=contorno)
            g.peca(rf.estado, 1, 1, rotulo="a", papel=p)
            g.peca(getattr(rf, forma), 1, 2, rotulo="b")
            g.montar()                                          # sem legenda: quem pega é o salvar_cena
            with tempfile.TemporaryDirectory() as t, self.assertRaises(ValueError) as cm:
                rf.salvar_cena(d, Path(t) / "x.excalidraw")
            msg = str(cm.exception)
            for trecho in ("'terminal'", forma, contorno, "contorno=", "regra 4"):
                self.assertIn(trecho, msg)

    def test_papel_normal_com_forma_arredondada_de_contorno_normal_e_recusado(self):
        casos = (("biblioteca_compartilhada", "biblioteca"), ("servico_plano", "servico_plano"), ("evento", "evento"),
                 ("evento_iniciador", "evento_iniciador"), ("estado", "estado"), ("componente", "componente"))
        for forma, tipo in casos:
            d, g = nova()
            p = rf.papel(d, "x", "s", contorno="normal")
            g.peca(rf.estado, 1, 1, rotulo="a", papel=p)
            g.peca(getattr(rf, forma), 1, 2, rotulo="b")
            g.montar()
            with tempfile.TemporaryDirectory() as t, self.assertRaises(ValueError, msg=forma) as cm:
                rf.salvar_cena(d, Path(t) / "x.excalidraw")
            msg = str(cm.exception)
            for trecho in ("'x'", f"`{tipo}`", "'normal'", "contorno="):
                self.assertIn(trecho, msg, forma)
            if tipo in ("estado", "componente"):
                self.assertIn("declare papel também", msg)

    def test_estado_com_papel_nao_conta_como_estado_sem_papel(self):
        with tempfile.TemporaryDirectory() as t:
            d, g = nova()
            p = rf.papel(d, "x", "s", contorno="normal")
            g.peca(rf.estado, 1, 1, rotulo="a", papel=p)
            g.peca(rf.estado, 1, 2, rotulo="b", papel=rf.papel(d, "y", "s", contorno="grosso"))
            g.peca(rf.componente, 1, 3, rotulo="c", papel=rf.papel(d, "z", "s", contorno="duplo"))
            g.montar()
            rf.salvar_cena(d, Path(t) / "x.excalidraw")

    def test_o_mesmo_contorno_sem_o_modulo_na_cena_ou_sem_uso_passa(self):
        with tempfile.TemporaryDirectory() as t:
            d, g = nova()
            g.peca(rf.estado, 1, 1, rotulo="a", papel=rf.papel(d, "x", "s", contorno="grosso"))
            g.montar()
            rf.salvar_cena(d, Path(t) / "a.excalidraw")
            d, g = nova()
            rf.papel(d, "nunca usado", "s", contorno="grosso")
            g.peca(rf.modulo_regra, 1, 1, rotulo="a")
            g.montar()
            rf.salvar_cena(d, Path(t) / "b.excalidraw")
            d, g = nova()
            g.peca(rf.estado, 1, 1, rotulo="a", papel=rf.papel(d, "x", "s", contorno="duplo"))
            g.peca(rf.modulo_regra, 1, 2, rotulo="b")
            g.montar()
            rf.salvar_cena(d, Path(t) / "c.excalidraw")

    def test_cada_contorno_desenha_o_que_diz(self):
        for nome, estilo, traco in (("normal", "solid", 2), ("grosso", "solid", 4), ("tracejado", "dashed", 2),
                                    ("pontilhado", "dotted", 2), ("duplo", "solid", 2)):
            d = rf.Doc()
            p = rf.papel(d, "x", "s", contorno=nome)
            r = rf.estado(d, 0, 0, papel=p)
            self.assertEqual((r["strokeStyle"], r["strokeWidth"], r["backgroundColor"]), (estilo, traco, p.fundo), nome)
            retangulos = [e for e in d.els if e["type"] == "rectangle"]
            self.assertEqual(len(retangulos), 2 if nome == "duplo" else 1, nome)

    def test_duplo_prende_a_seta_ao_retangulo_de_fora(self):
        d, g = nova()
        p = rf.papel(d, "terminal", "s", contorno="duplo")
        a = g.peca(rf.estado, 1, 1, rotulo="a", papel=p)
        b = g.peca(rf.componente, 1, 2, rotulo="b", papel=p)
        rf.sincrono(d, a, b)
        g.montar()
        seta = [e for e in d.els if e["type"] == "arrow"][0]
        self.assertEqual(seta["startBinding"]["elementId"], a.el["id"])
        self.assertEqual(a.el["width"], a.caixa[2])

    def test_cor_e_contorno_escolhidos_valem(self):
        d = rf.Doc()
        p = rf.papel(d, "falha", "s", cor="#FFC9C9", contorno="grosso")
        self.assertEqual((p.fundo, p.contorno), ("#FFC9C9", "grosso"))

    def test_recusas(self):
        d = rf.Doc()
        rf.papel(d, "a", "s", cor="#ABCDEF", contorno="grosso")
        rf.papel(d, "b", "s")                                  # fica com o duplo, o primeiro livre
        for args, kw, trecho in (
            (("  ", "s"), {}, "nome"), (("c", ""), {}, "sentido"), (("A", "s"), {}, "já foi declarado"),
            (("c", "s"), {"contorno": "grosso"}, "repete o contorno"),
            (("c", "s"), {"contorno": "duplo"}, "por padrão"),
            (("c", "s"), {"cor": "#abcdef"}, "repete o fundo"),
            (("c", "s"), {"cor": rf.AZUL}, "AZUL"), (("c", "s"), {"cor": rf.VERDE_CLARO}, "VERDE_CLARO"),
            (("c", "s"), {"cor": rf.CINZA_CLARO}, "CINZA_CLARO"), (("c", "s"), {"cor": rf.VERMELHO}, "VERMELHO"),
            (("c", "s"), {"cor": rf.VERDE}, "VERDE"), (("c", "s"), {"cor": rf.FUNDO_REGRA}, "FUNDO_REGRA"),
            (("c", "s"), {"cor": "#FFFFFF"}, "BRANCO"), (("c", "s"), {"cor": "azul"}, "#RRGGBB"),
            (("c", "s"), {"contorno": "ondulado"}, "use um de"),
        ):
            with self.assertRaises(ValueError, msg=str((args, kw))) as cm:
                rf.papel(d, *args, **kw)
            self.assertIn(trecho, str(cm.exception))
        self.assertEqual(len(d.papeis), 2)

    def test_o_sexto_papel_diz_o_porque(self):
        d = rf.Doc()
        for i in range(rf.MAX_PAPEIS):
            rf.papel(d, f"p{i}", "s")
        with self.assertRaises(ValueError) as cm:
            rf.papel(d, "extra", "s")
        self.assertIn("regra 4", str(cm.exception))

    def test_papel_de_outro_doc_e_recusado(self):
        p = rf.papel(rf.Doc(), "x", "s")
        with self.assertRaises(ValueError):
            rf.estado(rf.Doc(), 0, 0, papel=p)
        d, g = nova()
        with self.assertRaises(ValueError):
            g.peca(rf.estado, 1, 1, papel=p)
        with self.assertRaises(ValueError):
            g.peca(rf.servico, 1, 1, papel=rf.papel(d, "y", "s"))

    def test_legenda_sem_lista_traz_so_o_papel_usado_e_depois_dos_tracos(self):
        d, g = nova()
        p = rf.papel(d, "espera", "s")
        rf.papel(d, "nunca usado", "s")
        a = g.peca(rf.estado, 1, 1, rotulo="A", papel=p)
        b = g.peca(rf.estado, 1, 2, rotulo="B")
        rf.sincrono(d, a, b)
        g.legenda()
        g.montar()
        textos = [e["text"] for e in d.els if e["type"] == "text" and e["fontSize"] == 16]
        self.assertNotIn("nunca usado", textos)
        self.assertLess(textos.index("Chamada síncrona"), textos.index("espera"))
        self.assertLess(textos.index("espera"), textos.index("Estado"))

    def test_estado_so_com_papel_nao_pede_o_estado_branco_na_legenda(self):
        d = rf.Doc()
        rf.estado(d, 0, 0, papel=rf.papel(d, "a", "s"))
        self.assertNotIn("estado", d.usados)

    def test_legenda_com_lista_tem_de_bater_com_o_usado(self):
        d, g = nova()
        p, q = rf.papel(d, "p", "s"), rf.papel(d, "q", "s")
        a = g.peca(rf.estado, 1, 1, rotulo="A", papel=p)
        b = g.peca(rf.estado, 1, 2, rotulo="B", papel=q)
        rf.sincrono(d, a, b)
        g.legenda([("sincrono", "t"), p])
        with self.assertRaises(ValueError) as cm:
            g.montar()
        self.assertIn("'q'", str(cm.exception))
        d, g = nova()
        p, q = rf.papel(d, "p", "s"), rf.papel(d, "q", "s")
        g.peca(rf.estado, 1, 1, rotulo="A", papel=p)
        g.legenda([p, q])
        with self.assertRaises(ValueError) as cm:
            g.montar()
        self.assertIn("não usa", str(cm.exception))
        d, g = nova()
        p = rf.papel(d, "p", "s")
        g.peca(rf.estado, 1, 1, rotulo="A", papel=p)
        g.legenda([(p, "Texto novo")])
        g.montar()
        self.assertIn("Texto novo", {e["text"] for e in d.els if e["type"] == "text"})


class FormasExistentes(unittest.TestCase):
    def test_sistema_externo_tem_contorno_continuo_cinza(self):
        d = rf.Doc()
        rf.sistema_externo(d, 0, 0)
        contornos = [e for e in d.els if e["type"] in ("rectangle", "line") and e["strokeColor"] != "transparent"]
        self.assertTrue(contornos)
        self.assertEqual({e["strokeStyle"] for e in contornos}, {"solid"})
        self.assertEqual({e["strokeColor"] for e in contornos}, {rf.CINZA_SETA})
        self.assertEqual([e for e in d.els if e["type"] == "rectangle"][-1]["backgroundColor"], rf.CINZA_CLARO)

    def test_forma_com_x_y_continua_funcionando_sem_grade(self):
        d = rf.Doc()
        a = rf.servico(d, 0, 0)
        b = rf.banco(d, 300, 0)
        rf.sincrono(d, a, b)
        self.assertEqual(len([e for e in d.els if e["type"] == "arrow"]), 1)


if __name__ == "__main__":
    unittest.main()
