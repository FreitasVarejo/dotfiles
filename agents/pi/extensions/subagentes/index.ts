// Extensão `subagentes`: a ferramenta `agent` lança um subagente, um processo `pi` em modo RPC com o próprio
// contexto, e a `send_message` manda outra mensagem a um que já existe, na mesma conversa. A central está em
// `lancador.ts`; aqui só a cola.
//
// - No máximo quatro processos ao mesmo tempo; quem não acha vaga espera na fila.
// - Em segundo plano (`run_in_background`), a ferramenta volta na hora e o relatório entra na conversa quando
//   chega. Sem tela (print, json) nada fica em segundo plano: a sessão acabaria antes dele.
// - O que o subagente perguntaria aparece na tela principal, com o nome dele. Sem tela, é recusado.
// - O que ele toca conta para as travas da sessão principal (`agents/pi/subagente.ts` e a extensão `travas`).
// - Fechar, trocar ou recarregar a sessão encerra todos; o `vigia.py` faz o mesmo quando ela morre sem aviso.
//
// Um subagente não lança outro: nele a extensão não registra nada.
//
// A API vem de docs/extensions.md do pi (`registerTool`, `session_start`, `session_shutdown`, `sendMessage`,
// `appendUsage`, `ctx.ui`); uma versão nova se confere lá.
import { truncateHead, type ExtensionAPI, type ExtensionContext } from "@earendil-works/pi-coding-agent"
import { existsSync } from "node:fs"
import { Type } from "typebox"
import { ENV_PAI, ENV_SEM_TELA, subagente } from "../../subagente.ts"
import { Central, type Agente, type Dialogo, type Resposta, type Resultado } from "./lancador.ts"

/** O `pi` desta sessão, para o subagente ser da mesma instalação e versão. */
function comandoDoPi(): string[] {
  const cli = process.argv[1]
  return cli && existsSync(cli) ? [process.execPath, cli] : ["pi"]
}

export function relatorio(agente: Agente, resultado: Resultado): string {
  const corpo = truncateHead(resultado.texto || "(sem texto)")
  const cortado = corpo.truncated ? "\n\n[relatório cortado: passou do limite de uma ferramenta]" : ""
  const erro = resultado.erro ? "Subagente " + agente.id + " não terminou: " + resultado.erro + "\n\n" : ""
  return erro + corpo.content + cortado
}

export default function (pi: ExtensionAPI) {
  if (subagente()) return

  let tela: ExtensionContext | undefined
  let central: Central | undefined
  /** Os de segundo plano, e o que cada um ainda vai entregar, para não entregar duas vezes. */
  const emSegundoPlano = new Set<string>()
  const entregas = new WeakSet<Promise<Resultado>>()
  /** As rodadas que uma ferramenta esperou: o relatório já voltou por ela. */
  const lidas = new WeakSet<Promise<Resultado>>()

  const dialogo = async (agente: Agente, pedido: Dialogo, sinal: AbortSignal): Promise<Resposta> => {
    if (!tela?.hasUI) return { cancelled: true }
    const titulo = "Subagente " + agente.id + " pede aprovação\n" + pedido.title
    if (pedido.method === "confirm") {
      return { confirmed: await tela.ui.confirm(titulo, pedido.message ?? "", { signal: sinal }) }
    }
    const valor =
      pedido.method === "select"
        ? await tela.ui.select(titulo, pedido.options ?? [], { signal: sinal })
        : pedido.method === "input"
          ? await tela.ui.input(titulo, pedido.placeholder, { signal: sinal })
          : await tela.ui.editor(titulo, pedido.prefill)
    return valor === undefined ? { cancelled: true } : { value: valor }
  }

  const daSessao = (): Central =>
    (central ??= new Central({
      pi: comandoDoPi(),
      ganchos: {
        dialogo,
        aviso: (agente, texto, tipo) => tela?.hasUI && tela.ui.notify(agente.id + ": " + texto, tipo),
        uso: (agente, uso) => {
          try {
            const usage = uso.usage as Parameters<ExtensionAPI["appendUsage"]>[0]["usage"]
            pi.appendUsage({ kind: "subagent", provider: uso.provider, model: uso.model, usage, note: agente.id })
          } catch {
            // o custo na tela é uma conveniência
          }
        },
      },
    }))

  const podeSegundoPlano = (ctx: ExtensionContext) => ctx.mode === "tui" || ctx.mode === "rpc"

  /** Entrega na conversa o relatório da rodada atual, quando ele chegar. */
  const entregar = (agente: Agente) => {
    const fim = agente.fim
    if (entregas.has(fim)) return
    entregas.add(fim)
    const dona = central
    void fim.then((resultado) => {
      // Sessão fechada ou trocada: o relatório era da outra.
      if (dona !== central || lidas.has(fim)) return
      pi.sendMessage(
        {
          customType: "subagente",
          content: "O subagente " + agente.id + " (" + agente.descricao + ") terminou.\n\n" + relatorio(agente, resultado),
          display: true,
        },
        { deliverAs: "followUp", triggerTurn: true },
      )
    })
  }

  /** Espera a rodada, e o Esc a para. */
  const esperar = async (agente: Agente, sinal: AbortSignal | undefined) => {
    const parar = () => central?.interromper(agente.id)
    if (sinal?.aborted) parar()
    sinal?.addEventListener("abort", parar, { once: true })
    lidas.add(agente.fim)
    try {
      const resultado = await agente.fim
      const texto = relatorio(agente, resultado) + "\n\n[subagente " + agente.id + ": `send_message` continua a conversa]"
      return { content: [{ type: "text" as const, text: texto }], details: { id: agente.id }, isError: !!resultado.erro }
    } finally {
      sinal?.removeEventListener("abort", parar)
    }
  }

  const noFundo = (agente: Agente, verbo: string) => {
    emSegundoPlano.add(agente.id)
    entregar(agente)
    const estado = agente.estado === "na fila" ? "na fila" : "em segundo plano"
    const texto =
      "Subagente " + agente.id + " " + verbo + " (" + estado + "). O relatório entra na conversa quando ele terminar: " +
      "não invente o que ele vai dizer nem espere em laço."
    return { content: [{ type: "text" as const, text: texto }], details: { id: agente.id } }
  }

  const ambiente = (ctx: ExtensionContext): Record<string, string> => ({
    [ENV_PAI]: ctx.sessionManager.getSessionId(),
    [ENV_SEM_TELA]: ctx.hasUI ? "" : "1",
  })

  pi.registerTool({
    name: "agent",
    label: "Subagente",
    description:
      "Lança um subagente: um agente com contexto próprio, que sabe da conversa só o que `prompt` disser e devolve " +
      "um relatório. Até quatro rodam ao mesmo tempo.",
    promptSnippet: "Delega uma tarefa a um subagente com contexto próprio",
    parameters: Type.Object({
      description: Type.String({ description: "A tarefa em poucas palavras; aparece no painel" }),
      prompt: Type.String({ description: "O pedido inteiro ao subagente" }),
      run_in_background: Type.Optional(
        Type.Boolean({ description: "true volta na hora; o relatório entra na conversa quando ele terminar" }),
      ),
    }),
    async execute(_id, params, signal, _onUpdate, ctx) {
      tela = ctx
      const model = ctx.model
      const args = model ? ["--model", model.provider + "/" + model.id] : []
      args.push("--thinking", pi.getThinkingLevel())
      const agente = daSessao().lancar({
        tipo: "subagente",
        descricao: params.description,
        tarefa: params.prompt,
        cwd: ctx.cwd,
        args,
        env: ambiente(ctx),
        modelo: model?.id,
      })
      if (params.run_in_background && podeSegundoPlano(ctx)) return noFundo(agente, "lançado")
      return esperar(agente, signal)
    },
  })

  pi.registerTool({
    name: "send_message",
    label: "Mensagem ao subagente",
    description:
      "Manda outra mensagem a um subagente desta sessão, que continua a mesma conversa. Se ele está trabalhando, a " +
      "mensagem entra no trabalho em curso.",
    parameters: Type.Object({
      to: Type.String({ description: "O id do subagente, como a ferramenta `agent` o devolveu" }),
      message: Type.String({ description: "A mensagem" }),
      run_in_background: Type.Optional(
        Type.Boolean({ description: "Sem isto, vale o modo com que ele foi lançado" }),
      ),
    }),
    async execute(_id, params, signal, _onUpdate, ctx) {
      tela = ctx
      const agente = daSessao().enviar(params.to, params.message)
      const fundo = params.run_in_background ?? emSegundoPlano.has(agente.id)
      if (fundo && podeSegundoPlano(ctx)) return noFundo(agente, "recebeu a mensagem")
      return esperar(agente, signal)
    },
  })

  pi.on("session_start", (_event, ctx) => {
    tela = ctx
    emSegundoPlano.clear()
  })

  pi.on("session_shutdown", async () => {
    const saindo = central
    central = undefined
    tela = undefined
    await saindo?.fechar()
  })
}
