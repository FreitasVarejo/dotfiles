// O vim do prompt do pi: modos, movimentos, operadores e registro, sem editor nenhum. Recebe uma tecla, o texto e o
// cursor, e diz o que fazer; quem faz é `editor.ts`. Não importa nada, para o teste de `agents/tests/` rodá-lo no
// Node: escreva só sintaxe que o Node apaga (sem enum nem parameter property).
//
// O que cobre: h j k l, w b e W B E, 0 ^ $, gg G, f F t T ; , ; d c y com movimento, com dd cc yy e com os objetos
// iw iW i" i' i` i( i[ i{ (e ib iB); D C Y x; i a I A o O; p P r u ctrl+r; v e V; números. Fora: macro, registro
// nomeado, `:`, busca, `.`, os objetos `a`; um `iw` com contagem não passa da linha.

export type Pos = { linha: number; col: number }
/** O texto por linha, cada uma em grafemas: um emoji, ou o rótulo de um texto colado, é um passo só. */
export type Linhas = string[][]
export type Modo = "insert" | "normal" | "visual" | "visual-linha"

/** O que quem tem o editor deve fazer com a tecla. */
export type Resultado =
  | { tipo: "nada" }
  | { tipo: "passa" }
  | { tipo: "move"; cursor: Pos }
  /** Uma mudança de texto: um passo do desfazer. */
  | { tipo: "edita"; linhas: Linhas; cursor: Pos }
  /** Entra no INSERT, com a mudança que o comando faz antes (`linhas`). Até o Esc, é um passo só do desfazer. */
  | { tipo: "insere"; linhas: Linhas; cursor: Pos }
  /** Saiu do INSERT. */
  | { tipo: "sai"; cursor: Pos }
  | { tipo: "desfaz"; vezes: number }
  | { tipo: "refaz"; vezes: number }
  /** `k` na primeira linha ou `j` na última: o prompt anterior ou o seguinte. */
  | { tipo: "historico"; sentido: -1 | 1 }
  /** `ctrl+r` no INSERT: a busca no histórico. */
  | { tipo: "busca" }

type Operador = "d" | "c" | "y"
type Achar = { comando: "f" | "F" | "t" | "T"; alvo: string }
type Faixa =
  | { linhas: true; de: number; ate: number }
  /** `de` entra, `ate` não; a coluna pode ser o fim da linha (o tamanho dela). */
  | { linhas: false; de: Pos; ate: Pos }
type Movimento = { para: Pos; tipo: "exclusivo" | "inclusivo" | "linha" }

const NADA: Resultado = { tipo: "nada" }
const PASSA: Resultado = { tipo: "passa" }
const SETAS: Record<string, string> = { left: "h", down: "j", up: "k", right: "l" }
const PARES: Record<string, [string, string]> = {
  "(": ["(", ")"], ")": ["(", ")"], b: ["(", ")"],
  "[": ["[", "]"], "]": ["[", "]"],
  "{": ["{", "}"], "}": ["{", "}"], B: ["{", "}"],
}

const segmentador = new Intl.Segmenter()
const porGrafemas = (texto: string) => [...segmentador.segment(texto)].map((parte) => parte.segment)

/** 0 espaço, 1 palavra, 2 pontuação, 3 o rótulo de um texto colado. Numa WORD, tudo o que não é espaço é um só. */
function classe(grafema: string, grande: boolean): number {
  if (/^\s+$/u.test(grafema)) return 0
  if (grande) return 1
  if (grafema.length > 1 && grafema.startsWith("[paste #")) return 3
  return /^[\p{L}\p{N}_]/u.test(grafema) ? 1 : 2
}

const naoBranco = (linha: readonly string[]) => {
  const i = linha.findIndex((g) => classe(g, false) !== 0)
  return i < 0 ? Math.max(0, linha.length - 1) : i
}

const antes = (a: Pos, b: Pos) => a.linha < b.linha || (a.linha === b.linha && a.col < b.col)

const copia = (linhas: Linhas) => linhas.map((linha) => [...linha])

// --- palavras -----------------------------------------------------------------

/** A posição seguinte entre os caracteres e as linhas vazias; nada depois do último. */
function adiante(linhas: Linhas, p: Pos): Pos | undefined {
  if (p.col + 1 < linhas[p.linha].length) return { linha: p.linha, col: p.col + 1 }
  return p.linha + 1 < linhas.length ? { linha: p.linha + 1, col: 0 } : undefined
}

function atras(linhas: Linhas, p: Pos): Pos | undefined {
  if (p.col > 0) return { linha: p.linha, col: p.col - 1 }
  return p.linha > 0 ? { linha: p.linha - 1, col: Math.max(0, linhas[p.linha - 1].length - 1) } : undefined
}

/** -1 é a linha vazia, que `w` e `b` contam como palavra. */
function classeEm(linhas: Linhas, p: Pos, grande: boolean): number {
  const g = linhas[p.linha][p.col]
  return g === undefined ? -1 : classe(g, grande)
}

/** `w`: o começo da palavra seguinte; sem ela, o fim do texto (a coluna depois do último caractere). */
function proximaPalavra(linhas: Linhas, de: Pos, grande: boolean): Pos {
  const inicial = classeEm(linhas, de, grande)
  let p = adiante(linhas, de)
  while (p && p.linha === de.linha && inicial > 0 && classeEm(linhas, p, grande) === inicial) p = adiante(linhas, p)
  while (p && classeEm(linhas, p, grande) === 0) p = adiante(linhas, p)
  return p ?? { linha: linhas.length - 1, col: linhas[linhas.length - 1].length }
}

/** `e`: o fim da palavra, andando ao menos um. */
function fimDaPalavra(linhas: Linhas, de: Pos, grande: boolean): Pos {
  let p = adiante(linhas, de)
  while (p && classeEm(linhas, p, grande) <= 0) p = adiante(linhas, p)
  if (!p) return { linha: linhas.length - 1, col: Math.max(0, linhas[linhas.length - 1].length - 1) }
  const c = classeEm(linhas, p, grande)
  while (p.col + 1 < linhas[p.linha].length && classe(linhas[p.linha][p.col + 1], grande) === c) p = { linha: p.linha, col: p.col + 1 }
  return p
}

/** `b`: o começo da palavra, andando ao menos um. */
function palavraAnterior(linhas: Linhas, de: Pos, grande: boolean): Pos {
  let p = atras(linhas, de)
  while (p && classeEm(linhas, p, grande) === 0) p = atras(linhas, p)
  if (!p) return { linha: 0, col: 0 }
  const c = classeEm(linhas, p, grande)
  while (c > 0 && p.col > 0 && classe(linhas[p.linha][p.col - 1], grande) === c) p = { linha: p.linha, col: p.col - 1 }
  return p
}

// --- objetos ------------------------------------------------------------------

/** O trecho de mesma classe em volta do cursor, na linha, e os `vezes - 1` seguintes; vazio na linha vazia. */
function objetoPalavra(linhas: Linhas, p: Pos, grande: boolean, vezes: number): Faixa {
  const linha = linhas[p.linha]
  if (linha.length === 0) return { linhas: false, de: p, ate: p }
  const c = classe(linha[p.col], grande)
  let de = p.col
  let ate = p.col + 1
  while (de > 0 && classe(linha[de - 1], grande) === c) de--
  while (ate < linha.length && classe(linha[ate], grande) === c) ate++
  for (let i = 1; i < vezes && ate < linha.length; i++) {
    const seguinte = classe(linha[ate], grande)
    while (ate < linha.length && classe(linha[ate], grande) === seguinte) ate++
  }
  return { linhas: false, de: { linha: p.linha, col: de }, ate: { linha: p.linha, col: ate } }
}

/** Dentro das aspas que cercam o cursor, ou das primeiras depois dele, na linha; com contagem, as aspas também. */
function objetoAspas(linhas: Linhas, p: Pos, aspa: string, vezes: number): Faixa | undefined {
  const onde: number[] = []
  linhas[p.linha].forEach((g, i, linha) => {
    let barras = 0
    while (linha[i - 1 - barras] === "\\") barras++
    if (g === aspa && barras % 2 === 0) onde.push(i)
  })
  for (let i = 0; i + 1 < onde.length; i += 2) {
    if (onde[i + 1] >= p.col) {
      const fora = vezes > 1 ? 1 : 0
      return { linhas: false, de: { linha: p.linha, col: onde[i] + 1 - fora }, ate: { linha: p.linha, col: onde[i + 1] + fora } }
    }
  }
  return undefined
}

/** O par que fecha, de `de` para a frente (ou para trás), contando os aninhados; nada se não houver. */
function parDe(linhas: Linhas, de: Pos, procura: string, outro: string, sentido: 1 | -1): Pos | undefined {
  let fundo = 0
  let linha = de.linha
  let col = de.col
  for (;;) {
    col += sentido
    while (col < 0 || col >= linhas[linha].length) {
      linha += sentido
      if (linha < 0 || linha >= linhas.length) return undefined
      col = sentido > 0 ? 0 : linhas[linha].length - 1
    }
    const g = linhas[linha][col]
    if (g === outro) fundo++
    else if (g === procura && fundo-- === 0) return { linha, col }
  }
}

/**
 * Dentro do par de parênteses, colchetes ou chaves que cerca o cursor, por várias linhas (com contagem, o par de
 * fora); sem nenhum em volta, o próximo que abre na linha.
 */
function objetoPar(linhas: Linhas, p: Pos, [abre, fecha]: [string, string], vezes: number): Faixa | undefined {
  const no = linhas[p.linha][p.col]
  let inicio = no === abre ? p : parDe(linhas, p, abre, fecha, -1)
  if (!inicio) {
    const col = linhas[p.linha].indexOf(abre, p.col + 1)
    if (col >= 0) inicio = { linha: p.linha, col }
  }
  for (let i = 1; i < vezes && inicio; i++) inicio = parDe(linhas, inicio, abre, fecha, -1)
  if (!inicio) return undefined
  const fim = parDe(linhas, inicio, fecha, abre, 1)
  if (!fim || antes(fim, p)) return undefined
  const aberto = inicio.col === linhas[inicio.linha].length - 1
  const fechado = linhas[fim.linha].slice(0, fim.col).every((g) => classe(g, false) === 0)
  // Bloco com o par em linhas próprias: o de dentro são as linhas do meio, como no vim.
  if (aberto && fechado && fim.linha > inicio.linha + 1) return { linhas: true, de: inicio.linha + 1, ate: fim.linha - 1 }
  return { linhas: false, de: { linha: inicio.linha, col: inicio.col + 1 }, ate: fim }
}

function objeto(linhas: Linhas, p: Pos, qual: string, vezes: number): Faixa | undefined {
  if (qual === "w" || qual === "W") return objetoPalavra(linhas, p, qual === "W", vezes)
  if (qual === '"' || qual === "'" || qual === "`") return objetoAspas(linhas, p, qual, vezes)
  return PARES[qual] ? objetoPar(linhas, p, PARES[qual], vezes) : undefined
}

// --- achar na linha -----------------------------------------------------------

function achar(linha: readonly string[], col: number, { comando, alvo }: Achar, vezes: number, repetindo: boolean): number | undefined {
  const sentido = comando === "f" || comando === "t" ? 1 : -1
  const ate = comando === "t" || comando === "T"
  let i = col
  // Repetir um `t` já colado no alvo anda para o seguinte.
  if (repetindo && ate && linha[i + sentido] === alvo) i += sentido
  for (let n = 0; n < vezes; n++) {
    do i += sentido
    while (i >= 0 && i < linha.length && linha[i] !== alvo)
    if (i < 0 || i >= linha.length) return undefined
  }
  return ate ? i - sentido : i
}

const INVERSO = { f: "F", F: "f", t: "T", T: "t" } as const

// --- o vim ----------------------------------------------------------------------

export class Vim {
  modo: Modo = "insert"
  registro = { texto: "", linhas: false }
  private grafemas: (texto: string) => string[]
  private contagem = ""
  private contagemDoOperador = ""
  private operador: Operador | undefined
  private aguarda: string | undefined
  private ancora: Pos = { linha: 0, col: 0 }
  private ultimoAchado: Achar | undefined
  /** A coluna que `j` e `k` procuram; `Infinity` depois de um `$`. */
  private desejada: number | undefined

  constructor(grafemas: (texto: string) => string[] = porGrafemas) {
    this.grafemas = grafemas
  }

  /** Prompt novo: volta ao INSERT. O registro e o último `f` ficam. */
  reinicia(): void {
    this.modo = "insert"
    this.desejada = undefined
    this.limpa()
  }

  /** Há comando pela metade: um Esc só o desfaz. */
  pendente(): boolean {
    return this.operador !== undefined || this.aguarda !== undefined || this.contagem !== ""
  }

  /** A seleção do modo visual, ou nada. `ate` não entra. */
  selecao(cursor: Pos, linhas: Linhas): Faixa | undefined {
    if (this.modo !== "visual" && this.modo !== "visual-linha") return undefined
    this.ajustaAncora(linhas)
    const [de, ate] = antes(cursor, this.ancora) ? [cursor, this.ancora] : [this.ancora, cursor]
    if (this.modo === "visual-linha") return { linhas: true, de: de.linha, ate: ate.linha }
    return { linhas: false, de, ate: { linha: ate.linha, col: ate.col + 1 } }
  }

  /** O Esc muda o modo ou larga um comando pela metade; sem isso ele passa ao pi. */
  usaOEsc(): boolean {
    return this.modo !== "normal" || this.pendente()
  }

  /**
   * `tecla` é o caractere digitado, ou `escape`, `ctrl+r`, `left`, `right`, `up`, `down`, `backspace`, `delete`.
   * `linhas` e `cursor` não são alterados.
   */
  tecla(tecla: string, linhas: Linhas, cursor: Pos): Resultado {
    if (this.modo === "insert") return this.noInsert(tecla, linhas, cursor)
    const linha = Math.max(0, Math.min(cursor.linha, linhas.length - 1))
    const p = { linha, col: Math.max(0, Math.min(cursor.col, linhas[linha].length - 1)) }
    this.ajustaAncora(linhas)
    if (tecla === "escape") {
      if (this.pendente()) {
        this.limpa()
        return NADA
      }
      if (this.modo === "normal") return PASSA
      this.modo = "normal"
      return { tipo: "move", cursor: p }
    }
    if (this.aguarda !== undefined) return this.completa(tecla, linhas, p)
    // No NORMAL as setas são do pi: andam pelas linhas da tela e, nas pontas, pelo histórico.
    if (this.modo === "normal" && !this.operador && SETAS[tecla]) {
      this.limpa()
      this.desejada = undefined
      return PASSA
    }
    const t = SETAS[tecla] ?? (tecla === "backspace" ? "h" : tecla === "delete" ? "x" : tecla)
    if (/^[1-9]$/.test(t) || (t === "0" && this.contagem !== "")) {
      this.contagem += t
      return NADA
    }
    if (t === "ctrl+r") return this.fim({ tipo: "refaz", vezes: this.vezes() })
    return this.modo === "normal" ? this.noNormal(t, linhas, p) : this.noVisual(t, linhas, p)
  }

  /** O pi muda o texto por teclas dele (ctrl+w, ctrl+u) com o visual aberto: a âncora volta para dentro dele. */
  private ajustaAncora(linhas: Linhas): void {
    const linha = Math.max(0, Math.min(this.ancora.linha, linhas.length - 1))
    this.ancora = { linha, col: Math.max(0, Math.min(this.ancora.col, linhas[linha].length - 1)) }
  }

  // --- por modo ---------------------------------------------------------------

  private noInsert(tecla: string, linhas: Linhas, cursor: Pos): Resultado {
    if (tecla === "ctrl+r") return { tipo: "busca" }
    if (tecla !== "escape") return PASSA
    this.modo = "normal"
    this.desejada = undefined
    this.limpa()
    const col = Math.min(cursor.col, linhas[cursor.linha]?.length ?? 0)
    return { tipo: "sai", cursor: { linha: cursor.linha, col: Math.max(0, col - 1) } }
  }

  private noNormal(t: string, linhas: Linhas, p: Pos): Resultado {
    if (this.operador) {
      if (t === this.operador) {
        if (this.semLinhas(linhas, p)) return this.fim(NADA)
        const de = p.linha
        return this.aplica(this.operador, { linhas: true, de, ate: Math.min(linhas.length - 1, de + this.vezes() - 1) }, linhas, p)
      }
      if (t === "i" || "fFtTg".includes(t)) {
        this.aguarda = t
        return NADA
      }
      return this.operaMovimento(t, linhas, p)
    }
    const vezes = this.vezes()
    const linha = linhas[p.linha]
    switch (t) {
      case "d":
      case "c":
      case "y":
        this.operador = t
        this.contagemDoOperador = this.contagem
        this.contagem = ""
        return NADA
      case "f":
      case "F":
      case "t":
      case "T":
      case "g":
      case "r":
        this.aguarda = t
        return NADA
      case "i":
        return this.entra(linhas, p)
      case "a":
        return this.entra(linhas, { linha: p.linha, col: Math.min(linha.length, p.col + 1) })
      case "I":
        return this.entra(linhas, { linha: p.linha, col: linha.length ? naoBranco(linha) : 0 })
      case "A":
        return this.entra(linhas, { linha: p.linha, col: linha.length })
      case "o":
      case "O": {
        const novas = copia(linhas)
        const onde = t === "o" ? p.linha + 1 : p.linha
        novas.splice(onde, 0, [])
        return this.entra(novas, { linha: onde, col: 0 })
      }
      case "v":
      case "V":
        this.modo = t === "v" ? "visual" : "visual-linha"
        this.ancora = p
        return this.fim({ tipo: "move", cursor: p })
      case "u":
        return this.fim({ tipo: "desfaz", vezes })
      case "p":
      case "P":
        return this.cola(t === "p", linhas, p, vezes)
      case "x": {
        if (linha.length === 0) return this.fim(NADA)
        const ate = { linha: p.linha, col: Math.min(linha.length, p.col + vezes) }
        return this.aplica("d", { linhas: false, de: p, ate }, linhas, p)
      }
      case "D":
      case "C": {
        if (this.semLinhas(linhas, p)) return this.fim(NADA)
        const ultima = Math.min(linhas.length - 1, p.linha + vezes - 1)
        const ate = { linha: ultima, col: linhas[ultima].length }
        return this.aplica(t === "D" ? "d" : "c", { linhas: false, de: p, ate }, linhas, p)
      }
      case "Y":
        if (this.semLinhas(linhas, p)) return this.fim(NADA)
        return this.aplica("y", { linhas: true, de: p.linha, ate: Math.min(linhas.length - 1, p.linha + vezes - 1) }, linhas, p)
      default:
        return this.anda(t, linhas, p)
    }
  }

  private noVisual(t: string, linhas: Linhas, p: Pos): Resultado {
    if (t === "v" || t === "V") {
      const alvo = t === "v" ? "visual" : "visual-linha"
      this.modo = this.modo === alvo ? "normal" : alvo
      return this.fim({ tipo: "move", cursor: p })
    }
    if (t === "o") {
      const antiga = this.ancora
      this.ancora = p
      return this.fim({ tipo: "move", cursor: antiga })
    }
    if (t === "i" || "fFtTgr".includes(t)) {
      this.aguarda = t
      return NADA
    }
    const operador = t === "d" || t === "x" ? "d" : t === "c" || t === "s" ? "c" : t === "y" ? "y" : undefined
    const faixa = this.selecao(p, linhas)!
    if (operador) {
      this.modo = "normal"
      return this.aplica(operador, faixa, linhas, faixa.linhas ? p : faixa.de)
    }
    if (t === "p" || t === "P") return this.colaPorCima(faixa, linhas)
    return this.anda(t, linhas, p)
  }

  /** A tecla que um `f`, `g`, `r` ou `i` estava esperando. */
  private completa(tecla: string, linhas: Linhas, p: Pos): Resultado {
    const comando = this.aguarda!
    this.aguarda = undefined
    // Só um caractere serve de alvo.
    if (this.grafemas(tecla).length !== 1) return this.fim(NADA)
    if (comando === "g") {
      if (tecla !== "g") return this.fim(NADA)
      return this.operador ? this.operaMovimento("gg", linhas, p) : this.anda("gg", linhas, p)
    }
    if (comando === "i") {
      const faixa = objeto(linhas, p, tecla, this.vezes())
      if (!faixa) return this.fim(NADA)
      if (this.operador) return this.aplica(this.operador, faixa, linhas, p)
      return this.seleciona(faixa, linhas)
    }
    if (comando === "r") return this.troca(tecla, linhas, p)
    this.ultimoAchado = { comando: comando as Achar["comando"], alvo: tecla }
    const movimento = this.movimentoDeAchar(this.ultimoAchado, linhas, p, false)
    if (!movimento) return this.fim(NADA)
    return this.operador ? this.opera(this.operador, movimento, linhas, p) : this.chega(movimento.para)
  }

  // --- movimentos ---------------------------------------------------------------

  private movimentoDeAchar(qual: Achar, linhas: Linhas, p: Pos, repetindo: boolean): Movimento | undefined {
    const col = achar(linhas[p.linha], p.col, qual, this.vezes(), repetindo)
    if (col === undefined) return undefined
    const paraFrente = qual.comando === "f" || qual.comando === "t"
    return { para: { linha: p.linha, col }, tipo: paraFrente ? "inclusivo" : "exclusivo" }
  }

  /** Para onde `t` leva o cursor, e como um operador conta o caminho; nada se `t` não é movimento. */
  private movimento(t: string, linhas: Linhas, p: Pos): Movimento | undefined {
    const vezes = this.vezes()
    const linha = linhas[p.linha]
    const ultima = linhas.length - 1
    const em = (l: number, col: number): Pos => ({ linha: l, col })
    const repete = (passo: (de: Pos) => Pos) => {
      let para = p
      for (let i = 0; i < vezes; i++) para = passo(para)
      return para
    }
    const grande = t === "W" || t === "B" || t === "E"
    switch (t) {
      case "h":
        return { para: em(p.linha, Math.max(0, p.col - vezes)), tipo: "exclusivo" }
      case "l":
        return { para: em(p.linha, Math.min(linha.length, p.col + vezes)), tipo: "exclusivo" }
      case "j":
      case "k": {
        const l = Math.max(0, Math.min(ultima, p.linha + (t === "j" ? vezes : -vezes)))
        const col = Math.max(0, Math.min(this.desejada ?? p.col, linhas[l].length - 1))
        return { para: em(l, col), tipo: "linha" }
      }
      case "0":
        return { para: em(p.linha, 0), tipo: "exclusivo" }
      case "^":
        return { para: em(p.linha, linha.length ? naoBranco(linha) : 0), tipo: "exclusivo" }
      case "$": {
        if (this.semLinhas(linhas, p)) return undefined
        const l = Math.min(ultima, p.linha + vezes - 1)
        return { para: em(l, Math.max(0, linhas[l].length - 1)), tipo: "inclusivo" }
      }
      case "G":
      case "gg": {
        const pedida = Number(this.contagemDoOperador || this.contagem) || (t === "G" ? ultima + 1 : 1)
        const l = Math.max(0, Math.min(ultima, pedida - 1))
        return { para: em(l, naoBranco(linhas[l])), tipo: "linha" }
      }
      case "w":
      case "W":
        return { para: repete((de) => proximaPalavra(linhas, de, grande)), tipo: "exclusivo" }
      case "e":
      case "E":
        return { para: repete((de) => fimDaPalavra(linhas, de, grande)), tipo: "inclusivo" }
      case "b":
      case "B":
        return { para: repete((de) => palavraAnterior(linhas, de, grande)), tipo: "exclusivo" }
      case ";":
      case ",": {
        const ultimo = this.ultimoAchado
        if (!ultimo) return undefined
        const qual = t === ";" ? ultimo : { comando: INVERSO[ultimo.comando], alvo: ultimo.alvo }
        return this.movimentoDeAchar(qual, linhas, p, true)
      }
      default:
        return undefined
    }
  }

  private anda(t: string, linhas: Linhas, p: Pos): Resultado {
    const semContagem = this.contagem === ""
    if (this.modo === "normal" && semContagem && ((t === "k" && p.linha === 0) || (t === "j" && p.linha === linhas.length - 1))) {
      this.desejada = undefined
      return this.fim({ tipo: "historico", sentido: t === "k" ? -1 : 1 })
    }
    const movimento = this.movimento(t, linhas, p)
    if (!movimento) return this.fim(NADA)
    if (t === "j" || t === "k") {
      this.desejada ??= p.col
      return this.fim({ tipo: "move", cursor: movimento.para })
    }
    const resultado = this.chega(movimento.para, linhas)
    if (t === "$") this.desejada = Infinity
    return resultado
  }

  private chega(para: Pos, linhas?: Linhas): Resultado {
    this.desejada = undefined
    const col = linhas ? Math.max(0, Math.min(para.col, linhas[para.linha].length - 1)) : para.col
    return this.fim({ tipo: "move", cursor: { linha: para.linha, col } })
  }

  // --- operadores ---------------------------------------------------------------

  private operaMovimento(t: string, linhas: Linhas, p: Pos): Resultado {
    const operador = this.operador!
    const grande = t === "W"
    const emPalavra = classeEm(linhas, p, grande) > 0
    if (t === "w" || t === "W") {
      let para = p
      if (operador === "c" && emPalavra) {
        // `cw` numa palavra é `ce`, sem levar o espaço, e a palavra de uma letra só é ela mesma.
        const c = classeEm(linhas, p, grande)
        while (para.col + 1 < linhas[para.linha].length && classe(linhas[para.linha][para.col + 1], grande) === c) {
          para = { linha: para.linha, col: para.col + 1 }
        }
        for (let i = 1; i < this.vezes(); i++) para = fimDaPalavra(linhas, para, grande)
        return this.opera(operador, { para, tipo: "inclusivo" }, linhas, p)
      }
      for (let i = 1; i < this.vezes(); i++) para = proximaPalavra(linhas, para, grande)
      let fim = proximaPalavra(linhas, para, grande)
      if (fim.linha > para.linha) {
        // A última palavra da linha não leva a quebra. Quando ela é uma linha vazia, o trecho vai até essa linha,
        // que sai inteira se o cursor está antes do primeiro não branco da dele.
        const vazia = linhas[para.linha].length === 0
        if (vazia && p.col <= naoBranco(linhas[p.linha])) {
          return this.aplica(operador, { linhas: true, de: p.linha, ate: para.linha }, linhas, p)
        }
        fim = { linha: para.linha, col: linhas[para.linha].length }
      }
      return this.aplica(operador, this.trecho(operador, p, fim, linhas), linhas, p)
    }
    const movimento = this.movimento(t, linhas, p)
    if (!movimento) return this.fim(NADA)
    // `dj` na última linha e `dk` na primeira não fazem nada.
    if ((t === "j" || t === "k") && movimento.para.linha === p.linha) return this.fim(NADA)
    return this.opera(operador, movimento, linhas, p)
  }

  private opera(operador: Operador, movimento: Movimento, linhas: Linhas, p: Pos): Resultado {
    const { para, tipo } = movimento
    if (tipo === "linha") {
      return this.aplica(operador, { linhas: true, de: Math.min(p.linha, para.linha), ate: Math.max(p.linha, para.linha) }, linhas, p)
    }
    const [de, fim] = antes(para, p) ? [para, p] : [p, para]
    let ate = fim
    if (tipo === "inclusivo") ate = { linha: fim.linha, col: Math.min(linhas[fim.linha].length, fim.col + 1) }
    else if (ate.linha > de.linha && ate.col === 0) {
      // A regra do vim para o movimento exclusivo que acaba no começo de uma linha.
      const anterior = ate.linha - 1
      if (de.col <= naoBranco(linhas[de.linha])) return this.aplica(operador, { linhas: true, de: de.linha, ate: anterior }, linhas, p)
      ate = { linha: anterior, col: linhas[anterior].length }
    }
    return this.aplica(operador, this.trecho(operador, de, ate, linhas), linhas, p)
  }

  /** O `d` por várias linhas, só com brancos antes do começo e depois do fim, leva as linhas inteiras. */
  private trecho(operador: Operador, de: Pos, ate: Pos, linhas: Linhas): Faixa {
    const branco = (g: string) => classe(g, false) === 0
    const inteiras = operador === "d" && ate.linha > de.linha
      && linhas[de.linha].slice(0, de.col).every(branco) && linhas[ate.linha].slice(ate.col).every(branco)
    return inteiras ? { linhas: true, de: de.linha, ate: ate.linha } : { linhas: false, de, ate }
  }

  private texto(faixa: Faixa, linhas: Linhas): string {
    if (faixa.linhas) return linhas.slice(faixa.de, faixa.ate + 1).map((l) => l.join("")).join("\n")
    const { de, ate } = faixa
    if (de.linha === ate.linha) return linhas[de.linha].slice(de.col, ate.col).join("")
    const meio = linhas.slice(de.linha + 1, ate.linha).map((l) => l.join(""))
    return [linhas[de.linha].slice(de.col).join(""), ...meio, linhas[ate.linha].slice(0, ate.col).join("")].join("\n")
  }

  private aplica(operador: Operador, faixa: Faixa, linhas: Linhas, p: Pos): Resultado {
    // Trecho vazio (`di(` em `()`): só o `c` faz algo, que é entrar ali; o registro fica.
    if (!faixa.linhas && operador !== "c" && !antes(faixa.de, faixa.ate)) return this.fim(NADA)
    this.registro = { texto: this.texto(faixa, linhas), linhas: faixa.linhas }
    this.desejada = undefined
    if (operador === "y") {
      const inicio = faixa.linhas ? { linha: faixa.de, col: p.col } : faixa.de
      const linha = Math.min(inicio.linha, p.linha)
      const col = faixa.linhas ? p.col : antes(faixa.de, p) ? faixa.de.col : p.col
      return this.fim({ tipo: "move", cursor: { linha, col: Math.max(0, Math.min(col, linhas[linha].length - 1)) } })
    }
    const novas = copia(linhas)
    let cursor: Pos
    if (faixa.linhas) {
      const quantas = faixa.ate - faixa.de + 1
      if (operador === "c") {
        novas.splice(faixa.de, quantas, [])
        return this.entra(novas, { linha: faixa.de, col: 0 })
      }
      novas.splice(faixa.de, quantas)
      if (novas.length === 0) novas.push([])
      const linha = Math.min(faixa.de, novas.length - 1)
      cursor = { linha, col: naoBranco(novas[linha]) }
    } else {
      const { de, ate } = faixa
      novas.splice(de.linha, ate.linha - de.linha + 1, [...linhas[de.linha].slice(0, de.col), ...linhas[ate.linha].slice(ate.col)])
      if (operador === "c") return this.entra(novas, de)
      cursor = { linha: de.linha, col: Math.max(0, Math.min(de.col, novas[de.linha].length - 1)) }
    }
    return this.fim({ tipo: "edita", linhas: novas, cursor })
  }

  private entra(linhas: Linhas, cursor: Pos): Resultado {
    this.modo = "insert"
    this.desejada = undefined
    return this.fim({ tipo: "insere", linhas, cursor })
  }

  private seleciona(faixa: Faixa, linhas: Linhas): Resultado {
    if (faixa.linhas) {
      this.modo = "visual-linha"
      this.ancora = { linha: faixa.de, col: 0 }
      return this.fim({ tipo: "move", cursor: { linha: faixa.ate, col: 0 } })
    }
    if (!antes(faixa.de, faixa.ate)) return this.fim(NADA)
    this.modo = "visual"
    this.ancora = faixa.de
    const fim = faixa.ate.col > 0
      ? { linha: faixa.ate.linha, col: faixa.ate.col - 1 }
      : { linha: faixa.ate.linha - 1, col: Math.max(0, linhas[faixa.ate.linha - 1].length - 1) }
    return this.fim({ tipo: "move", cursor: fim })
  }

  private troca(alvo: string, linhas: Linhas, p: Pos): Resultado {
    const novas = copia(linhas)
    const faixa = this.selecao(p, linhas)
    if (!faixa) {
      const ate = p.col + this.vezes()
      if (ate > linhas[p.linha].length) return this.fim(NADA)
      for (let col = p.col; col < ate; col++) novas[p.linha][col] = alvo
      return this.fim({ tipo: "edita", linhas: novas, cursor: { linha: p.linha, col: ate - 1 } })
    }
    this.modo = "normal"
    const de = faixa.linhas ? { linha: faixa.de, col: 0 } : faixa.de
    const ultima = faixa.linhas ? faixa.ate : faixa.ate.linha
    for (let l = de.linha; l <= ultima; l++) {
      const inicio = l === de.linha ? de.col : 0
      const fim = !faixa.linhas && l === faixa.ate.linha ? faixa.ate.col : novas[l].length
      for (let col = inicio; col < Math.min(fim, novas[l].length); col++) novas[l][col] = alvo
    }
    return this.fim({ tipo: "edita", linhas: novas, cursor: de })
  }

  /** `p` e `P`: o registro depois (ou antes) do cursor, `vezes` vezes. */
  private cola(depois: boolean, linhas: Linhas, p: Pos, vezes: number): Resultado {
    const { texto, linhas: porLinhas } = this.registro
    this.desejada = undefined
    const novas = copia(linhas)
    if (porLinhas) {
      const blocos = Array.from({ length: vezes }, () => texto.split("\n")).flat().map(this.grafemas)
      const onde = depois ? p.linha + 1 : p.linha
      novas.splice(onde, 0, ...blocos)
      return this.fim({ tipo: "edita", linhas: novas, cursor: { linha: onde, col: naoBranco(novas[onde]) } })
    }
    if (texto === "") return this.fim(NADA)
    const col = depois ? Math.min(linhas[p.linha].length, p.col + 1) : p.col
    const fim = this.insere(novas, { linha: p.linha, col }, texto.repeat(vezes))
    const cursor = fim.linha === p.linha ? { linha: fim.linha, col: Math.max(0, fim.col - 1) } : { linha: p.linha, col }
    return this.fim({ tipo: "edita", linhas: novas, cursor })
  }

  /** Visual `p`: o registro toma o lugar da seleção, e a seleção vai para o registro. */
  private colaPorCima(faixa: Faixa, linhas: Linhas): Resultado {
    const colado = this.registro
    this.modo = "normal"
    this.registro = { texto: this.texto(faixa, linhas), linhas: faixa.linhas }
    const novas = copia(linhas)
    if (faixa.linhas) {
      novas.splice(faixa.de, faixa.ate - faixa.de + 1, ...colado.texto.split("\n").map(this.grafemas))
      return this.fim({ tipo: "edita", linhas: novas, cursor: { linha: faixa.de, col: naoBranco(novas[faixa.de]) } })
    }
    const { de, ate } = faixa
    novas.splice(de.linha, ate.linha - de.linha + 1, [...linhas[de.linha].slice(0, de.col), ...linhas[ate.linha].slice(ate.col)])
    const fim = this.insere(novas, de, colado.linhas ? "\n" + colado.texto + "\n" : colado.texto)
    const cursor = fim.linha === de.linha ? { linha: de.linha, col: Math.max(0, fim.col - 1) } : de
    return this.fim({ tipo: "edita", linhas: novas, cursor })
  }

  /** Põe `texto` em `p`, mudando `linhas`; devolve a posição logo depois dele. */
  private insere(linhas: Linhas, p: Pos, texto: string): Pos {
    const partes = texto.split("\n").map(this.grafemas)
    const cabeca = linhas[p.linha].slice(0, p.col)
    const cauda = linhas[p.linha].slice(p.col)
    const fim = { linha: p.linha + partes.length - 1, col: (partes.length === 1 ? cabeca.length : 0) + partes[partes.length - 1].length }
    partes[0] = [...cabeca, ...partes[0]]
    partes[partes.length - 1] = [...partes[partes.length - 1], ...cauda]
    linhas.splice(p.linha, 1, ...partes)
    return fim
  }

  // --- estado do comando --------------------------------------------------------

  /** `2dd` na última linha não faz nada, como no vim. */
  private semLinhas(linhas: Linhas, p: Pos): boolean {
    return this.vezes() > 1 && p.linha === linhas.length - 1
  }

  private vezes(): number {
    return (Number(this.contagemDoOperador) || 1) * (Number(this.contagem) || 1)
  }

  private limpa(): void {
    this.contagem = ""
    this.contagemDoOperador = ""
    this.operador = undefined
    this.aguarda = undefined
  }

  private fim(resultado: Resultado): Resultado {
    this.limpa()
    return resultado
  }
}
