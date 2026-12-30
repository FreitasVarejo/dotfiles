// As cópias do `/rewind`: o que cada arquivo era antes e depois de cada `edit` e `write` desta sessão, e como voltar.
// Não importa o pacote do pi, para o teste de `agents/tests/` carregar este arquivo no Node: escreva só sintaxe que o
// Node apaga (sem enum nem parameter property) e importe com `.ts`.
//
// A pasta da sessão tem um diário (`diario.jsonl`, uma linha antes da escrita e outra depois) e o conteúdo dos
// arquivos pelo hash dele, em `copias/`. Fica fora de qualquer repo, só para o dono (pasta 0700, arquivo 0600): pode
// ter conteúdo sensível.
//
// Voltar a um momento é pôr cada arquivo como estava antes da primeira escrita depois dele. Cada volta também entra
// no diário, com o que havia antes dela. Não volta link (simbólico ou físico) nem o que não é arquivo comum.
import { execFileSync } from "node:child_process"
import { createHash, randomUUID } from "node:crypto"
import {
  appendFileSync, chmodSync, closeSync, constants, existsSync, fchmodSync, lstatSync, mkdirSync, openSync,
  readdirSync, readFileSync, realpathSync, renameSync, rmSync, statSync, unlinkSync, writeFileSync,
} from "node:fs"
import { basename, dirname, join } from "node:path"

/** Quantos dias sem mexer até as cópias de uma sessão serem apagadas. */
export const DIAS = 30

export type Foto =
  | { tipo: "ausente" }
  | { tipo: "arquivo"; hash: string; modo: number }
  | { tipo: "fora"; motivo: string }

type Linha =
  | { t: "antes"; id: string; caminho: string; quando: number; foto: Foto; volta?: boolean }
  | { t: "depois"; id: string; foto: Foto }

export type Registro = { caminho: string; quando: number; antes: Foto; depois?: Foto; volta?: boolean }

export type Item = {
  caminho: string
  alvo: Foto
  atual: Foto
  /** O que a sessão deixou na última escrita; sem ele, não se sabe. */
  ultimo?: Foto
  /** Mudou por fora desde que a sessão escreveu: não se sobrescreve sem o sim do dono. */
  porFora: boolean
  /** Por que este não volta. */
  naoVolta?: string
}

/** O caminho com os links das pastas resolvidos; o último nome fica como é, para um link não ser seguido. */
export function chave(caminho: string): string {
  return join(pastaReal(dirname(caminho)), basename(caminho))
}

function pastaReal(pasta: string): string {
  try {
    return realpathSync(pasta)
  } catch {
    const acima = dirname(pasta)
    return acima === pasta ? pasta : join(pastaReal(acima), basename(pasta))
  }
}

export function iguais(a: Foto, b: Foto): boolean {
  if (a.tipo === "arquivo") return b.tipo === "arquivo" && a.hash === b.hash && a.modo === b.modo
  return a.tipo === b.tipo
}

function hashDe(bytes: Buffer): string {
  return createHash("sha256").update(bytes).digest("hex")
}

function olha(caminho: string): { foto: Foto; bytes?: Buffer } {
  let st
  try {
    st = lstatSync(caminho)
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return { foto: { tipo: "ausente" } }
    throw error
  }
  if (st.isSymbolicLink()) return { foto: { tipo: "fora", motivo: "é um link" } }
  if (!st.isFile()) return { foto: { tipo: "fora", motivo: "não é um arquivo comum" } }
  if (st.nlink > 1) return { foto: { tipo: "fora", motivo: "tem mais de um nome (link físico)" } }
  const bytes = readFileSync(caminho)
  return { foto: { tipo: "arquivo", hash: hashDe(bytes), modo: st.mode & 0o7777 }, bytes }
}

export class Copias {
  pasta: string

  constructor(pasta: string) {
    this.pasta = pasta
  }

  private diario(): string {
    return join(this.pasta, "diario.jsonl")
  }

  private copia(hash: string): string {
    return join(this.pasta, "copias", hash)
  }

  private garante(): void {
    for (const pasta of [dirname(this.pasta), this.pasta, join(this.pasta, "copias")]) {
      mkdirSync(pasta, { recursive: true, mode: 0o700 })
      chmodSync(pasta, 0o700)
    }
  }

  private guarda(caminho: string): Foto {
    const { foto, bytes } = olha(caminho)
    if (foto.tipo === "arquivo" && !existsSync(this.copia(foto.hash))) {
      // Com o nome do hash só a cópia inteira: uma interrompida pela metade não vale.
      const meio = this.copia(foto.hash) + "." + randomUUID()
      try {
        writeFileSync(meio, bytes!, { mode: 0o600 })
        renameSync(meio, this.copia(foto.hash))
      } finally {
        rmSync(meio, { force: true })
      }
    }
    return foto
  }

  private anota(linha: Linha): void {
    appendFileSync(this.diario(), JSON.stringify(linha) + "\n", { mode: 0o600 })
  }

  /** Guarda o que o arquivo é agora, antes de ser escrito. Devolve o id para o `depois`; lança se não guardar. */
  antes(caminho: string, volta?: boolean): string {
    this.garante()
    const alvo = chave(caminho)
    const id = randomUUID()
    this.anota({ t: "antes", id, caminho: alvo, quando: Date.now(), foto: this.guarda(alvo), volta })
    return id
  }

  /** Guarda o que a escrita deixou. */
  depois(id: string): void {
    const caminho = this.linhas().find((linha) => linha.id === id && linha.t === "antes")
    if (caminho?.t !== "antes") return
    this.anota({ t: "depois", id, foto: this.guarda(caminho.caminho) })
  }

  private linhas(): Linha[] {
    let texto: string
    try {
      texto = readFileSync(this.diario(), "utf8")
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code === "ENOENT") return []
      throw error
    }
    const linhas: Linha[] = []
    for (const linha of texto.split("\n")) {
      try {
        const dados = JSON.parse(linha) as Linha
        if (dados && typeof dados.id === "string") linhas.push(dados)
      } catch {
        // linha cortada pela morte do processo: o que veio antes dela vale
      }
    }
    return linhas
  }

  registros(): Registro[] {
    const porId = new Map<string, Registro>()
    for (const linha of this.linhas()) {
      if (linha.t === "antes") {
        porId.set(linha.id, { caminho: linha.caminho, quando: linha.quando, antes: linha.foto, volta: linha.volta })
      } else {
        const registro = porId.get(linha.id)
        if (registro) registro.depois = linha.foto
      }
    }
    return [...porId.values()]
  }

  /** O que muda para os arquivos voltarem ao que eram no momento `desde` (milissegundos). */
  planejar(desde: number): Item[] {
    const porCaminho = new Map<string, Registro[]>()
    for (const registro of this.registros()) {
      porCaminho.set(registro.caminho, [...(porCaminho.get(registro.caminho) ?? []), registro])
    }
    const itens: Item[] = []
    for (const [caminho, lista] of porCaminho) {
      const primeiro = lista.findIndex((registro) => registro.quando >= desde)
      if (primeiro < 0) continue
      const alvo = lista[primeiro].antes
      const ultimo = lista[lista.length - 1].depois
      const base = { caminho, alvo, ultimo, porFora: false }
      if (pastaReal(dirname(caminho)) !== dirname(caminho)) {
        itens.push({ ...base, atual: { tipo: "fora", motivo: "" }, naoVolta: "a pasta dele virou um link" })
        continue
      }
      let atual: Foto
      try {
        atual = olha(caminho).foto
      } catch (error) {
        const motivo = "não dá para ler: " + (error as NodeJS.ErrnoException).code
        itens.push({ ...base, atual: { tipo: "fora", motivo }, naoVolta: motivo })
        continue
      }
      const fora = alvo.tipo === "fora" ? alvo : atual.tipo === "fora" ? atual : undefined
      if (fora) {
        itens.push({ ...base, atual, naoVolta: fora.motivo })
        continue
      }
      if (iguais(atual, alvo)) continue
      // Também o que mudou entre duas escritas da sessão: voltar passaria por cima.
      const entre = lista.some((registro, i) => {
        const anterior = lista[i - 1]?.depois
        return i > primeiro && !registro.volta && anterior !== undefined && !iguais(registro.antes, anterior)
      })
      itens.push({ ...base, atual, porFora: entre || !ultimo || !iguais(atual, ultimo) })
    }
    return itens
  }

  /** Põe o arquivo como `item.alvo`. Lança se ele mudou desde o `planejar` ou se não der para escrever. */
  aplicar(item: Item): void {
    const { caminho, alvo } = item
    if (item.naoVolta || alvo.tipo === "fora") throw new Error(item.naoVolta ?? "não volta")
    if (chave(caminho) !== caminho || !iguais(olha(caminho).foto, item.atual)) {
      throw new Error("mudou enquanto se perguntava")
    }
    const bytes = alvo.tipo === "arquivo" ? readFileSync(this.copia(alvo.hash)) : undefined
    if (alvo.tipo === "arquivo" && hashDe(bytes!) !== alvo.hash) throw new Error("a cópia dele está estragada")
    const id = this.antes(caminho, true)
    try {
      if (alvo.tipo === "ausente") return unlinkSync(caminho)
      mkdirSync(dirname(caminho), { recursive: true })
      if (chave(caminho) !== caminho) throw new Error("a pasta dele virou um link")
      // Sobre o próprio arquivo, sem seguir um link posto no lugar dele; o que não existe é criado.
      const novo = item.atual.tipo === "ausente" ? constants.O_CREAT | constants.O_EXCL : constants.O_TRUNC
      const fd = openSync(caminho, constants.O_WRONLY | constants.O_NOFOLLOW | novo, 0o600)
      try {
        writeFileSync(fd, bytes!)
        fchmodSync(fd, alvo.modo)
      } finally {
        closeSync(fd)
      }
    } finally {
      this.depois(id)
    }
  }

  /** O diff de um estado a outro, para mostrar ao dono. `agora` lê o arquivo; o resto vem das cópias. */
  diff(caminho: string, de: Foto | "agora", para: Foto | "agora", rotulos: [string, string]): string {
    const arquivo = (foto: Foto | "agora") => {
      if (foto === "agora") return existsSync(caminho) ? caminho : "/dev/null"
      return foto.tipo === "arquivo" ? this.copia(foto.hash) : "/dev/null"
    }
    const args = ["-u", "--label", rotulos[0], "--label", rotulos[1], "--", arquivo(de), arquivo(para)]
    try {
      return execFileSync("diff", args, { encoding: "utf8", maxBuffer: 16 << 20, stdio: ["ignore", "pipe", "ignore"] })
    } catch (error) {
      const saida = (error as { status?: number; stdout?: string }).stdout
      return (error as { status?: number }).status === 1 && saida ? saida : "(não deu para mostrar o diff)\n"
    }
  }

  apaga(): void {
    rmSync(this.pasta, { recursive: true, force: true })
  }
}

/** Apaga as cópias das sessões paradas há mais de `DIAS` dias, menos a `atual`. */
export function limpar(raiz: string, atual: string, agora: number = Date.now()): void {
  let nomes: string[]
  try {
    nomes = readdirSync(raiz)
  } catch {
    return
  }
  for (const nome of nomes) {
    const pasta = join(raiz, nome)
    if (pasta === atual) continue
    try {
      const diario = join(pasta, "diario.jsonl")
      const mexida = statSync(existsSync(diario) ? diario : pasta).mtimeMs
      if (agora - mexida > DIAS * 24 * 60 * 60 * 1000) rmSync(pasta, { recursive: true, force: true })
    } catch {
      // outra sessão apagando ao mesmo tempo
    }
  }
}
