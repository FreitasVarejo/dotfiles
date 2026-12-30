// Extensão `rewind`: `/rewind` volta a conversa, os arquivos ou os dois para antes de um pedido do dono. As cópias e
// a volta estão em `copias.ts`; aqui a cola.
//
// - O `edit` e o `write` são os do pi, com o mesmo nome: a cópia é tirada na hora de escrever, já dentro da fila do
//   arquivo, então chamada recusada ou que falha antes de escrever não conta. Sem conseguir guardar a cópia, não se
//   escreve.
// - Só volta o que o `edit` e o `write` desta sessão mudaram. O que o shell mudou, o que um subagente editou e links
//   não voltam. Sessão derivada (`/fork`, `/clone`) começa sem cópias: as da origem são dela.
// - As cópias ficam em `rewind/<sessão>/` na config do pi, e valem ao retomar a sessão. São apagadas depois de 30 dias
//   paradas (`copias.ts`), e as de uma sessão que não se grava, quando ela fecha.
// - Arquivo que mudou por fora aparece e só é sobrescrito com o sim do dono. Com um turno em andamento, nada muda.
// - Voltar a conversa é o `/tree` sem resumo: o modelo não é chamado.
//
// Num subagente a extensão não registra nada.
//
// A API vem de docs/extensions.md do pi (`registerTool`, `createEditToolDefinition`, `createWriteToolDefinition`,
// `withFileMutationQueue`, `registerCommand`, `ctx.navigateTree`, `ctx.isIdle`, `getAgentDir`); uma versão nova se
// confere lá.
import { createEditToolDefinition, createWriteToolDefinition, getAgentDir, withFileMutationQueue } from "@earendil-works/pi-coding-agent"
import type { ExtensionAPI, ExtensionCommandContext, ExtensionContext } from "@earendil-works/pi-coding-agent"
import { constants } from "node:fs"
import { access, mkdir, readFile, writeFile } from "node:fs/promises"
import { homedir } from "node:os"
import { join, relative } from "node:path"
import { subagente } from "../../subagente.ts"
import { Copias, limpar, type Item } from "./copias.ts"

/** Linhas de diff na tela: por arquivo e no total. */
const POR_ARQUIVO = 30
const NO_TOTAL = 120

const CONVERSA_E_ARQUIVOS = "Conversa e arquivos"
const SO_CONVERSA = "Só a conversa"
const SO_ARQUIVOS = "Só os arquivos"
const CANCELAR = "Cancelar"
const MANTER = "Manter como está"
const SOBRESCREVER = "Sobrescrever com a versão de antes"
const VOLTAR = "Voltar os arquivos"

/** O pedido numa linha, como o dono o digitou. */
function resumo(content: unknown): string {
  let texto = typeof content === "string" ? content : ""
  if (Array.isArray(content)) texto = content.map((parte) => (parte?.type === "text" ? parte.text : "")).join(" ")
  const skill = texto.match(/^<skill name="([^"]+)"[\s\S]*<\/skill>\s*([\s\S]*)$/)
  if (skill) texto = "/" + skill[1] + " " + skill[2]
  texto = texto.replace(/\s+/g, " ").trim() || "(sem texto)"
  return texto.length > 70 ? texto.slice(0, 69) + "…" : texto
}

export default function (pi: ExtensionAPI) {
  if (subagente()) return

  const home = homedir()
  let atual: { chave: string; copias: Copias; efemera: boolean } | undefined

  const daSessao = (ctx: ExtensionContext): Copias => {
    const id = ctx.sessionManager.getSessionId()
    const efemera = !ctx.sessionManager.getSessionFile()
    // Duas sessões que não se gravam podem ter o mesmo id (`--session-id`): cada processo com as suas.
    const nome = id.replace(/[^A-Za-z0-9_-]/g, "_") + (efemera ? "-efemera-" + process.pid : "")
    if (atual?.chave !== nome) atual = { chave: nome, copias: new Copias(join(getAgentDir(), "rewind", nome)), efemera }
    return atual.copias
  }

  const guardando = async (ctx: ExtensionContext, caminho: string, escreve: () => Promise<void>): Promise<void> => {
    const copias = daSessao(ctx)
    let id: string
    try {
      id = copias.antes(caminho)
    } catch (error) {
      throw new Error("Não foi possível guardar a cópia para o /rewind, então nada foi escrito: " + (error as Error).message)
    }
    try {
      await escreve()
    } finally {
      try {
        copias.depois(id)
      } catch (error) {
        if (ctx.hasUI) ctx.ui.notify("rewind: " + caminho + ": " + (error as Error).message, "warning")
      }
    }
  }

  // Os mesmos de `dist/core/tools/edit.js` e `write.js` do pi, com a cópia antes de escrever.
  const escrita = (ctx: ExtensionContext) => (caminho: string, conteudo: string) =>
    guardando(ctx, caminho, () => writeFile(caminho, conteudo, "utf-8"))

  pi.registerTool({
    ...createEditToolDefinition(process.cwd()),
    execute(id, params, signal, onUpdate, ctx) {
      const operations = {
        readFile: (caminho: string) => readFile(caminho),
        writeFile: escrita(ctx),
        access: (caminho: string) => access(caminho, constants.R_OK | constants.W_OK),
      }
      return createEditToolDefinition(ctx.cwd, { operations }).execute(id, params, signal, onUpdate, ctx)
    },
  })

  pi.registerTool({
    ...createWriteToolDefinition(process.cwd()),
    execute(id, params, signal, onUpdate, ctx) {
      const operations = {
        writeFile: escrita(ctx),
        mkdir: (pasta: string) => mkdir(pasta, { recursive: true }).then(() => {}),
      }
      return createWriteToolDefinition(ctx.cwd, { operations }).execute(id, params, signal, onUpdate, ctx)
    },
  })

  const nome = (ctx: ExtensionContext, caminho: string): string => {
    const dentro = relative(ctx.cwd, caminho)
    if (dentro && !dentro.startsWith("..")) return dentro
    return caminho.startsWith(home + "/") ? "~" + caminho.slice(home.length) : caminho
  }

  const cortado = (diff: string, max: number): string[] => {
    const linhas = diff.replace(/\n$/, "").split("\n")
    if (linhas.length <= max) return linhas
    return [...linhas.slice(0, max), "... mais " + (linhas.length - max) + " linhas"]
  }

  /** O que vai mudar em cada arquivo, com o diff, para antes do sim. */
  const previa = (ctx: ExtensionContext, copias: Copias, itens: Item[]): string => {
    const lista: string[] = []
    const diffs: string[] = []
    for (const item of itens) {
      const quem = nome(ctx, item.caminho)
      const diff = copias.diff(item.caminho, "agora", item.alvo, [quem + " (agora)", quem + " (depois de voltar)"])
      const mais = diff.split("\n").filter((l) => l.startsWith("+") && !l.startsWith("+++")).length
      const menos = diff.split("\n").filter((l) => l.startsWith("-") && !l.startsWith("---")).length
      const verbo = item.alvo.tipo === "ausente" ? "apaga" : item.atual.tipo === "ausente" ? "recria" : "restaura"
      lista.push("- " + verbo + " " + quem + " (+" + mais + " −" + menos + ")" + (item.porFora ? ", mudou por fora" : ""))
      if (diff) diffs.push(...cortado(diff, POR_ARQUIVO))
      else if (item.alvo.tipo === "arquivo" && item.atual.tipo === "arquivo") {
        diffs.push(quem + ": só as permissões, " + item.atual.modo.toString(8) + " → " + item.alvo.modo.toString(8))
      }
    }
    return [...lista, "", ...cortado(diffs.join("\n"), NO_TOTAL)].join("\n")
  }

  /** Os que o dono deixa sobrescrever, dos que mudaram por fora, e os outros; `undefined` se ele desistiu. */
  const escolher = async (ctx: ExtensionContext, copias: Copias, itens: Item[]): Promise<Item[] | undefined> => {
    const fica: Item[] = []
    for (const item of itens) {
      if (!item.porFora) {
        fica.push(item)
        continue
      }
      const quem = nome(ctx, item.caminho)
      const mudanca = item.ultimo
        ? copias.diff(item.caminho, item.ultimo, "agora", [quem + " (como a sessão deixou)", quem + " (agora)"])
        : ""
      const titulo =
        quem + " mudou por fora desta sessão: voltar apaga essa mudança.\n" +
        cortado(mudanca || previa(ctx, copias, [item]), POR_ARQUIVO).join("\n")
      const resposta = await ctx.ui.select(titulo, [MANTER, SOBRESCREVER])
      if (resposta === undefined) return undefined
      if (resposta === SOBRESCREVER) fica.push(item)
    }
    return fica
  }

  const rewind = async (ctx: ExtensionCommandContext) => {
    if (!ctx.hasUI) return
    const ocupado = () => {
      if (ctx.isIdle()) return false
      ctx.ui.notify("Há um turno em andamento: pare com Esc, ou espere, e rode /rewind de novo. Nada mudou.", "warning")
      return true
    }
    if (ocupado()) return

    const copias = daSessao(ctx)
    const pedidos = ctx.sessionManager
      .getBranch()
      .filter((entrada: any) => entrada.type === "message" && entrada.message.role === "user")
      .reverse() as any[]
    if (pedidos.length === 0) return ctx.ui.notify("Não há pedido para voltar.", "info")
    const registros = copias.registros()
    const rotulos = pedidos.map((entrada, i) => {
      const quando = Date.parse(entrada.timestamp)
      const hora = new Date(quando).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })
      const arquivos = new Set(registros.filter((r) => r.quando >= quando).map((r) => r.caminho)).size
      const escritos = arquivos ? " · " + arquivos + (arquivos === 1 ? " arquivo" : " arquivos") : ""
      return i + 1 + ". " + hora + " " + resumo(entrada.message.content) + escritos
    })
    const escolhido = await ctx.ui.select("Voltar para antes de qual pedido?", rotulos)
    if (escolhido === undefined) return
    const pedido = pedidos[rotulos.indexOf(escolhido)]

    const plano = copias.planejar(Date.parse(pedido.timestamp))
    const voltam = plano.filter((item) => !item.naoVolta)
    const avisos = plano
      .filter((item) => item.naoVolta)
      .map((item) => "Não volta: " + nome(ctx, item.caminho) + " (" + item.naoVolta + ").")
    const titulo = [
      "O que voltar?",
      "O que o shell mudou, o que um subagente editou e links não voltam.",
      ...(voltam.length === 0 ? ["Nenhum arquivo editado por esta sessão a voltar."] : []),
      ...avisos,
    ].join("\n")
    const opcoes = voltam.length ? [CONVERSA_E_ARQUIVOS, SO_CONVERSA, SO_ARQUIVOS, CANCELAR] : [SO_CONVERSA, CANCELAR]
    const modo = await ctx.ui.select(titulo, opcoes)
    if (modo === undefined || modo === CANCELAR) return

    let itens: Item[] = []
    if (modo !== SO_CONVERSA) {
      const deixados = await escolher(ctx, copias, voltam)
      if (deixados === undefined) return
      itens = deixados
      if (itens.length) {
        const pergunta = "Voltar estes arquivos?\n" + previa(ctx, copias, itens)
        if ((await ctx.ui.select(pergunta, [CANCELAR, VOLTAR])) !== VOLTAR) return
      }
    }
    // Um relatório de segundo plano pode ter aberto um turno enquanto se perguntava.
    if (ocupado()) return

    const feitos: string[] = []
    const falhas: string[] = []
    for (const item of itens) {
      try {
        await withFileMutationQueue(item.caminho, async () => copias.aplicar(item))
        feitos.push(nome(ctx, item.caminho))
      } catch (error) {
        falhas.push(nome(ctx, item.caminho) + ": " + (error as Error).message)
      }
    }
    if (modo !== SO_ARQUIVOS) {
      try {
        const { cancelled } = await ctx.navigateTree(pedido.id, { summarize: false })
        if (cancelled) falhas.push("a conversa: a volta foi cancelada")
      } catch (error) {
        falhas.push("a conversa: " + (error as Error).message)
      }
    }
    const partes = [
      ...(feitos.length ? ["Voltaram: " + feitos.join(", ") + "."] : []),
      ...(modo !== SO_CONVERSA && itens.length === 0 ? ["Nenhum arquivo mudou."] : []),
      ...(falhas.length ? ["Não voltou: " + falhas.join("; ") + "."] : []),
    ]
    if (partes.length) ctx.ui.notify(partes.join("\n"), falhas.length ? "warning" : "info")
  }

  pi.registerCommand("rewind", {
    description: "Volta a conversa, os arquivos ou os dois para antes de um pedido",
    handler: async (_args, ctx) => rewind(ctx),
  })

  pi.on("session_start", (_event, ctx) => {
    atual = undefined
    const copias = daSessao(ctx)
    limpar(join(getAgentDir(), "rewind"), copias.pasta)
  })

  pi.on("session_shutdown", (event) => {
    // A sessão que não se grava não se retoma: as cópias vão junto. No `reload` ela continua.
    if (atual?.efemera && event.reason !== "reload") atual.copias.apaga()
  })
}
