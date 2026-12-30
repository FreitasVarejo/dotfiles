// Extensão `subagentes`: a ferramenta `agent` lança um subagente, um processo `pi` em modo RPC com o próprio
// contexto, e a `send_message` manda outra mensagem a um que já existe, na mesma conversa. A central está em
// `lancador.ts`; aqui só a cola.
//
// - No máximo quatro processos ao mesmo tempo; quem não acha vaga espera na fila.
// - Em segundo plano (`run_in_background`), a ferramenta volta na hora e o relatório entra na conversa quando
//   chega. Sem tela (print, json) nada fica em segundo plano: a sessão acabaria antes dele.
// - O que o subagente perguntaria aparece na tela principal, com o nome dele. Sem tela, é recusado. O pedido de
//   aprovação abre com "No" marcado, para o Enter de quem está digitando não aprovar.
// - O que ele toca conta para as travas da sessão principal (`agents/pi/subagente.ts` e a extensão `travas`).
// - No modo plano ele não escreve (`extensions/plano/`).
// - Fechar, trocar ou recarregar a sessão encerra todos; o `vigia.py` faz o mesmo quando ela morre sem aviso.
//
// Os agentes são os de `agentes.ts`, lidos uma vez por sessão (e de novo quando a pasta passa a ser confiável); a
// lista deles vai no prompt de sistema.
//
// Outra extensão lança um subagente por `pedir.ts`.
//
// O painel abaixo do prompt é o de `painel.ts`: uma linha por subagente, enquanto ele trabalha.
//
// Um subagente não lança outro: nele a extensão não registra nada.
//
// A API vem de docs/extensions.md do pi (`registerTool`, `session_start`, `session_shutdown`, `sendMessage`,
// `before_agent_start`, `appendUsage`, `parseFrontmatter`, `ctx.ui`, `ctx.ui.setWidget`, `ctx.ui.onTerminalInput`); uma
// versão nova se confere lá.
import { parseFrontmatter, truncateHead } from "@earendil-works/pi-coding-agent"
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent"
import { isKeyRelease, matchesKey, truncateToWidth } from "@earendil-works/pi-tui"
import { existsSync } from "node:fs"
import { homedir } from "node:os"
import { Type } from "typebox"
import { trusted } from "../../confianca.ts"
import { quebraLinhas } from "../../saida.ts"
import { ENV_HOOKS, ENV_PAI, ENV_SEM_TELA, subagente } from "../../subagente.ts"
import { argumentos, barrado, carregar, catalogo, mapaDeModelos, type Definicao, type Parse } from "./agentes.ts"
import { Central, type Agente, type Dialogo, type Resposta, type Resultado } from "./lancador.ts"
import { corta, Painel } from "./painel.ts"
import { EVENTO, type Envelope } from "./pedir.ts"
import { ambienteDoPlano } from "../plano/pedir.ts"
import { escEDoEditor } from "../vim/pedir.ts"

/** O `pi` desta sessão, para o subagente ser da mesma instalação e versão. */
function comandoDoPi(): string[] {
  const cli = process.argv[1]
  return cli && existsSync(cli) ? [process.execPath, cli] : ["pi"]
}

export function relatorio(agente: Agente, resultado: Resultado): string {
  const corpo = truncateHead(quebraLinhas(resultado.texto || "(sem texto)"))
  const cortado = corpo.truncated ? "\n\n[relatório cortado: passou do limite de uma ferramenta]" : ""
  const erro = resultado.erro ? "Subagente " + agente.id + " não terminou: " + resultado.erro + "\n\n" : ""
  return erro + corpo.content + cortado
}

export default function (pi: ExtensionAPI) {
  if (subagente()) return

  const home = homedir()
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
      // O `confirm` do pi abre em "Yes" e não aceita outro padrão; o `select` marca a primeira opção.
      const escolha = await tela.ui.select(titulo + "\n" + (pedido.message ?? ""), ["No", "Yes"], {
        signal: sinal,
        blockedKind: "permission",
      })
      return { confirmed: escolha === "Yes" }
    }
    const valor =
      pedido.method === "select"
        ? await tela.ui.select(titulo, pedido.options ?? [], { signal: sinal })
        : pedido.method === "input"
          ? await tela.ui.input(titulo, pedido.placeholder, { signal: sinal })
          : await tela.ui.editor(titulo, pedido.prefill)
    return valor === undefined ? { cancelled: true } : { value: valor }
  }

  let painel: Painel | undefined

  const desenhar = (linhas: string[] | undefined) => {
    const ctx = tela
    if (!ctx || (ctx.mode !== "tui" && ctx.mode !== "rpc")) return
    const onde = { placement: "belowEditor" as const }
    // No terminal a linha se corta na largura; fora dele, quem desenha é o cliente.
    if (ctx.mode === "rpc" || !linhas) return ctx.ui.setWidget("subagentes", linhas, onde)
    const render = (largura: number) => linhas.map((linha) => corta(linha, largura, truncateToWidth))
    ctx.ui.setWidget("subagentes", () => ({ invalidate() {}, render }), onde)
  }

  const daSessao = (): Central =>
    (central ??= new Central({
      pi: comandoDoPi(),
      ganchos: {
        muda: () => {
          // A sessão está fechando: não há onde desenhar.
          if (!tela) return
          painel ??= new Painel(() => ({ agentes: central?.lista() ?? [], cwd: tela?.cwd ?? "" }), desenhar)
          void painel.atualiza()
        },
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

  let lidos: { confiada: boolean; agentes: Map<string, Definicao> } | undefined

  const agentesDe = (ctx: ExtensionContext): Map<string, Definicao> => {
    const confiada = trusted(ctx.cwd, home)
    if (lidos?.confiada !== confiada) {
      const { agentes, avisos } = carregar(ctx.cwd, home, parseFrontmatter as Parse)
      if (ctx.hasUI) for (const aviso of avisos) ctx.ui.notify(aviso, "warning")
      lidos = { confiada, agentes }
    }
    return lidos.agentes
  }

  /** Lança o agente `nome`, ou um `pi` sem agente, que só quem chama por código alcança. */
  const lancar = (
    ctx: ExtensionContext,
    nome: string | undefined,
    descricao: string,
    tarefa: string,
    troca: { modelo?: string; esforco?: string } = {},
  ) => {
    const sessao = {
      modelo: ctx.model ? ctx.model.provider + "/" + ctx.model.id : undefined,
      esforco: pi.getThinkingLevel(),
      mapa: mapaDeModelos(process.env, home),
    }
    let def: Definicao = { nome: "subagente", descricao: "", corpo: "", semFerramentas: [], origem: "pacote" }
    if (nome !== undefined) {
      const regra = barrado(nome, ctx.cwd, home)
      if (regra) throw new Error("Barrado pela regra " + regra + ": não lance este agente nem o contorne.")
      const achado = agentesDe(ctx).get(nome)
      if (!achado) throw new Error("não há agente " + nome + " (há: " + [...agentesDe(ctx).keys()].join(", ") + ")")
      def = achado
    }
    def = { ...def, modelo: troca.modelo ?? def.modelo, esforco: troca.esforco ?? def.esforco }
    const pedido = argumentos(def, sessao, ctx.cwd)
    if (ctx.hasUI) for (const aviso of pedido.avisos) ctx.ui.notify(aviso, "warning")
    return daSessao().lancar({
      tipo: def.nome,
      descricao,
      tarefa,
      cwd: ctx.cwd,
      args: pedido.args,
      revisa: pedido.revisa,
      env: {
        [ENV_PAI]: ctx.sessionManager.getSessionId(),
        [ENV_SEM_TELA]: ctx.hasUI ? "" : "1",
        [ENV_HOOKS]: pedido.hooks ? JSON.stringify(pedido.hooks) : "",
        ...ambienteDoPlano(),
      },
      modelo: pedido.modelo?.slice(pedido.modelo.indexOf("/") + 1),
    })
  }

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

  /** O fim da rodada atual; o sinal que aborta a para. */
  const aguardar = async (agente: Agente, sinal: AbortSignal | undefined): Promise<Resultado> => {
    const fim = agente.fim
    lidas.add(fim)
    const parar = () => central?.interromper(agente.id)
    if (sinal?.aborted) parar()
    sinal?.addEventListener("abort", parar, { once: true })
    try {
      return await fim
    } finally {
      sinal?.removeEventListener("abort", parar)
    }
  }

  /** Espera a rodada, e o Esc a para. */
  const esperar = async (agente: Agente, sinal: AbortSignal | undefined) => {
    const resultado = await aguardar(agente, sinal)
    const texto = relatorio(agente, resultado) + "\n\n[subagente " + agente.id + ": `send_message` continua a conversa]"
    return { content: [{ type: "text" as const, text: texto }], details: { id: agente.id }, isError: !!resultado.erro }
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

  pi.registerTool({
    name: "agent",
    label: "Subagente",
    description:
      "Lança um subagente: um agente com contexto próprio, que sabe da conversa só o que `prompt` disser e devolve " +
      "um relatório. Até quatro rodam ao mesmo tempo.",
    promptSnippet: "Delega uma tarefa a um subagente com contexto próprio",
    parameters: Type.Object({
      subagent_type: Type.String({ description: "O agente, um dos listados no prompt de sistema" }),
      description: Type.String({ description: "A tarefa em poucas palavras; aparece no painel" }),
      prompt: Type.String({ description: "O pedido inteiro ao subagente" }),
      run_in_background: Type.Optional(
        Type.Boolean({ description: "true volta na hora; o relatório entra na conversa quando ele terminar" }),
      ),
    }),
    async execute(_id, params, signal, _onUpdate, ctx) {
      tela = ctx
      const agente = lancar(ctx, params.subagent_type, params.description, params.prompt)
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
    lidos = undefined
    emSegundoPlano.clear()
  })

  pi.events.on(EVENTO, (dados) => {
    const { pedido, responde } = dados as Envelope<ExtensionContext>
    // O barramento só anota o que um ouvinte lança: a recusa volta a quem pediu.
    try {
      const { ctx, agente: nome, descricao, tarefa, modelo, esforco } = pedido
      tela = ctx
      const agente = lancar(ctx, nome, descricao, tarefa, { modelo, esforco })
      const fim = aguardar(agente, pedido.sinal)
      if (pedido.esc && ctx.mode === "tui") {
        const solta = ctx.ui.onTerminalInput((data) => {
          if (isKeyRelease(data) || !matchesKey(data, "escape")) return
          // Com um pedido de aprovação aberto, o Esc é dele; no INSERT do vim, do editor.
          if (central?.lista().some((outro) => outro.perguntando > 0) || escEDoEditor()) return
          central?.interromper(agente.id)
          return { consume: true }
        })
        void fim.finally(solta)
      }
      responde(fim)
    } catch (error) {
      responde(Promise.reject(error))
    }
  })

  pi.on("before_agent_start", (event, ctx) => {
    const permitido = (nome: string) => !barrado(nome, ctx.cwd, home)
    event.systemPromptOptions.sections.agentes = catalogo(agentesDe(ctx), permitido)
  })

  pi.on("session_shutdown", async () => {
    const saindo = central
    painel?.para()
    painel = undefined
    desenhar(undefined)
    central = undefined
    tela = undefined
    await saindo?.fechar()
  })
}
