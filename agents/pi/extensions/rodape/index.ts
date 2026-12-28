// Extensão `rodape`: o rodapé do pi é a linha do `claude-statusline` (modelo, contexto, saída), com o custo da
// sessão e o nível de pensamento acrescentados aqui; embaixo, o modo do vim e o status das outras extensões.
// Substitui o rodapé padrão. A lógica está em `rodape.ts`.
//
// A API vem de docs/extensions.md do pi (`ctx.ui.setFooter`, `getContextUsage`, `sessionManager`,
// `getThinkingLevel`); uma versão nova se confere lá.
import { execFile } from "node:child_process"
import { fileURLToPath } from "node:url"
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent"
import { truncateToWidth } from "@earendil-works/pi-tui"
import { complemento, entradaDoStatusline, linhaDosStatus } from "./rodape.ts"

const STATUSLINE = fileURLToPath(new URL("../../../statusline/claude-statusline", import.meta.url))
const EVENTOS = ["message_end", "turn_end", "agent_settled", "model_select", "thinking_level_select", "session_compact",
  "session_tree"] as const

/** A primeira linha do script, ou nada se ele não rodar. */
function statusline(entrada: string): Promise<string | undefined> {
  return new Promise((resolve) => {
    const filho = execFile("bash", [STATUSLINE], { timeout: 5000 }, (erro, saida) => resolve(erro ? undefined : saida.split("\n")[0]))
    filho.stdin?.on("error", () => {})
    filho.stdin?.end(entrada)
  })
}

export default function (pi: ExtensionAPI) {
  let linha = ""
  let pedido = 0
  let redesenha = () => {}

  const atualiza = async (ctx: ExtensionContext) => {
    if (ctx.mode !== "tui") return
    const este = ++pedido
    // Tudo o que sai do `ctx` é lido antes da espera: trocada a sessão, ele não vale mais.
    const modelo = ctx.model
    const entrada = entradaDoStatusline({ modelo, contexto: ctx.getContextUsage(), ramo: ctx.sessionManager.getBranch() })
    const depois = complemento(ctx.sessionManager.getEntries(), modelo, pi.getThinkingLevel())
    const saida = await statusline(entrada)
    // Só a resposta do pedido mais novo entra: a de um antigo pode chegar depois.
    if (este !== pedido) return
    linha = (saida ?? modelo?.name ?? modelo?.id ?? "?") + depois
    redesenha()
  }

  pi.on("session_start", async (_event, ctx) => {
    if (ctx.mode !== "tui") return
    ctx.ui.setFooter((tui, _tema, dados) => {
      redesenha = () => tui.requestRender()
      return {
        invalidate() {},
        render(largura: number) {
          const status = linhaDosStatus(dados.getExtensionStatuses())
          return [linha, status].filter(Boolean).map((texto) => truncateToWidth(texto, largura))
        },
      }
    })
    await atualiza(ctx)
  })
  for (const evento of EVENTOS) {
    pi.on(evento as "turn_end", (_event, ctx) => {
      void atualiza(ctx)
    })
  }
}
