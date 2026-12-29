// O editor do pi com o vim de `vim.ts`. É o único arquivo que toca em parte privada do editor do pi: a lista
// está em `INTERNOS`, e `~/dotfiles/agents/tests/test_pi_vim.py` confere cada uma no pi instalado. Não importa o
// pacote do pi (quem chama passa o `CustomEditor` e as funções do TUI), para o teste rodá-lo no Node: escreva só
// sintaxe que o Node apaga (sem enum nem parameter property).
//
// A API vem de docs/extensions.md do pi (Custom Editor) e de dist/components/editor.js do pi-tui; uma versão nova
// se confere lá.
import { Vim } from "./vim.ts"
import type { Linhas, Modo, Pos, Resultado } from "./vim.ts"

/** O que se usa do editor do pi além da API pública. */
export const INTERNOS = {
  metodos: [
    "segment",
    "setCursorCol",
    "pushUndoSnapshot",
    "undo",
    "exitHistoryBrowsing",
    "cancelAutocomplete",
    "navigateHistory",
    "getVisualLayout",
    "submitValue",
    "expandPasteMarkers",
  ],
  campos: [
    "state",
    "undoStack",
    "pastes",
    "pasteCounter",
    "lastAction",
    "preferredVisualCol",
    "scrollOffset",
    "renderedVisibleLineCount",
    "lastWidth",
    "isInPaste",
    "historyIndex",
  ],
}

export type Tui = {
  matchesKey: (data: string, key: any) => boolean
  decodePrintableKey: (data: string) => string | undefined
  visibleWidth: (texto: string) => number
  CURSOR_MARKER: string
}

export type Liga = {
  /** O modo mudou (e uma vez na criação). */
  modo: (modo: Modo) => void
  /** `ctrl+r` no INSERT. */
  buscar: () => void
}

const segmentador = new Intl.Segmenter()

/** A mudança de `antes` para `depois` tirou mais de um caractere de uma vez. */
function perde(antes: string, depois: string): boolean {
  let i = 0
  while (i < antes.length && antes[i] === depois[i]) i++
  let j = 0
  while (j < antes.length - i && j < depois.length - i && antes[antes.length - 1 - j] === depois[depois.length - 1 - j]) j++
  return [...segmentador.segment(antes.slice(i, antes.length - j))].length > 1
}

const NOMEADAS = ["escape", "ctrl+r", "left", "right", "up", "down", "backspace", "delete"]
// Vídeo invertido, e não `selectedBg`: o tema que o pi monta sem saber as cores do terminal o deixa sem cor.
const SELECIONADO = (texto: string) => "\x1b[7m" + texto + "\x1b[27m"
// Dentro da seleção, o cursor é o caractere sem inversão e sublinhado.
const CURSOR = (texto: string) => "\x1b[4m" + texto + "\x1b[24m"

export function editorComVim(Base: any, tui: Tui): any {
  return class extends Base {
    vim: Vim
    private liga: Liga
    private anunciado: Modo | undefined
    /** A profundidade do desfazer e o texto do começo do trecho digitado: até o Esc, é um passo só. */
    private sessao: { profundidade: number; antes: string } | undefined
    private refazer: { foto: any; depois: string }[] = []
    /** Quantos passos o pi já empilhou: o tamanho da pilha não diz, porque ela tem teto. */
    private empilhados = 0
    private copiado: { registro: object; extenso: string } | undefined

    constructor(tuiDoPi: any, theme: any, keybindings: any, liga: Liga) {
      // O indicador de trabalho na borda do editor, como no editor padrão do pi.
      super(tuiDoPi, theme, keybindings, { embedWorkingStatus: true })
      this.vim = new Vim((texto) => this.grafemas(texto))
      this.liga = liga
      this.novoPrompt()
    }

    pushUndoSnapshot(): void {
      const profundidade = this.undoStack.length
      super.pushUndoSnapshot()
      this.empilhados++
      // Pilha cheia: o pi descarta o passo mais antigo, e o começo do trecho desce um, até o primeiro que resta.
      if (this.sessao && this.undoStack.length === profundidade) {
        this.sessao.profundidade = Math.max(1, this.sessao.profundidade - 1)
      }
    }

    setText(texto: string): void {
      this.guardando(() => super.setText(texto))
      if (texto === "") this.novoPrompt()
    }

    submitValue(): void {
      super.submitValue()
      this.novoPrompt()
    }

    /** O Esc que chegar agora fica no editor: o menu de completar ou o vim. */
    usaOEsc(): boolean {
      return this.isShowingAutocomplete() || this.vim.usaOEsc()
    }

    handleInput(data: string): void {
      const tecla = this.isInPaste || data.includes("\x1b[200~") ? undefined : this.tecla(data)
      const doPi = tecla === undefined
        // O Esc fecha primeiro o menu de completar.
        || (tecla === "escape" && this.isShowingAutocomplete())
        || (this.vim.modo === "insert" && tecla !== "escape" && tecla !== "ctrl+r")
      if (doPi) return this.guardando(() => super.handleInput(data))
      const linhas: Linhas = this.getLines().map((linha: string) => this.grafemas(linha))
      this.confereRegistro()
      const resultado = this.vim.tecla(tecla, linhas, this.posicao(linhas))
      this.anotaRegistro()
      if (resultado.tipo === "passa") return this.guardando(() => super.handleInput(data))
      this.aplica(resultado)
      this.anuncia()
      this.tui.requestRender()
    }

    render(width: number): string[] {
      const saida: string[] = super.render(width)
      if (this.vim.modo !== "visual" && this.vim.modo !== "visual-linha") return saida
      const linhas: Linhas = this.getLines().map((linha: string) => this.grafemas(linha))
      const cursor = this.posicao(linhas)
      const faixa = this.vim.selecao(cursor, linhas)
      if (!faixa) return saida
      const recuo = " ".repeat(Math.min(this.getPaddingX(), Math.max(0, Math.floor((width - 1) / 2))))
      const miolo = Math.max(1, width - recuo.length * 2)
      const fileiras = this.getVisualLayout(this.lastWidth).rows
      const texto = this.getLines()
      // A linha 0 é a borda de cima; depois vêm as fileiras visíveis.
      for (let i = 0; i < this.renderedVisibleLineCount; i++) {
        const fileira = fileiras[this.scrollOffset + i]
        const l = fileira.logicalLine
        const [primeira, ultima] = faixa.linhas ? [faixa.de, faixa.ate] : [faixa.de.linha, faixa.ate.linha]
        if (l < primeira || l > ultima) continue
        const de = !faixa.linhas && l === faixa.de.linha ? this.coluna16(linhas[l], faixa.de.col) : 0
        const ate = !faixa.linhas && l === faixa.ate.linha ? this.coluna16(linhas[l], faixa.ate.col) : texto[l].length
        saida[i + 1] = recuo + this.pinta(fileira, de, ate, cursor.linha === l ? this.getCursor().col : -1, miolo) + recuo
      }
      return saida
    }

    // --- cola -------------------------------------------------------------------

    private grafemas(texto: string): string[] {
      return [...this.segment(texto, "grapheme")].map((parte: any) => parte.segment)
    }

    /** O cursor do pi é em unidades UTF-16; o do vim, em grafemas. */
    private posicao(linhas: Linhas): Pos {
      const { line, col } = this.getCursor()
      let resto = col
      let i = 0
      while (i < linhas[line].length && resto >= linhas[line][i].length) resto -= linhas[line][i++].length
      return { linha: line, col: i }
    }

    private coluna16(linha: readonly string[], col: number): number {
      return linha.slice(0, col).join("").length
    }

    private tecla(data: string): string | undefined {
      const nomeada = NOMEADAS.find((nome) => tui.matchesKey(data, nome))
      if (nomeada) return nomeada
      const digitada = tui.decodePrintableKey(data)
      if (digitada !== undefined) return digitada
      const codigo = data.codePointAt(0) ?? 0
      if (codigo < 32 || codigo === 127 || (codigo >= 128 && codigo < 160)) return undefined
      return this.grafemas(data).length === 1 ? data : undefined
    }

    private anuncia(): void {
      if (this.anunciado === this.vim.modo) return
      this.anunciado = this.vim.modo
      this.liga.modo(this.vim.modo)
    }

    private novoPrompt(): void {
      // `vim` não existe enquanto o construtor do pi ainda corre.
      if (!this.vim) return
      this.vim.reinicia()
      this.refazer = []
      // Quem empilha o texto de partida é a primeira tecla digitada.
      this.sessao = { profundidade: this.undoStack.length + 1, antes: this.getText() }
      this.anuncia()
    }

    private cursorEm(linhas: Linhas, cursor: Pos): void {
      this.state.cursorLine = cursor.linha
      this.setCursorCol(this.coluna16(linhas[cursor.linha], cursor.col))
      this.lastAction = null
    }

    private escreve(linhas: Linhas, cursor: Pos): void {
      this.cancelAutocomplete()
      this.exitHistoryBrowsing()
      this.state.lines = linhas.map((linha) => linha.join(""))
      this.cursorEm(linhas, cursor)
      this.onChange?.(this.getText())
    }

    private aplica(resultado: Resultado): void {
      const linhas: Linhas = this.getLines().map((linha: string) => this.grafemas(linha))
      switch (resultado.tipo) {
        case "move":
          this.cursorEm(linhas, resultado.cursor)
          return
        case "edita":
          this.refazer = []
          this.pushUndoSnapshot()
          this.escreve(resultado.linhas, resultado.cursor)
          return
        case "insere":
          this.refazer = []
          this.pushUndoSnapshot()
          this.sessao = { profundidade: this.undoStack.length, antes: this.getText() }
          this.escreve(resultado.linhas, resultado.cursor)
          return
        case "sai":
          this.cancelAutocomplete()
          this.fechaSessao()
          this.cursorEm(linhas, resultado.cursor)
          return
        case "desfaz":
          for (let i = 0; i < resultado.vezes; i++) this.desfaz()
          return
        case "refaz":
          for (let i = 0; i < resultado.vezes; i++) this.refaz()
          return
        case "historico":
          this.cancelAutocomplete()
          this.navigateHistory(resultado.sentido)
          return
        case "busca":
          this.liga.buscar()
      }
    }

    /**
     * No INSERT, o que apaga ou troca de uma vez (ctrl+u, ctrl+w, o histórico, um `setText`) abre um passo novo
     * do desfazer, como o ctrl+u do Neovim: o que havia antes volta com `u`.
     */
    private guardando(muda: () => void): void {
      if (!this.sessao) return muda()
      const texto = this.getText()
      const empilhados = this.empilhados
      const historico = this.historyIndex
      muda()
      if (!this.sessao) return
      let novos = this.empilhados - empilhados
      if (novos === 0) {
        // O pi desfez ou, ao enviar, esvaziou a pilha: o trecho recomeça daqui.
        if (this.undoStack.length < this.sessao.profundidade) {
          this.sessao = { profundidade: this.undoStack.length + 1, antes: this.getText() }
        }
        return
      }
      if (this.historyIndex === historico && !perde(texto, this.getText())) return
      // O primeiro passo empilhado agora é o texto de antes.
      let foto: any
      while (novos-- > 0) foto = this.undoStack.pop()
      this.fechaSessao(texto)
      this.undoStack.push(foto)
      // O passo novo começa no texto de antes, com a apagada e o que se digitar depois dela.
      this.sessao = { profundidade: this.undoStack.length, antes: texto }
    }

    /** O que o pi empilhou a cada palavra digitada vira um passo só; nada mudou, nenhum passo. */
    private fechaSessao(texto: string = this.getText()): void {
      if (!this.sessao) return
      const { profundidade, antes } = this.sessao
      this.sessao = undefined
      while (this.undoStack.length > profundidade) this.undoStack.pop()
      if (this.undoStack.length === profundidade && texto === antes) this.undoStack.pop()
    }

    /**
     * O registro guarda o rótulo de um texto colado, e o pi esquece ou renumera o conteúdo (ao enviar, ao apagar
     * o rótulo): aí o registro passa a valer pelo que foi copiado, por extenso.
     */
    private confereRegistro(): void {
      const registro = this.vim.registro
      if (this.copiado?.registro !== registro) return
      if (this.expandPasteMarkers(registro.texto) !== this.copiado.extenso) registro.texto = this.copiado.extenso
    }

    private anotaRegistro(): void {
      const registro = this.vim.registro
      if (this.copiado?.registro !== registro) this.copiado = { registro, extenso: this.expandPasteMarkers(registro.texto) }
    }

    private desfaz(): void {
      const texto = this.getText()
      const foto = structuredClone({ state: this.state, pastes: this.pastes, pasteCounter: this.pasteCounter })
      // Um passo que não muda o texto não conta.
      while (this.undoStack.length > 0 && this.getText() === texto) this.undo()
      if (this.getText() !== texto) this.refazer.push({ foto, depois: this.getText() })
    }

    private refaz(): void {
      const passo = this.refazer.pop()
      // Só vale enquanto o texto é o que o desfazer deixou.
      if (!passo || passo.depois !== this.getText()) {
        this.refazer = []
        return
      }
      this.pushUndoSnapshot()
      Object.assign(this.state, passo.foto.state)
      this.pastes = passo.foto.pastes
      this.pasteCounter = passo.foto.pasteCounter
      this.preferredVisualCol = null
      this.lastAction = null
      this.onChange?.(this.getText())
    }

    /** Uma fileira com o trecho `[de, ate)` da linha selecionado e o cursor por cima. */
    private pinta(fileira: any, de: number, ate: number, cursor: number, largura: number): string {
      const inicio = fileira.startCol
      const texto: string = fileira.text
      let saida = ""
      let pos = 0
      for (const g of this.grafemas(texto)) {
        const coluna = inicio + pos
        if (coluna === cursor) saida += (this.focused ? tui.CURSOR_MARKER : "") + CURSOR(g)
        else saida += coluna >= de && coluna < ate ? SELECIONADO(g) : g
        pos += g.length
      }
      // Linha vazia selecionada ainda aparece.
      if (texto === "") saida = cursor >= 0 ? (this.focused ? tui.CURSOR_MARKER : "") + CURSOR(" ") : SELECIONADO(" ")
      return saida + " ".repeat(Math.max(0, largura - Math.max(tui.visibleWidth(texto), texto === "" ? 1 : 0)))
    }
  }
}
