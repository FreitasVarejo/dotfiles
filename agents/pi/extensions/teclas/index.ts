// Extensão `teclas`: `shift+↑` e `shift+↓` sobem e descem o nível de pensamento, parando nas pontas. O pi não tem
// ação nativa para isso; o resto das teclas combinadas é ação dele e mora em `agents/pi/keybindings.json`, que
// o setup mescla.
//
// A API vem de docs/extensions.md do pi (`registerShortcut`, `getThinkingLevel`, `setThinkingLevel`) e de
// dist/models.js do pi-ai (`getSupportedThinkingLevels`); uma versão nova se confere lá.
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent"
import { getSupportedThinkingLevels } from "@earendil-works/pi-ai"

export default function (pi: ExtensionAPI) {
  const passo = (sentido: 1 | -1) => (ctx: ExtensionContext) => {
    if (!ctx.model) return
    const niveis = getSupportedThinkingLevels(ctx.model)
    if (niveis.length < 2) return ctx.ui.notify("este modelo não tem níveis de pensamento", "info")
    const atual = niveis.indexOf(pi.getThinkingLevel())
    const para = Math.min(Math.max(atual + sentido, 0), niveis.length - 1)
    if (para === atual) return ctx.ui.notify(`pensamento no ${sentido > 0 ? "máximo" : "mínimo"}: ${niveis[atual]}`, "info")
    pi.setThinkingLevel(niveis[para])
  }

  pi.registerShortcut("shift+up", { description: "Sobe o nível de pensamento", handler: passo(1) })
  pi.registerShortcut("shift+down", { description: "Desce o nível de pensamento", handler: passo(-1) })
}
