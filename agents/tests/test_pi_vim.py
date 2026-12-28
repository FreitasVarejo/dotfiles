"""O vim do prompt do pi (agents/pi/extensions/vim/).

`Logica`: `vim.ts` no Node, um caso por movimento e operador, com um editor de brinquedo que aplica o que ele
responde. `NoEditorDoPi`: `editor.ts` sobre o `CustomEditor` do pi instalado, com os bytes que o terminal manda:
é o que confere cada parte privada usada. `Glue`: a extensão num `pi` falso, no Node."""

import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
import pi_instalado

PKG = Path(__file__).resolve().parents[1]
EXT = PKG / "pi" / "extensions" / "vim"
NODE = shutil.which("node")

# O editor de brinquedo: texto com `|` no cursor; teclas como texto, com <Esc>, <C-r> e <Up> e companhia.
BRINQUEDO = """
const NOMES = { "<Esc>": "escape", "<C-r>": "ctrl+r", "<Up>": "up", "<Down>": "down", "<Left>": "left",
  "<Right>": "right", "<BS>": "backspace", "<Del>": "delete" }
const sep = (s) => [...new Intl.Segmenter().segment(s)].map((p) => p.segment)
function roda(texto, teclas, vim = new m.Vim()) {
  const ate = texto.indexOf("|"), limpo = texto.slice(0, ate) + texto.slice(ate + 1)
  const antes = texto.slice(0, ate).split("\\n")
  let linhas = limpo.split("\\n").map(sep)
  let cursor = { linha: antes.length - 1, col: sep(antes.at(-1)).length }
  const outros = []
  if (vim.modo === "insert") vim.tecla("escape", linhas, { linha: cursor.linha, col: cursor.col + 1 })
  for (const t of teclas.match(/<[A-Za-z-]+>|[\\s\\S]/gu) ?? []) {
    const tecla = NOMES[t] ?? t
    const r = vim.tecla(tecla, linhas, cursor)
    if (r.linhas) linhas = r.linhas
    if (r.cursor) cursor = r.cursor
    if (r.tipo === "passa" && vim.modo === "insert" && !NOMES[t]) {
      linhas[cursor.linha].splice(cursor.col, 0, t)
      cursor = { linha: cursor.linha, col: cursor.col + 1 }
    } else if (["passa", "desfaz", "refaz", "historico", "busca"].includes(r.tipo)) {
      outros.push(r.tipo === "historico" ? "historico" + r.sentido : r.vezes ? r.tipo + r.vezes : r.tipo)
    }
  }
  const saida = linhas.map((l, i) => i === cursor.linha ? [...l.slice(0, cursor.col), "|", ...l.slice(cursor.col)].join("") : l.join(""))
  return { texto: saida.join("\\n"), modo: vim.modo, registro: vim.registro.texto, outros }
}
"""


def node(script):
    done = subprocess.run([NODE, "--no-warnings", "--input-type=module", "-e", script], capture_output=True,
                          text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@unittest.skipUnless(NODE, "node não encontrado: a lógica só se testa com ele")
class Logica(unittest.TestCase):
    def roda(self, casos):
        """[(texto, teclas)] → [resultado]; o cursor começa em NORMAL no caractere depois do `|`."""
        return node('import * as m from "%s"\n%s\nconsole.log(JSON.stringify(%s.map(([a, b]) => roda(a, b))))'
                    % ((EXT / "vim.ts").as_uri(), BRINQUEDO, json.dumps(casos)))

    def confere(self, *casos):
        """(texto, teclas, texto esperado)."""
        saidas = self.roda([[texto, teclas] for texto, teclas, _ in casos])
        for (texto, teclas, esperado), saida in zip(casos, saidas):
            with self.subTest(texto=texto, teclas=teclas):
                self.assertEqual(saida["texto"], esperado)

    def test_h_l_e_setas_param_nas_pontas_da_linha(self):
        self.confere(("abc|d", "h", "ab|cd"), ("abc|d", "9h", "|abcd"), ("|abcd", "l", "a|bcd"),
                     ("|abcd", "9l", "abc|d"), ("ab|cd", "<BS>", "a|bcd"))

    def test_j_e_k_guardam_a_coluna(self):
        self.confere(("abc|def\nx\nabcdef", "j", "abcdef\n|x\nabcdef"), ("abc|def\nx\nabcdef", "jj", "abcdef\nx\nabc|def"),
                     ("abc|def\nx\nabcdef", "2j", "abcdef\nx\nabc|def"), ("abcdef\nx\nab|cdef", "kk", "ab|cdef\nx\nabcdef"),
                     ("|ab\nabcdef", "$j", "ab\nabcde|f"))

    def test_w_para_no_comeco_de_cada_palavra_e_na_linha_vazia(self):
        self.confere(("|foo.bar baz", "w", "foo|.bar baz"), ("|foo.bar baz", "2w", "foo.|bar baz"),
                     ("|foo.bar baz", "W", "foo.bar |baz"), ("fo|o\n\n  bar", "w", "foo\n|\n  bar"),
                     ("fo|o\n\n  bar", "2w", "foo\n\n  |bar"), ("foo |bar", "9w", "foo ba|r"),
                     ("|ação já", "w", "ação |já"))

    def test_b_volta_ao_comeco_da_palavra(self):
        self.confere(("foo.bar ba|z", "b", "foo.bar |baz"), ("foo.bar |baz", "b", "foo.|bar baz"),
                     ("foo.bar |baz", "B", "|foo.bar baz"), ("foo.bar baz|", "3b", "foo|.bar baz"),
                     ("foo\n|bar", "b", "|foo\nbar"), ("  |x", "b", "|  x"))

    def test_e_vai_ao_fim_da_palavra(self):
        self.confere(("|foo.bar baz", "e", "fo|o.bar baz"), ("fo|o.bar baz", "e", "foo|.bar baz"),
                     ("|foo.bar baz", "E", "foo.ba|r baz"), ("|foo.bar baz", "2E", "foo.bar ba|z"),
                     ("fo|o\n\nbar", "e", "foo\n\nba|r"))

    def test_zero_circunflexo_e_cifrao(self):
        self.confere(("  foo b|ar", "0", "|  foo bar"), ("  foo b|ar", "^", "  |foo bar"),
                     ("|  foo bar", "$", "  foo ba|r"), ("|ab\ncd", "2$", "ab\nc|d"))

    def test_gg_e_G_vao_a_linha_no_primeiro_nao_branco(self):
        self.confere(("a\nb|\n  c", "gg", "|a\nb\n  c"), ("|a\nb\n  c", "G", "a\nb\n  |c"),
                     ("|a\nb\nc", "2G", "a\n|b\nc"), ("a\nb\n|c", "2gg", "a\n|b\nc"))

    def test_f_t_F_T_e_repetir(self):
        self.confere(("|a,b,c,d", "f,", "a|,b,c,d"), ("|a,b,c,d", "2f,", "a,b|,c,d"), ("|a,b,c,d", "f,;", "a,b|,c,d"),
                     ("|a,b,c,d", "f,;,", "a|,b,c,d"), ("a,b,c,|d", "F,", "a,b,c|,d"), ("|a,b,c,d", "t,", "|a,b,c,d"),
                     ("|a,b,c,d", "t,;", "a,|b,c,d"), ("a,b,c,|d", "T,", "a,b,c,|d"), ("a,b,c,|d", "T,;", "a,b,|c,d"),
                     ("|abc", "fz", "|abc"))

    def test_dw_de_db_e_companhia(self):
        self.confere(("|foo bar baz", "dw", "|bar baz"), ("|foo bar baz", "2dw", "|baz"),
                     ("|foo bar baz", "d2w", "|baz"), ("foo |bar\nbaz", "dw", "foo| \nbaz"),
                     ("foo|\n\nbar", "j0dw", "foo\n|bar"), ("|foo bar", "de", "| bar"), ("foo |bar", "db", "|bar"),
                     ("foo.bar |baz", "dB", "|baz"), ("foo |bar", "d0", "|bar"), ("  fo|o", "d^", "  |o"),
                     ("fo|o bar", "d$", "f|o"), ("fo|o bar\nx", "D", "f|o\nx"), ("foo\n|bar", "db", "|bar"))

    def test_d_com_achar_e_repetir(self):
        self.confere(("|a,b,c", "df,", "|b,c"), ("|a,b,c", "dt,", "|,b,c"), ("a,b,|c", "dF,", "a,b|c"),
                     ("a,b,|c", "dT,", "a,b,|c"), ("|a,b,c", "d2f,", "|c"), ("|a,b,c", "f,d;", "a|c"))

    def test_dd_dj_dk_dG_dgg_levam_linhas_inteiras(self):
        self.confere(("a\nb|b\nc", "dd", "a\n|c"), ("a|\nb\nc", "2dd", "|c"), ("so|", "dd", "|"),
                     ("|a\nb\nc", "dj", "|c"), ("a\nb\n|c", "dk", "|a"), ("a\n|b\nc", "dG", "|a"),
                     ("a\nb\n|c", "dgg", "|"), ("a\n|b", "dj", "a\n|b"), ("a\n|b\nc", "d2G", "a\n|c"))
        self.assertEqual(self.roda([["a|\nb\nc", "2dd"]])[0]["registro"], "a\nb")

    def test_x_tira_no_maximo_ate_o_fim_da_linha(self):
        self.confere(("a|bcd", "x", "a|cd"), ("a|bcd", "2x", "a|d"), ("a|bc\nd", "9x", "|a\nd"), ("|\nd", "x", "|\nd"),
                     ("ab|c", "<Del>", "a|b"), ("a👩‍💻|b", "hx", "a|b"))

    def test_c_entra_no_insert_e_cw_nao_leva_o_espaco(self):
        saidas = self.roda([["|foo bar", "cw"], ["fo|o bar", "cwX<Esc>"], ["|a b c", "c2wX<Esc>"],
                            ["foo|   bar", "cwX<Esc>"], ["  |foo\nx", "ccY<Esc>"], ["a |bcd", "CZ<Esc>"],
                            ["a\n|b\nc", "cjZ<Esc>"]])
        self.assertEqual([s["texto"] for s in saidas],
                         ["| bar", "fo|X bar", "|X c", "foo|Xbar", "|Y\nx", "a |Z", "a\n|Z"])
        self.assertEqual(saidas[0]["modo"], "insert")

    def test_ciw_e_objetos_de_palavra(self):
        self.confere(("foo b|ar baz", "diw", "foo | baz"), ("foo b|ar.x", "diW", "foo| "),
                     ("foo|  bar", "diw", "foo|bar"), ("foo b|ar baz", "ciwX<Esc>", "foo |X baz"))

    def test_objetos_de_aspas(self):
        self.confere(('a "b|c d" e', 'di"', 'a "|" e'), ('a| "bc" e', 'di"', 'a "|" e'),
                     ("x 'y|z' w", "ci'Q<Esc>", "x '|Q' w"), ("x `y|z`", "di`", "x `|`"),
                     ('a "b\\"|c" d', 'di"', 'a "|" d'), ('"a" x "b|"', 'di"', '"a" x "|"'),
                     ('sem as|pas', 'di"', 'sem as|pas'), ('a "|" b', 'ci"Z<Esc>', 'a "|Z" b'))

    def test_objetos_de_parenteses_colchetes_e_chaves(self):
        self.confere(("f(a, g(b|), c)", "di(", "f(a, g(|), c)"), ("f(a, |g(b), c)", "di)", "f(|)"),
                     ("f(a|)", "dib", "f(|)"), ("x[1|2]", "di[", "x[|]"), ("{ a|b }", "di}", "{|}"),
                     ("if {\n  a|a\n  bb\n}", "di{", "if {\n|}"), ("if {\n  a|a\n}", "ciBx<Esc>", "if {\n|x\n}"),
                     ("sem |par", "di(", "sem |par"), ("(a) |b", "di(", "(a) |b"), ("a(\nb|c)", "di(", "a(|)"))

    def test_contagem_nos_objetos(self):
        self.confere(("|um dois tres", "d2iw", "|dois tres"), ("um |dois tres", "3diw", "um| "),
                     ("a(b(c|d)e)f", "d2i(", "a(|)f"), ("a(b|)", "d2i(", "a(b|)"), ('x "a|b" y', 'd2i"', "x | y"))

    def test_objeto_vazio_so_vale_para_o_c_e_guarda_o_registro(self):
        saidas = self.roda([["a\n|\nb", "ciwX<Esc>"], ["a\n|\nb", "diw"], ["|ab ()", "yiwf(di("]])
        self.assertEqual([s["texto"] for s in saidas], ["a\n|X\nb", "a\n|\nb", "ab |()"])
        self.assertEqual(saidas[2]["registro"], "ab")

    def test_parenteses_adiante_na_linha(self):
        self.confere(("|f(ab)", "ciwg<Esc>", "|g(ab)"), ("|f(ab)", "di(", "f(|)"), ("|x = [1, 2]", "di[", "x = [|]"),
                     ("sem |nada (\n", "di(", "sem |nada (\n"))

    def test_dw_com_contagem_que_para_numa_linha_vazia(self):
        self.confere(("foo |bar\n\nbaz qux", "d2w", "foo| \nbaz qux"), ("foo |bar\n\nbaz qux", "2dw", "foo| \nbaz qux"),
                     ("foo |bar\n\nbaz qux", "d3w", "foo |qux"), ("|bar\n\nbaz", "d2w", "|baz"))
        self.assertEqual(self.roda([["foo |bar\n\nbaz", "y2w"]])[0]["registro"], "bar\n")

    def test_d_por_varias_linhas_so_com_brancos_em_volta_leva_as_linhas(self):
        self.confere(("|foo\nbar\nx", "d2e", "|x"), ("  |foo bar\nbaz\nx", "d3e", "|x"), ("a |foo\nbar", "d2e", "a| "))

    def test_contagem_alem_da_ultima_linha_nao_faz_nada(self):
        self.confere(("a\n|bc", "2dd", "a\n|bc"), ("a\n|bc", "2ccZ", "a\n|bc"), ("a\n|bc", "d2$", "a\n|bc"), ("a\n|bc", "2$x", "a\n|c"),
                     ("a\n|bc", "2D", "a\n|bc"), ("|a\nb", "5dd", "|"))

    def test_y_p_e_P(self):
        self.confere(("|foo bar", "ywP", "foo| foo bar"), ("|ab", "ylp", "a|ab"), ("|a\nb", "yyp", "a\n|a\nb"),
                     ("a\n  |b", "yyP", "a\n  |b\n  b"), ("|a\nb", "Yjp", "a\nb\n|a"), ("|a\nb\nc", "yjGp", "a\nb\nc\n|a\nb"),
                     ("|ab", "xp", "b|a"), ("|ab cd", "yiw$3p", "ab cdababa|b"), ("|a", "p", "|a"),
                     ("|a\nb", "yy2p", "a\n|a\na\nb"))
        saida = self.roda([["foo |bar", "yb"]])[0]
        self.assertEqual((saida["texto"], saida["registro"]), ("|foo bar", "foo "))

    def test_r_troca_sem_sair_do_normal(self):
        self.confere(("a|bc", "rZ", "a|Zc"), ("a|bcd", "2rZ", "aZ|Zd"), ("a|b", "3rZ", "a|b"), ("a|b", "r<Esc>", "a|b"))

    def test_i_a_I_A_o_O(self):
        self.confere(("a|bc", "iX<Esc>", "a|Xbc"), ("a|bc", "aX<Esc>", "ab|Xc"), ("  a|b", "IX<Esc>", "  |Xab"),
                     ("a|b", "AX<Esc>", "ab|X"), ("|a\nb", "oX<Esc>", "a\n|X\nb"), ("a\n|b", "OX<Esc>", "a\n|X\nb"),
                     ("|", "aX<Esc>", "|X"))

    def test_visual_por_caractere_e_por_linha(self):
        self.confere(("a|bcd", "vld", "a|d"), ("abc|d", "vhhd", "|a"), ("|foo bar", "vey$p", "foo barfo|o"),
                     ("a\n|b\nc", "Vd", "a\n|c"), ("a\n|b\nc", "Vkd", "|c"), ("foo b|ar baz", "viwd", "foo | baz"),
                     ('a "b|c" d', 'vi"d', 'a "|" d'), ("ab|cde", "vlohd", "a|e"), ("|abc", "vlrZ", "|ZZc"),
                     ("|ab\ncd", "Vjr-", "|--\n--"), ("|ab cd", "ywwvep", "ab ab| "), ("|abc", "vlcZ<Esc>", "|Zc"),
                     ("a|bc", "vsZ<Esc>", "a|Zc"), ("|abc", "vv", "|abc"), ("a|bc", "vlx", "|a"),
                     ("|foo\nbar", "vjd", "|ar"), ("x\n|ab", "Vyp", "x\nab\n|ab"))
        saidas = self.roda([["|abc", "v"], ["|abc", "vV"], ["|abc", "v<Esc>"], ["|abc", "Vv"]])
        self.assertEqual([s["modo"] for s in saidas], ["visual", "visual-linha", "normal", "visual"])

    def test_desfazer_e_refazer_vao_para_o_editor_com_a_contagem(self):
        saidas = self.roda([["a|", "u"], ["a|", "3u"], ["a|", "<C-r>"], ["a|", "2<C-r>"]])
        self.assertEqual([s["outros"] for s in saidas], [["desfaz1"], ["desfaz3"], ["refaz1"], ["refaz2"]])

    def test_k_na_primeira_linha_e_j_na_ultima_pedem_o_historico(self):
        saidas = self.roda([["|a\nb", "k"], ["a\n|b", "j"], ["|a\nb", "j"], ["|a", "2k"], ["|a", "dk"]])
        self.assertEqual([s["outros"] for s in saidas], [["historico-1"], ["historico1"], [], [], []])

    def test_esc_cancela_o_comando_pela_metade_e_sozinho_vai_ao_pi(self):
        saidas = self.roda([["a|b", "<Esc>"], ["a|b", "d<Esc>"], ["a|b", "3<Esc>x"], ["a|b", "f<Esc>"]])
        self.assertEqual([s["outros"] for s in saidas], [["passa"], [], [], []])
        self.assertEqual(saidas[2]["texto"], "|a")

    def test_no_insert_so_o_esc_e_o_ctrl_r_sao_do_vim(self):
        saida = node("""import * as m from "%s"
const vim = new m.Vim(), linhas = [["a"]], p = { linha: 0, col: 1 }
console.log(JSON.stringify([vim.tecla("x", linhas, p), vim.tecla("ctrl+r", linhas, p), vim.tecla("escape", linhas, p), vim.modo]))""" % (EXT / "vim.ts").as_uri())
        self.assertEqual(saida, [{"tipo": "passa"}, {"tipo": "busca"}, {"tipo": "sai", "cursor": {"linha": 0, "col": 0}}, "normal"])

    def test_tecla_sem_comando_no_normal_nao_escreve(self):
        self.confere(("a|b", "zq~.", "a|b"), ("a|b", "dzx", "|a"), ("a|b", " ", "a|b"))


EDITOR = """
import * as tui from "%(tui)s/dist/index.js"
import { CustomEditor } from "%(agente)s/dist/modes/interactive/components/custom-editor.js"
import { KeybindingsManager } from "%(agente)s/dist/core/keybindings.js"
import { editorComVim, INTERNOS } from "%(editor)s"
const kb = new KeybindingsManager({})
tui.setKeybindings(kb)
const tela = { terminal: { rows: 40, columns: 80 }, requestRender() {} }
const tema = { borderColor: (s) => s, selectList: {} }
const avisos = [], enviados = [], vistos = []
const Editor = editorComVim(CustomEditor, tui)
const novo = () => new Editor(tela, tema, kb, { modo: (m) => avisos.push(m), buscar: () => avisos.push("busca") })
const editor = novo()
editor.onSubmit = (t) => enviados.push(t)
const ESC = "\\x1b", CTRL_R = "\\x12", ENTER = "\\r"
const digita = (...partes) => partes.forEach((p) => (p.startsWith("\\x1b") ? [p] : [...p]).forEach((t) => editor.handleInput(t)))
const ve = () => vistos.push(editor.getText())
"""


@unittest.skipUnless(NODE and pi_instalado.modulos(), "node ou o pi instalado não encontrado")
class NoEditorDoPi(unittest.TestCase):
    def roda(self, corpo):
        caminhos = {k: v.as_uri() for k, v in pi_instalado.modulos().items()}
        return node(EDITOR % dict(caminhos, editor=(EXT / "editor.ts").as_uri()) + corpo)

    def test_cada_parte_privada_usada_existe_no_pi_instalado(self):
        out = self.roda("""
editor.render(80)
// No protótipo do pi, e não no editor daqui: o `submitValue` sobrescrito passaria sempre.
console.log(JSON.stringify([INTERNOS.metodos.filter((n) => typeof CustomEditor.prototype[n] !== "function"),
  INTERNOS.campos.filter((n) => !(n in editor)), INTERNOS.metodos.length, INTERNOS.campos.length]))""")
        self.assertEqual(out[:2], [[], []])
        self.assertGreater(min(out[2:]), 0)

    def test_texto_encurtado_pelo_pi_com_o_visual_aberto_nao_derruba(self):
        out = self.roda("""
const CTRL_W = "\\x17", saidas = []
for (const comando of ["d", "y", "o", "rZ", "c", "p", "vld"]) {
  editor.setText("")
  digita("um"); editor.handleInput("\\x1b\\r"); digita("dois", ESC, "v")
  editor.handleInput(CTRL_W); editor.handleInput(CTRL_W); editor.handleInput(CTRL_W)
  editor.render(30)
  digita(comando)
  saidas.push(editor.getLines().length)
}
console.log(JSON.stringify(saidas))""")
        self.assertEqual(out, [1] * 7)

    def test_toda_parte_privada_do_codigo_esta_na_lista(self):
        codigo = (EXT / "editor.ts").read_text()
        out = self.roda("console.log(JSON.stringify([INTERNOS.metodos, INTERNOS.campos]))")
        declarados = set(out[0]) | set(out[1])
        publicos = {"getText", "getLines", "getCursor", "getPaddingX", "isShowingAutocomplete", "setText", "render",
                    "handleInput", "onChange", "tui", "focused"}
        # O que é desta classe.
        nossos = {"vim", "liga", "anunciado", "sessao", "refazer", "grafemas", "posicao", "coluna16", "tecla",
                  "anuncia", "novoPrompt",
                  "guardando", "confereRegistro", "anotaRegistro", "empilhados", "copiado", "cursorEm", "escreve", "aplica", "fechaSessao", "desfaz", "refaz", "pinta"}
        usados = set(re.findall(r"(?:this|super)\.([A-Za-z0-9_]+)", codigo))
        self.assertEqual(usados - publicos - nossos - declarados, set())

    def test_o_que_se_digita_e_um_passo_so_do_desfazer_e_o_ctrl_r_refaz(self):
        out = self.roda("""
digita("um texto de varias palavras", ESC); ve()
digita("u"); ve()
digita(CTRL_R); ve()
digita("u", "u", "u"); ve()
console.log(JSON.stringify(vistos))""")
        texto = "um texto de varias palavras"
        self.assertEqual(out, [texto, "", texto, ""])

    def test_operador_e_c_desfazem_de_uma_vez(self):
        out = self.roda("""
digita("foo bar", ESC, "0", "dw"); ve()
digita("u"); ve()
digita(CTRL_R); ve()
digita("cwnovo texto aqui", ESC); ve()
digita("u"); ve()
digita("i", ESC, "u"); ve()
console.log(JSON.stringify(vistos))""")
        self.assertEqual(out, ["bar", "foo bar", "bar", "novo texto aqui", "bar", "foo bar"])

    def test_o_que_o_insert_apaga_ou_troca_de_uma_vez_volta_com_u(self):
        out = self.roda("""
const RASCUNHO = "rascunho longo do dono", CTRL_U = "\\x15", CTRL_W = "\\x17", CIMA = "\\x1b[A"
const casos = [
  () => digita(CTRL_U, ESC, "u"),
  () => digita(CTRL_U, "novo", ESC, "u"),
  () => digita(CTRL_W, CTRL_W, ESC, "u", "u"),
  () => { editor.addToHistory("antigo"); digita("\\x01", CIMA, ESC, "x", "u", "u") },
  () => { editor.setText("do historico"); digita(ESC, "u") },
  () => { editor.setText(""); digita(ESC, "u") },
  () => digita("\\x7f", "o", ESC, "u"),
]
const saidas = casos.map((caso) => {
  editor.setText(""); editor.submitValue()
  digita(RASCUNHO)
  caso()
  return editor.getText()
})
console.log(JSON.stringify(saidas))""")
        rascunho = "rascunho longo do dono"
        # O último: apagar letra a letra continua dentro do passo da digitação.
        self.assertEqual(out, [rascunho] * 6 + [""])

    def test_o_texto_colado_copiado_vale_no_prompt_seguinte(self):
        out = self.roda("""
const cola = (t) => editor.handleInput("\\x1b[200~" + t + "\\x1b[201~")
cola(Array(12).fill("linha").join("\\n"))
digita(ESC, "yy", ENTER)
digita(ESC, "p")
console.log(JSON.stringify([editor.getText().includes("[paste"), editor.getExpandedText().split("linha").length - 1]))""")
        self.assertEqual(out, [False, 12])

    def test_o_rotulo_apagado_ou_renumerado_nao_perde_o_que_foi_copiado(self):
        out = self.roda("""
const cola = (nome) => editor.handleInput("\\x1b[200~" + Array(12).fill(nome).join("\\n") + "\\x1b[201~")
const conta = () => ["um", "dois"].map((n) => editor.getExpandedText().split("\\n").filter((l) => l === n).length)
cola("um")
digita(ESC, "yy", "A", "\\x7f", ESC, "p")
const apagado = conta()
editor.setText(""); editor.submitValue()
cola("um"); editor.handleInput("\\x1b\\r"); cola("dois")
digita(ESC, "k", "yy", "j", "p")
const junto = [conta(), editor.getText().split("[paste").length - 1]
console.log(JSON.stringify([apagado, junto]))""")
        # Com o conteúdo ainda no pi, o `p` repete o rótulo, e não as linhas.
        self.assertEqual(out, [[12, 0], [[24, 12], 3]])

    def test_com_a_pilha_do_desfazer_cheia_o_apagado_ainda_volta(self):
        out = self.roda("""
const palavras = "ab ".repeat(1100)
for (const t of palavras) editor.handleInput(t)
const cheia = editor.undoStack.length
digita("\\x15", ESC, "u")
console.log(JSON.stringify([cheia, editor.getText() === palavras]))""")
        # O teto da pilha do pi é menor que os passos digitados.
        self.assertEqual(out, [1000, True])

    def test_o_refazer_acaba_quando_o_texto_muda(self):
        out = self.roda("""
digita("abc", ESC, "x", "u", "0", "x"); ve()
digita(CTRL_R); ve()
console.log(JSON.stringify(vistos))""")
        self.assertEqual(out, ["bc", "bc"])

    def test_enviar_e_limpar_voltam_ao_insert(self):
        out = self.roda("""
digita("oi", ESC, ENTER)
const depois = editor.vim.modo
digita("x", ESC)
editor.setText("")
digita("y")
console.log(JSON.stringify([enviados, depois, editor.vim.modo, editor.getText(), avisos]))""")
        self.assertEqual(out, [["oi"], "insert", "insert", "y",
                               ["insert", "normal", "insert", "normal", "insert"]])

    def test_ctrl_r_no_insert_pede_a_busca_e_nao_mexe_no_texto(self):
        out = self.roda("""
digita("abc", CTRL_R)
console.log(JSON.stringify([editor.getText(), avisos]))""")
        self.assertEqual(out, ["abc", ["insert", "busca"]])

    def test_k_e_j_nas_pontas_andam_pelo_historico(self):
        out = self.roda("""
editor.addToHistory("primeiro"); editor.addToHistory("segundo")
digita(ESC, "k"); ve()
digita("k"); ve()
digita("j"); ve()
digita("j"); ve()
console.log(JSON.stringify(vistos))""")
        self.assertEqual(out, ["segundo", "primeiro", "segundo", ""])

    def test_esc_no_normal_interrompe_e_as_teclas_de_controle_passam(self):
        out = self.roda("""
let interrompeu = 0, seguinte = 0
editor.onEscape = () => interrompeu++
editor.onAction("app.message.followUp", () => seguinte++)
digita("abc", ESC)
const antes = interrompeu
digita(ESC, "\\x1b\\r")
console.log(JSON.stringify([antes, interrompeu, seguinte, editor.getText()]))""")
        self.assertEqual(out, [0, 1, 1, "abc"])

    def test_o_rotulo_de_um_texto_colado_e_um_passo_so(self):
        out = self.roda("""
editor.handleInput("\\x1b[200~" + Array(12).fill("linha").join("\\n") + "\\x1b[201~")
ve()
digita(ESC, "x"); ve()
digita("u"); ve()
digita("0", "yy", "p")
console.log(JSON.stringify([vistos, editor.getExpandedText().split("\\n").length]))""")
        self.assertEqual(out, [["[paste #1 +12 lines]", "", "[paste #1 +12 lines]"], 24])

    def test_colar_no_normal_e_do_pi(self):
        out = self.roda("""
digita("ab", ESC)
editor.handleInput("\\x1b[200~XY\\x1b[201~"); ve()
console.log(JSON.stringify(vistos))""")
        self.assertEqual(out, ["aXYb"])

    def test_o_modo_visual_pinta_a_selecao(self):
        out = self.roda("""
digita("abcdef", ESC, "0", "l", "v", "ll")
// < > o trecho invertido, _ o cursor.
const limpa = (l) => l.replaceAll("\\x1b[7m", "<").replaceAll("\\x1b[27m", ">").replaceAll("\\x1b[4m", "_")
  .replace(/\\x1b\\[[0-9;]*m|\\x1b_pi:c\\x07/g, "")
editor.focused = true
const umaLinha = limpa(editor.render(30)[1])
digita(ESC, "o", "gh", ESC, "V", "k")
const porLinha = editor.render(30).slice(1, 3).map(limpa)
console.log(JSON.stringify([umaLinha, porLinha, editor.render(30).map((l) => tui.visibleWidth(l))]))""")
        self.assertEqual(out[0].rstrip(), "a<b><c>_def")
        self.assertEqual([l.rstrip() for l in out[1]], ["<a>_b<c><d><e><f>", "<g><h>"])
        self.assertEqual(set(out[2]), {30})


@unittest.skipUnless(NODE and pi_instalado.modulos(), "node ou o pi instalado não encontrado")
class Glue(unittest.TestCase):
    def test_a_extensao_liga_o_editor_so_na_tela_e_diz_o_modo_no_status(self):
        mods = pi_instalado.modulos()
        # O `index.ts` importa o pacote do pi pelo nome: o gancho de resolução aponta para o instalado.
        ganchos = """
import { registerHooks } from "node:module"
const alvo = { "@earendil-works/pi-tui": "%s/dist/index.js",
  "@earendil-works/pi-coding-agent": "%s/dist/modes/interactive/components/custom-editor.js" }
registerHooks({ resolve: (nome, ctx, proximo) => alvo[nome] ? { url: alvo[nome], shortCircuit: true } : proximo(nome, ctx) })
""" % (mods["tui"].as_uri(), mods["agente"].as_uri())
        out = node(ganchos + """
const m = await import("%s")
const tui = await import("@earendil-works/pi-tui")
const { KeybindingsManager } = await import("%s/dist/core/keybindings.js")
const ganchos = {}, status = [], eventos = []
m.default({ on: (n, f) => (ganchos[n] = f), events: { emit: (n) => eventos.push(n) } })
let fabrica = null
const ctx = (mode) => ({ mode, ui: { setEditorComponent: (f) => (fabrica = f), setStatus: (k, v) => status.push([k, v]) } })
ganchos.session_start({}, ctx("rpc"))
const emRpc = fabrica
ganchos.session_start({}, ctx("tui"))
const kb = new KeybindingsManager({})
tui.setKeybindings(kb)
const editor = fabrica({ terminal: { rows: 20 }, requestRender() {} }, { borderColor: (s) => s, selectList: {} }, kb)
for (const t of ["\\x12", "\\x1b", "v"]) editor.handleInput(t)
console.log(JSON.stringify([emRpc, status, eventos]))""" % ((EXT / "index.ts").as_uri(), mods["agente"].as_uri()))
        self.assertEqual(out, [None, [["vim-modo", "INSERT"], ["vim-modo", "NORMAL"], ["vim-modo", "VISUAL"]],
                               ["historico:buscar"]])


if __name__ == "__main__":
    unittest.main()
