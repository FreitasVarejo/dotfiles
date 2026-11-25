"""Testes do `agents/skills/socratico/scripts/revisar.py`: como um card se lê (Q e C, as
mesmas regras do count_cards.py), a chave estável, a fila de `vencidos`, a regra de
`gravar`, o arquivo de estado (ida e volta, órfãs, o que o repeater não pode ver) e
`conferir`.

O script é carregado por caminho; `main` roda em memória com o stdout capturado, e uma
chamada vai por subprocesso para provar a linha de comando. Cada teste monta as notas
e o estado num diretório temporário."""

import contextlib
import importlib.machinery
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True  # os scripts testados não ganham __pycache__ ao lado
SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "socratico" / "scripts"
SCRIPT = SCRIPTS / "revisar.py"


def load(nome, caminho):
    loader = importlib.machinery.SourceFileLoader(nome, str(caminho))
    spec = importlib.util.spec_from_loader(nome, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


R = load("revisar", SCRIPT)
COUNT = load("count_cards", SCRIPTS / "count_cards.py")

FRONT = "---\nid: 01-livro\naliases: []\ntags: []\n---\n\n# Capítulo 1\n\n"

NOTA_A = FRONT + """Anotação do dono, sem card.

## Repeater Exercises

### Termos

Q: O que é  um Architecture Quantum?
A: A fronteira das características operacionais. (§ Quanta)

---

Q: Qual a diferença entre acoplamento aferente e eferente?
A: Aferente entra, eferente sai.
Segunda linha da resposta.

---

C: O grupo primário fica em [/etc/passwd] e o secundário em [/etc/group].

---
"""

NOTA_B = FRONT + """## Repeater Exercises

Q: Pergunta da nota B?
A: Resposta da nota B.

---
"""


def notas_com(tmp, **textos):
    caminhos = []
    for nome, texto in textos.items():
        p = Path(tmp) / f"{nome}.md"
        p.write_text(texto, encoding="utf-8")
        caminhos.append(str(p))
    return caminhos


def roda(*argv):
    """Roda main em memória; devolve (código, stdout já em JSON quando houver, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = R.main(list(argv))
    texto = out.getvalue()
    return code, (json.loads(texto) if texto.strip() else None), err.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        (self.tmp / "livro").mkdir()
        self.estado = str(self.tmp / "livro" / "revisao.md")
        self.notas = notas_com(self.tmp / "livro", **{"01-a": NOTA_A, "02-b": NOTA_B})

    def fila(self, *extra, hoje="2026-11-25"):
        code, saida, err = roda("vencidos", "--estado", self.estado, "--hoje", hoje, *extra, *self.notas)
        self.assertEqual(code, 0, err)
        return saida

    def chaves(self):
        return {c["pergunta"]: c["chave"] for c in R.coletar_cards(self.notas)[1]}

    def grava(self, *pares, hoje="2026-11-25"):
        argv = ["gravar", "--estado", self.estado, "--hoje", hoje]
        for par in pares:
            argv += ["--resultado", par]
        return roda(*argv, *self.notas)

    def le_estado(self):
        return Path(self.estado).read_text(encoding="utf-8")


class LeituraDeCard(Base):
    def test_q_le_pergunta_e_resposta_com_varias_linhas(self):
        cards, _ = R.cards_do_arquivo(self.notas[0])
        q = [c for c in cards if c["tipo"] == "Q"]
        self.assertEqual([c["pergunta"] for c in q],
                         ["O que é  um Architecture Quantum?", "Qual a diferença entre acoplamento aferente e eferente?"])
        self.assertEqual(q[1]["resposta"], "Aferente entra, eferente sai.\nSegunda linha da resposta.")
        self.assertEqual(q[0]["nota"], "01-a")

    def test_c_mascara_a_lacuna_da_vez_e_preenche_as_outras(self):
        cards, _ = R.cards_do_arquivo(self.notas[0])
        c = [x for x in cards if x["tipo"] == "C"]
        self.assertEqual(len(c), 2)
        self.assertEqual(c[0]["pergunta"], "O grupo primário fica em [...] e o secundário em /etc/group.")
        self.assertEqual(c[0]["resposta"], "/etc/passwd")
        self.assertEqual(c[1]["pergunta"], "O grupo primário fica em /etc/passwd e o secundário em [...].")
        self.assertEqual(c[1]["resposta"], "/etc/group")
        self.assertNotEqual(c[0]["chave"], c[1]["chave"])
        self.assertEqual(c[0]["chave"], R.chave_de("O grupo primário fica em [/etc/passwd] e o secundário em [/etc/group].", 1))
        self.assertEqual(c[1]["chave"], R.chave_de("  O grupo  PRIMÁRIO fica em [/etc/passwd] e o secundário em [/etc/group].", 2))
        self.assertTrue(all(len(x["chave"]) == 12 for x in c))

    def test_le_os_mesmos_cards_que_o_count_cards_conta(self):
        for caminho in self.notas:
            cards, _ = R.cards_do_arquivo(caminho)
            stats, _, _ = COUNT.analyze(Path(caminho))
            self.assertEqual(len(cards), stats["q"] + stats["c_cards"], caminho)

    def test_linha_com_dois_pontos_duplos_nao_e_card_e_fecha_o_card_em_curso(self):
        texto = FRONT + "Q: Pergunta inteira?\nA: Resposta\nClass::method na resposta\nmais texto\n\n---\n\nIPv6 ::1\n"
        (self.tmp / "d.md").write_text(texto, encoding="utf-8")
        cards, _ = R.cards_do_arquivo(self.tmp / "d.md")
        self.assertEqual([c["resposta"] for c in cards], ["Resposta"])

    def test_q_sem_resposta_e_marcador_indentado_nao_sao_cards_e_avisam(self):
        texto = FRONT + "Q: Sem resposta\n\n---\n\n  Q: indentado\n  A: indentado\n\nQ: Boa?\nA: Sim\n"
        (self.tmp / "e.md").write_text(texto, encoding="utf-8")
        cards, avisos = R.cards_do_arquivo(self.tmp / "e.md")
        self.assertEqual([c["pergunta"] for c in cards], ["Boa?"])
        self.assertTrue(any("sem A:" in a for a in avisos))
        self.assertTrue(any("sem '---' final" in a for a in avisos))

    def test_frontmatter_e_pulado(self):
        texto = "---\nQ: no frontmatter\nA: nao e card\n---\n\nQ: Real?\nA: Sim\n\n---\n"
        (self.tmp / "f.md").write_text(texto, encoding="utf-8")
        cards, _ = R.cards_do_arquivo(self.tmp / "f.md")
        self.assertEqual([c["pergunta"] for c in cards], ["Real?"])


class Chave(Base):
    def chave_q(self, pergunta, resposta="r"):
        (self.tmp / "k.md").write_text(f"Q: {pergunta}\nA: {resposta}\n\n---\n", encoding="utf-8")
        return R.cards_do_arquivo(self.tmp / "k.md")[0][0]["chave"]

    def test_estavel_sob_caixa_e_espacos(self):
        base = self.chave_q("O que é um Architecture Quantum?")
        self.assertEqual(base, self.chave_q("  o que é   UM architecture quantum?  "))
        self.assertEqual(len(base), 12)
        int(base, 16)

    def test_mudar_so_a_resposta_nao_muda_a_chave(self):
        self.assertEqual(self.chave_q("Pergunta?", "uma resposta"), self.chave_q("Pergunta?", "outra, corrigida"))

    def test_mudar_a_pergunta_muda_a_chave(self):
        self.assertNotEqual(self.chave_q("Pergunta?"), self.chave_q("Pergunta outra?"))

    def test_pergunta_repetida_vale_a_primeira_com_aviso(self):
        notas = notas_com(self.tmp, x="Q: Igual?\nA: Primeira\n\n---\n", y="Q: igual?\nA: Segunda\n\n---\n")
        por_chave, ordem, avisos = R.coletar_cards(notas)
        self.assertEqual(len(ordem), 1)
        self.assertEqual(ordem[0]["resposta"], "Primeira")
        self.assertTrue(any("repetida" in a for a in avisos))


class Vencidos(Base):
    def test_estado_ausente_todo_card_e_novo_dentro_dos_limites(self):
        saida = self.fila()
        self.assertEqual(saida["resumo"]["cards"], 5)
        self.assertEqual(saida["resumo"]["novos"], 5)
        self.assertEqual(len(saida["fila"]), 5)
        self.assertEqual({i["situacao"] for i in saida["fila"]}, {"novo"})
        self.assertTrue(all(i["intervalo"] is None and i["vence"] is None for i in saida["fila"]))
        self.assertFalse(Path(self.estado).exists())

    def test_no_maximo_novos_e_no_maximo_limite(self):
        self.assertEqual(len(self.fila("--novos", "2")["fila"]), 2)
        self.assertEqual(len(self.fila("--novos", "9", "--limite", "3")["fila"]), 3)
        self.assertEqual(len(self.fila("--novos", "0")["fila"]), 0)

    def test_mesma_data_mesma_fila_e_o_sorteio_depende_da_data(self):
        a = [i["chave"] for i in self.fila("--novos", "3")["fila"]]
        b = [i["chave"] for i in self.fila("--novos", "3")["fila"]]
        self.assertEqual(a, b)
        outras = {tuple(i["chave"] for i in self.fila("--novos", "3", hoje=f"2026-12-{d:02d}")["fila"]) for d in range(1, 20)}
        self.assertGreater(len(outras), 1)

    def test_vencido_e_escolhido_pela_data(self):
        chaves = self.chaves()
        q1 = chaves["O que é  um Architecture Quantum?"]
        q2 = chaves["Pergunta da nota B?"]
        self.grava(f"{q1}=acerto", f"{q2}=acerto", hoje="2026-11-20")  # vencem em 21/11
        self.assertEqual([], [i for i in self.fila(hoje="2026-11-20")["fila"] if i["situacao"] == "vencido"])
        dia = self.fila(hoje="2026-11-21")
        self.assertEqual({i["chave"] for i in dia["fila"] if i["situacao"] == "vencido"}, {q1, q2})
        self.assertEqual(dia["resumo"]["vencidos"], 2)
        vencido = next(i for i in dia["fila"] if i["chave"] == q1)
        self.assertEqual((vencido["intervalo"], vencido["vence"], vencido["ultimo_resultado"]), (1, "2026-11-21", "acerto"))

    def test_todos_os_vencidos_entram_e_novos_so_no_que_sobra_do_limite(self):
        chaves = self.chaves()
        todas = list(chaves.values())
        self.grava(*[f"{k}=erro" for k in todas[:4]], hoje="2026-11-20")
        saida = self.fila("--limite", "5", "--novos", "6", hoje="2026-11-22")
        self.assertEqual(saida["resumo"]["vencidos_na_fila"], 4)
        self.assertEqual(saida["resumo"]["novos_na_fila"], 1)
        self.assertEqual({i["chave"] for i in saida["fila"] if i["situacao"] == "vencido"}, set(todas[:4]))
        apertado = self.fila("--limite", "2", hoje="2026-11-22")
        self.assertEqual([i["situacao"] for i in apertado["fila"]], ["vencido", "vencido"])

    def test_em_dia_fica_fora_e_o_proximo_vencimento_aparece(self):
        chaves = self.chaves()
        self.grava(*[f"{k}=acerto" for k in chaves.values()], hoje="2026-11-25")
        saida = self.fila(hoje="2026-11-25")
        self.assertEqual(saida["fila"], [])
        self.assertEqual(saida["resumo"]["em_dia"], 5)
        self.assertEqual(saida["resumo"]["proximo_vencimento"], "2026-11-26")

    def test_card_c_traz_a_pergunta_mascarada_na_fila(self):
        itens = self.fila()["fila"]
        c = [i for i in itens if i["tipo"] == "C"]
        self.assertEqual(sorted(i["resposta"] for i in c), ["/etc/group", "/etc/passwd"])
        self.assertTrue(all("[...]" in i["pergunta"] for i in c))

    def test_estado_invalido_recusa(self):
        Path(self.estado).write_text(FRONT + "- linha solta\n", encoding="utf-8")
        code, saida, err = roda("vencidos", "--estado", self.estado, *self.notas)
        self.assertEqual((code, saida), (1, None))
        self.assertIn("conferir", err)

    def test_hoje_invalido_recusa(self):
        code, _, err = roda("vencidos", "--estado", self.estado, "--hoje", "25/11/2026", *self.notas)
        self.assertEqual(code, 1)
        self.assertIn("data inválida", err)

    def test_nota_inexistente_recusa(self):
        code, _, err = roda("vencidos", "--estado", self.estado, str(self.tmp / "nao-existe.md"))
        self.assertEqual(code, 1)
        self.assertIn("nao-existe.md", err)


class Gravar(Base):
    def linha(self, chave):
        return next(l for l in self.le_estado().splitlines() if f"`{chave}`" in l)

    def test_card_novo_fica_com_intervalo_1_qualquer_que_seja_o_resultado(self):
        chaves = self.chaves()
        pares = list(zip(chaves.values(), R.RESULTADOS))
        code, saida, err = self.grava(*[f"{k}={r}" for k, r in pares])
        self.assertEqual(code, 0, err)
        for k, r in pares:
            self.assertIn(f" — intervalo 1 — vence 2026-11-26 — {r}, 2026-11-25 — ", self.linha(k))
        self.assertEqual({g["intervalo"] for g in saida["gravados"]}, {1})
        self.assertEqual({g["situacao"] for g in saida["gravados"]}, {"novo"})

    def test_card_com_linha_acerto_dobra_hesitacao_mantem_erro_volta_a_1(self):
        k = list(self.chaves().values())[:3]
        self.grava(*[f"{c}=acerto" for c in k], hoje="2026-11-01")
        self.grava(*[f"{c}=acerto" for c in k], hoje="2026-11-02")  # intervalo 2
        self.grava(*[f"{c}=acerto" for c in k], hoje="2026-11-04")  # intervalo 4
        self.assertIn("intervalo 4 — vence 2026-11-08", self.linha(k[0]))
        self.grava(f"{k[0]}=acerto", f"{k[1]}=hesitacao", f"{k[2]}=erro", hoje="2026-11-08")
        self.assertIn("intervalo 8 — vence 2026-11-16 — acerto, 2026-11-08", self.linha(k[0]))
        self.assertIn("intervalo 4 — vence 2026-11-12 — hesitacao, 2026-11-08", self.linha(k[1]))
        self.assertIn("intervalo 1 — vence 2026-11-09 — erro, 2026-11-08", self.linha(k[2]))

    def test_chave_desconhecida_nao_escreve_nada(self):
        k = list(self.chaves().values())[0]
        code, _, err = self.grava(f"{k}=acerto", "aaaaaaaaaaaa=acerto")
        self.assertEqual(code, 1)
        self.assertIn("chave desconhecida", err)
        self.assertFalse(Path(self.estado).exists())
        self.assertEqual(sorted(p.name for p in Path(self.estado).parent.iterdir()), ["01-a.md", "02-b.md"])

    def test_resultado_invalido_nao_escreve_nada_e_nao_mexe_no_arquivo_que_existe(self):
        k = list(self.chaves().values())
        code, _, err = self.grava(f"{k[0]}=talvez")  # arquivo ainda não existe
        self.assertEqual(code, 1)
        self.assertIn("resultado inválido", err)
        self.assertFalse(Path(self.estado).exists())
        self.grava(f"{k[0]}=acerto")
        antes = self.le_estado()
        for pares in ([f"{k[1]}=hesitação"], [k[1]], [f"{k[1]}=acerto", f"{k[0]}=talvez"]):
            code, _, _ = self.grava(*pares)
            self.assertEqual(code, 1, pares)
            self.assertEqual(self.le_estado(), antes, pares)

    def test_chave_repetida_nos_resultados_recusa(self):
        k = list(self.chaves().values())[0]
        code, _, err = self.grava(f"{k}=acerto", f"{k}=erro")
        self.assertEqual(code, 1)
        self.assertFalse(Path(self.estado).exists())

    def test_estado_invalido_recusa_e_preserva(self):
        Path(self.estado).write_text(FRONT + "- linha malformada\n", encoding="utf-8")
        antes = self.le_estado()
        code, _, _ = self.grava(f"{list(self.chaves().values())[0]}=acerto")
        self.assertEqual(code, 1)
        self.assertEqual(self.le_estado(), antes)

    def test_ida_e_volta_do_arquivo_de_estado(self):
        k = list(self.chaves().values())
        self.grava(f"{k[0]}=acerto", f"{k[1]}=erro")
        est = R.ler_estado(self.estado)
        self.assertEqual(est["erros"], [])
        self.assertEqual(set(est["entradas"]), {k[0], k[1]})
        e = est["entradas"][k[0]]
        self.assertEqual((e["nota"], e["intervalo"], e["vence"], e["resultado"], e["data"]),
                         ("01-a", 1, "2026-11-26", "acerto", "2026-11-25"))
        self.assertTrue(e["resto"].startswith("O que é um Architecture Quantum?"))
        antes = self.le_estado()
        self.grava(f"{k[2]}=hesitacao")  # card novo entra no fim; o resto fica igual
        linhas = self.le_estado().splitlines()
        self.assertEqual(linhas[:len(antes.splitlines())], antes.splitlines())
        self.assertIn(f"`{k[2]}`", linhas[-1])
        code, saida, _ = roda("conferir", "--estado", self.estado, *self.notas)
        self.assertEqual((code, saida["ok"], saida["linhas"]), (0, True, 3))

    def test_arquivo_novo_tem_frontmatter_com_id_do_diretorio_e_h1(self):
        self.grava(f"{list(self.chaves().values())[0]}=acerto")
        linhas = self.le_estado().splitlines()
        self.assertEqual(linhas[:7], ["---", "id: livro-revisao", "aliases: []", "tags: []", "---", "", "# Revisão"])
        self.assertEqual(linhas[7], "")

    def test_ordem_das_linhas_que_existem_e_atualizacao_no_lugar(self):
        k = list(self.chaves().values())
        self.grava(f"{k[2]}=acerto", f"{k[0]}=acerto", f"{k[1]}=acerto")
        ordem = [l.split("`")[1] for l in self.le_estado().splitlines() if l.startswith("- `")]
        self.assertEqual(ordem, [k[2], k[0], k[1]])
        self.grava(f"{k[0]}=erro", f"{k[3]}=acerto", hoje="2026-11-26")
        ordem = [l.split("`")[1] for l in self.le_estado().splitlines() if l.startswith("- `")]
        self.assertEqual(ordem, [k[2], k[0], k[1], k[3]])
        self.assertIn("erro, 2026-11-26", self.linha(k[0]))

    def test_nao_deixa_arquivo_temporario(self):
        self.grava(f"{list(self.chaves().values())[0]}=acerto")
        self.assertEqual(sorted(p.name for p in Path(self.estado).parent.iterdir()),
                         ["01-a.md", "02-b.md", "revisao.md"])

    def test_pergunta_com_dois_pontos_duplos_nao_deixa_isso_no_arquivo(self):
        # a linha com `::` não é card: o card que a tem, na pergunta, nem entra na fila
        nota = notas_com(self.tmp, dp="Q: Em Rust, o que faz Class::method?\nA: Resolve.\n\n---\n\n"
                                       "Q: Outra\ncom a::b no meio?\nA: Sim\n\n---\n\n"
                                       "C: Rust usa [::] e std::vec\n\n---\n\n"
                                       "Q: Normal, sem nada?\nA: Resposta\n\n---\n")[0]
        cards, _ = R.cards_do_arquivo(nota)
        self.assertEqual([c["pergunta"] for c in cards], ["Normal, sem nada?"])
        code, _, err = roda("gravar", "--estado", self.estado, "--hoje", "2026-11-25",
                            "--resultado", f"{cards[0]['chave']}=erro", nota)
        self.assertEqual(code, 0, err)
        self.assertNotIn("::", self.le_estado())

    def test_comeco_da_pergunta_nunca_tem_dois_pontos_duplos_e_cabe_em_uma_linha(self):
        # defesa em profundidade: mesmo que o parser deixasse passar, a linha sai sem `::`
        self.assertEqual(R.comeco("a::b e c:::d"), "a:b e c:d")
        self.assertEqual(R.comeco("linha um\nlinha   dois"), "linha um linha dois")
        self.assertEqual(R.comeco("x " * 100), ("x " * 35).rstrip())
        linha = R.formata("0" * 12, "n", 1, "2026-11-26", "acerto", "2026-11-25", "O que faz a::b?\nSegunda")
        self.assertNotIn("::", linha)
        self.assertTrue(R.ENTRY_RE.match(linha))

    def test_arquivo_gravado_e_invisivel_ao_repeater(self):
        k = list(self.chaves().values())
        self.grava(*[f"{c}=erro" for c in k])
        stats, avisos, _ = COUNT.analyze(Path(self.estado))
        self.assertEqual(stats["total"], 0)
        self.assertEqual(avisos, [])


class Orfas(Base):
    def test_orfa_e_listada_e_preservada(self):
        k = self.chaves()
        pergunta = "Pergunta da nota B?"
        self.grava(f"{k[pergunta]}=acerto", f"{k['O que é  um Architecture Quantum?']}=erro")
        antes = self.le_estado()
        Path(self.notas[1]).write_text(NOTA_B.replace("Pergunta da nota B?", "Pergunta reescrita da nota B?"), encoding="utf-8")
        saida = self.fila()
        self.assertEqual([o["chave"] for o in saida["orfaos"]], [k[pergunta]])
        self.assertEqual(saida["orfaos"][0]["nota"], "02-b")
        self.assertEqual(saida["resumo"]["orfaos"], 1)
        self.assertNotIn(k[pergunta], [i["chave"] for i in saida["fila"]])
        # a pergunta reescrita é card novo
        self.assertIn("Pergunta reescrita da nota B?", [i["pergunta"] for i in saida["fila"]])
        novo = R.coletar_cards(self.notas)[1]
        outra = next(c for c in novo if c["pergunta"].startswith("Pergunta reescrita"))["chave"]
        code, saida, _ = roda("gravar", "--estado", self.estado, "--hoje", "2026-11-26",
                              "--resultado", f"{outra}=acerto", *self.notas)
        self.assertEqual(code, 0)
        self.assertEqual([o["chave"] for o in saida["orfaos"]], [k[pergunta]])
        depois = self.le_estado().splitlines()
        self.assertEqual(depois[:len(antes.splitlines())], antes.splitlines())
        self.assertEqual(len(depois), len(antes.splitlines()) + 1)

    def test_conferir_lista_a_orfa_como_aviso_e_sai_0(self):
        k = self.chaves()
        self.grava(f"{k['Pergunta da nota B?']}=acerto")
        Path(self.notas[1]).write_text(NOTA_B.replace("nota B?", "nota C?"), encoding="utf-8")
        code, saida, _ = roda("conferir", "--estado", self.estado, *self.notas)
        self.assertEqual(code, 0)
        self.assertEqual(len(saida["orfaos"]), 1)
        self.assertTrue(any("órfã" in a for a in saida["avisos"]))


class Conferir(Base):
    def confere(self, texto):
        Path(self.estado).write_text(texto, encoding="utf-8")
        return roda("conferir", "--estado", self.estado, *self.notas)

    def entrada(self, chave="a" * 12, vence="2026-11-26", data="2026-11-25", intervalo=1, nota="01-a"):
        return f"- `{chave}` — {nota} — intervalo {intervalo} — vence {vence} — acerto, {data} — Começo da pergunta"

    def test_arquivo_valido_sai_0(self):
        code, saida, _ = self.confere(FRONT + self.entrada() + "\n")
        self.assertEqual((code, saida["ok"], saida["erros"]), (0, True, []))

    def test_linha_malformada_sai_1(self):
        code, saida, _ = self.confere(FRONT + self.entrada() + "\n- `xyz` — sem o resto\n")
        self.assertEqual(code, 1)
        self.assertFalse(saida["ok"])
        self.assertTrue(any("fora do formato" in e for e in saida["erros"]))

    def test_chave_repetida_sai_1(self):
        code, saida, _ = self.confere(FRONT + self.entrada() + "\n" + self.entrada(vence="2026-11-27", intervalo=2) + "\n")
        self.assertEqual(code, 1)
        self.assertTrue(any("repetida" in e for e in saida["erros"]))

    def test_data_invalida_e_intervalo_zero_saem_1(self):
        code, saida, _ = self.confere(FRONT + self.entrada(vence="2026-13-45") + "\n")
        self.assertEqual(code, 1)
        self.assertTrue(any("data inválida" in e for e in saida["erros"]))
        code, saida, _ = self.confere(FRONT + self.entrada(intervalo=0, vence="2026-11-25") + "\n")
        self.assertEqual(code, 1)

    def test_linha_que_viraria_card_sai_1(self):
        for extra in ("Q: pergunta perdida", "texto com a::b"):
            code, saida, _ = self.confere(FRONT + self.entrada() + "\n" + extra + "\n")
            self.assertEqual(code, 1, extra)

    def test_arquivo_inexistente_sai_1(self):
        code, saida, _ = roda("conferir", "--estado", self.estado, *self.notas)
        self.assertEqual((code, saida["ok"]), (1, False))

    def test_vencimento_fora_da_regra_e_so_aviso(self):
        code, saida, _ = self.confere(FRONT + self.entrada(vence="2026-12-30") + "\n")
        self.assertEqual(code, 0)
        self.assertTrue(any("difere" in a for a in saida["avisos"]))


class LinhaDeComando(unittest.TestCase):
    def test_vencidos_por_subprocesso_imprime_json_em_utf8(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "01-a.md").write_text("Q: Qual é a pergunta com acentuação?\nA: Esta.\n\n---\n", encoding="utf-8")
            r = subprocess.run([sys.executable, "-I", str(SCRIPT), "vencidos", "--estado", str(Path(tmp) / "nao" / "revisao.md"),
                                "--hoje", "2026-11-25", str(Path(tmp) / "01-a.md")],
                               capture_output=True, check=False)
            self.assertEqual(r.returncode, 0, r.stderr)
            saida = json.loads(r.stdout.decode("utf-8"))
            self.assertEqual(saida["fila"][0]["pergunta"], "Qual é a pergunta com acentuação?")
            self.assertIn("acentuação".encode("utf-8"), r.stdout)


if __name__ == "__main__":
    unittest.main()
