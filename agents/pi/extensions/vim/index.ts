// Extensão `vim`: o prompt do pi com modo INSERT, NORMAL e VISUAL. A lógica está em `vim.ts`, a cola com o
// editor do pi em `editor.ts`; aqui só os ganchos.
//
// O modo aparece embaixo do rodapé (status `vim-modo`). Cada prompt começa no INSERT. `ctrl+r` é refazer no
// NORMAL e, no INSERT, pede a busca no histórico pelo evento `historico:buscar` (a extensão `historico` atende).
// Quem quer tomar o Esc pergunta antes por `pedir.ts` se ele é do editor.
//
// A API vem de docs/extensions.md do pi (`setEditorComponent`, `setStatus`, `pi.events`); uma versão nova se
// confere lá.
import { CustomEditor, type ExtensionAPI } from "@earendil-works/pi-coding-agent"
import { CURSOR_MARKER, decodePrintableKey, matchesKey, visibleWidth } from "@earendil-works/pi-tui"
import { editorComVim } from "./editor.ts"
import { publica } from "./pedir.ts"

const NOMES = { insert: "INSERT", normal: "NORMAL", visual: "VISUAL", "visual-linha": "VISUAL LINE" }

export default function (pi: ExtensionAPI) {
  const Editor = editorComVim(CustomEditor, { matchesKey, decodePrintableKey, visibleWidth, CURSOR_MARKER })

  let editor: InstanceType<typeof Editor> | undefined
  publica(() => editor?.usaOEsc() ?? false)

  pi.on("session_start", (_event, ctx) => {
    if (ctx.mode !== "tui") return
    ctx.ui.setEditorComponent((tui, theme, keybindings) => (editor = new Editor(tui, theme, keybindings, {
      modo: (modo: keyof typeof NOMES) => ctx.ui.setStatus("vim-modo", NOMES[modo]),
      buscar: () => pi.events.emit("historico:buscar", ctx),
    })))
  })
}
