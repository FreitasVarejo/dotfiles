// Extensão `plano`: o modo plano do Claude Code. `shift+tab` ou `/plan` ligam e desligam; ligado, a sessão só lê.
// O que passa está em `plano.ts` (ferramentas) e `leitura.py` (shell); aqui a cola.
//
// - A recusa é no `tool_call`: a lista de ferramentas do modelo não muda. Esta extensão carrega antes da `travas`
//   (ordem do nome), então o que o plano recusa não chega a perguntar ao dono. O `deny.json`, as perguntas e as
//   travas seguem valendo sobre o que passa.
// - O `bash` que outra extensão roda (o script de uma skill) pergunta por `pedir.ts`.
// - O subagente lançado no plano não escreve até o fim; qualquer outro não escreve enquanto a sessão principal está
//   nele. Vale a variável e o arquivo de `agents/pi/subagente.ts`.
// - O `exit_plan_mode` mostra o plano e pergunta se executa. Sem tela, o modo fica.
// - O `!` do dono e os comandos dele (`/rewind`) não passam pelo modo.
// - O modo fica ao recarregar, no `/new`, no `/resume` e ao retomar a sessão.
//
// A API vem de docs/extensions.md do pi (`tool_call`, `registerShortcut`, `registerCommand`, `registerTool`,
// `before_agent_start`, `getAllTools`, `appendEntry`, `ctx.ui.setStatus`, `ctx.ui.select`); uma versão nova se
// confere lá.
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent"
import { Text } from "@earendil-works/pi-tui"
import { mkdtempSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { Type } from "typebox"
import { ENV_PLANO, ENV_SINAL_DO_PLANO, subagente } from "../../subagente.ts"
import { publica } from "./pedir.ts"
import { herdado, motivo, recusaDaFerramenta, recusaDoComando, SECAO, SECAO_DO_FILHO } from "./plano.ts"

/** O tipo da entrada que guarda o modo na sessão, e a chave que o leva a um `/new` ou `/reload`. */
const ENTRADA = "modo-plano"
const PASSAGEM = Symbol.for("dotfiles:plano:passagem")

const CONTINUAR = "Continuar planejando"
const EXECUTAR = "Executar o plano"

export default function (pi: ExtensionAPI) {
  const filho = Boolean(subagente())
  let ligado = false
  /** A pasta do arquivo que diz aos subagentes que o modo está ligado. */
  let pasta: string | undefined

  const ativo = () => (filho ? herdado() : ligado)

  /** O caminho do arquivo. A pasta só some quando o pi sai: apagá-la antes soltaria um subagente ainda de pé. */
  const sinal = () => {
    if (!pasta) {
      const nova = mkdtempSync(join(tmpdir(), "pi-plano-"))
      process.once("exit", () => rmSync(nova, { recursive: true, force: true }))
      pasta = nova
    }
    return join(pasta, "ligado")
  }

  const recusa = async (
    ferramenta: string,
    entrada: Record<string, unknown>,
    cwd: string,
    parar?: AbortSignal,
  ): Promise<string | undefined> => {
    if (!ativo()) return
    let porque: string | undefined
    try {
      porque =
        ferramenta === "bash"
          ? await recusaDoComando(String(entrada.command ?? ""), cwd, parar)
          : recusaDaFerramenta(ferramenta, pi.getAllTools().find((tool) => tool.name === ferramenta)?.annotations)
    } catch (error) {
      porque = "não deu para conferir a chamada: " + (error as Error).message
    }
    if (porque) return motivo(porque, filho)
  }

  publica({
    recusa,
    ambiente: (): Record<string, string> =>
      filho ? {} : { [ENV_PLANO]: ligado ? "1" : "", [ENV_SINAL_DO_PLANO]: sinal() },
  })

  pi.on("tool_call", async (event, ctx) => {
    const reason = await recusa(event.toolName, event.input as Record<string, unknown>, ctx.cwd, ctx.signal)
    if (reason) return { block: true, reason }
  })

  pi.on("before_agent_start", (event) => {
    if (ativo()) event.systemPromptOptions.sections.modo_plano = filho ? SECAO_DO_FILHO : SECAO
  })

  if (filho) return

  const mostra = (ctx: ExtensionContext) => {
    if (!ctx.hasUI) return
    const texto = ligado ? ctx.ui.theme.fg("warning", "modo plano: só leitura (shift+tab sai)") : undefined
    ctx.ui.setStatus(ENTRADA, texto)
  }

  /** Põe o modo no lugar, sem guardar: o arquivo dos subagentes e a tela. */
  const aplica = (ctx: ExtensionContext, para: boolean) => {
    ligado = para
    if (para) writeFileSync(sinal(), "")
    else if (pasta) rmSync(join(pasta, "ligado"), { force: true })
    mostra(ctx)
  }

  const muda = (ctx: ExtensionContext, para: boolean) => {
    aplica(ctx, para)
    pi.appendEntry(ENTRADA, { ligado: para })
    if (ctx.hasUI) ctx.ui.notify(para ? "Modo plano ligado: só leitura." : "Modo plano desligado.", "info")
  }

  pi.registerShortcut("shift+tab", {
    description: "Liga e desliga o modo plano (só leitura)",
    handler: async (ctx) => muda(ctx, !ligado),
  })

  pi.registerCommand("plan", {
    description: "Liga e desliga o modo plano (só leitura)",
    handler: async (_args, ctx) => muda(ctx, !ligado),
  })

  pi.registerTool({
    name: "exit_plan_mode",
    label: "Plano pronto",
    description:
      "Só no modo plano: mostra o plano ao dono e pergunta se executa. Chame quando o plano estiver pronto, com ele " +
      "inteiro. Aprovado, o modo sai e você executa.",
    promptSnippet: "No modo plano, apresenta o plano e pergunta se executa",
    parameters: Type.Object({ plan: Type.String({ description: "O plano inteiro, em Markdown" }) }),
    exposure: "model-only",
    executionMode: "sequential",
    renderCall(args, tema) {
      return new Text(tema.fg("toolTitle", tema.bold("plano")) + "\n" + String(args.plan ?? ""), 0, 0)
    },
    async execute(_id, params, signal, _onUpdate, ctx) {
      const responde = (text: string, terminate?: boolean) => ({
        content: [{ type: "text" as const, text }],
        details: {},
        terminate,
      })
      if (!ligado) throw new Error("O modo plano não está ligado: siga sem esta ferramenta.")
      if (!ctx.hasUI) return responde("Sem tela para perguntar: o modo plano fica. Responda com o plano e pare.")
      // Na tela o plano está logo acima; fora dela, só o diálogo o mostra.
      const titulo = ctx.mode === "tui" ? "Executar o plano acima?" : "Executar o plano?\n\n" + params.plan
      // O primeiro é o do Enter: quem está digitando não aprova sem querer.
      const escolha = await ctx.ui.select(titulo, [CONTINUAR, EXECUTAR], { signal })
      if (escolha !== EXECUTAR) {
        return responde("O dono quer continuar planejando. Pare e espere o que ele vai dizer.", true)
      }
      muda(ctx, false)
      return responde("O dono aprovou o plano, e o modo plano saiu. Execute o plano agora.")
    },
  })

  pi.on("session_start", (event, ctx) => {
    const passagem = globalThis as { [PASSAGEM]?: boolean }
    const vinha = passagem[PASSAGEM]
    delete passagem[PASSAGEM]
    const entrada = ctx.sessionManager
      .getEntries()
      .filter((e: any) => e.type === "custom" && e.customType === ENTRADA)
      .pop() as { data?: { ligado?: boolean } } | undefined
    const guardado = Boolean(entrada?.data?.ligado)
    // Ligado na sessão que saiu ou na que entra, fica ligado; e a que entra o guarda, para quando for retomada.
    aplica(ctx, Boolean(vinha) || guardado)
    if (ligado && !guardado) pi.appendEntry(ENTRADA, { ligado })
  })

  pi.on("session_shutdown", (event) => {
    if (event.reason !== "quit") (globalThis as { [PASSAGEM]?: boolean })[PASSAGEM] = ligado
  })
}
