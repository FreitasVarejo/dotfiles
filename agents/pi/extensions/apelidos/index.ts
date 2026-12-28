// Extensão `apelidos`: os nomes que o dono digita no Claude Code e no OpenCode. A lógica está em
// `apelidos.ts`; aqui só os ganchos.
//
// `/nome` de uma skill vira o `/skill:nome` do pi antes de ele expandir a skill. `/clear` é o `/new`, `/exit` o
// `/quit`; `/usage` e `/context` dizem na tela o que o `/session` do pi calcula. Os comandos embutidos do pi não
// se sobrescrevem, e nenhum destes nomes é um deles.
//
// A API vem de docs/extensions.md do pi (`input`, `registerCommand`, `getCommands`, `ctx.newSession`,
// `ctx.shutdown`, `ctx.getContextUsage`); uma versão nova se confere lá.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent"
import { contextReport, skillAlias, usageReport } from "./apelidos.ts"

export default function (pi: ExtensionAPI) {
  pi.on("input", (event) => {
    if (event.source === "extension") return
    const text = skillAlias(event.text, pi.getCommands())
    if (text !== undefined) return { action: "transform" as const, text, images: event.images }
  })

  pi.registerCommand("clear", {
    description: "Começa uma sessão nova (como o /new)",
    handler: async (_args, ctx) => {
      await ctx.newSession()
    },
  })
  pi.registerCommand("exit", {
    description: "Sai do pi (como o /quit)",
    handler: async (_args, ctx) => ctx.shutdown(),
  })
  pi.registerCommand("usage", {
    description: "Tokens e custo desta sessão",
    handler: async (_args, ctx) => ctx.ui.notify(usageReport(ctx.sessionManager.getEntries()), "info"),
  })
  pi.registerCommand("context", {
    description: "Quanto da janela de contexto está em uso",
    handler: async (_args, ctx) => ctx.ui.notify(contextReport(ctx.getContextUsage()), "info"),
  })
}
