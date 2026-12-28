// Extensão `historico`: o histórico de prompts do pi, com data, e a busca nele. Abre com `ctrl+r` no INSERT do
// vim (o evento `historico:buscar` que a extensão `vim` emite) ou com `/historico`; o escolhido substitui o
// texto do prompt. Guarda o que se digita e envia, e os comandos `!`; comando de barra de extensão ou do pi não
// passa pelo evento `input` e fica de fora.
//
// O arquivo é `historico.jsonl` no diretório de config do pi, no formato de `agents/comum/historico.ts`, onde
// mora também a lista da busca. A API vem de docs/extensions.md do pi (`input`, `user_bash`, `registerCommand`,
// `pi.events`, `ctx.ui.custom`) e do pi-tui (`Input`); uma versão nova se confere lá.
import { join } from "node:path"
import { getAgentDir, type ExtensionAPI, type ExtensionContext } from "@earendil-works/pi-coding-agent"
import { Input, matchesKey, truncateToWidth, visibleWidth } from "@earendil-works/pi-tui"
import { anexar, buscarNoHistorico, lerRegistros, opcoesDoHistorico } from "../../../comum/historico.ts"
import type { Opcao } from "../../../comum/historico.ts"

const VISIVEIS = 10
const arquivo = () => join(getAgentDir(), "historico.jsonl")

/** O componente da busca: o campo e a lista, da mais nova para a mais antiga. */
function busca(opcoes: Opcao<string>[], tema: any, teclas: any, pronto: (texto: string | undefined) => void) {
  const campo = new Input()
  let marcada = 0
  const achadas = () => buscarNoHistorico(campo.getValue(), opcoes)
  const anda = (passo: number) => {
    marcada = Math.max(0, Math.min(marcada + passo, achadas().length - 1))
  }
  return {
    get focused() {
      return campo.focused
    },
    set focused(valor: boolean) {
      campo.focused = valor
    },
    invalidate() {
      campo.invalidate()
    },
    handleInput(data: string) {
      if (teclas.matches(data, "tui.select.cancel")) return pronto(undefined)
      if (teclas.matches(data, "tui.select.confirm")) return pronto(achadas()[marcada]?.value)
      if (teclas.matches(data, "tui.select.up")) return anda(-1)
      if (matchesKey(data, "ctrl+r") || teclas.matches(data, "tui.select.down")) return anda(1)
      const antes = campo.getValue()
      campo.handleInput(data)
      if (campo.getValue() !== antes) marcada = 0
    },
    render(largura: number): string[] {
      const lista = achadas()
      const de = Math.max(0, Math.min(marcada - VISIVEIS / 2, lista.length - VISIVEIS))
      const linhas = [
        tema.fg("dim", truncateToWidth("Histórico · enter usa · esc volta · ctrl+r mais antigo", largura)),
        ...campo.render(largura),
      ]
      if (lista.length === 0) linhas.push(tema.fg("dim", truncateToWidth(opcoes.length === 0 ? "  nada no histórico" : "  nada encontrado", largura)))
      lista.slice(de, de + VISIVEIS).forEach((opcao, i) => {
        const esta = de + i === marcada
        const quando = opcao.footer ?? ""
        const espaco = Math.max(1, largura - visibleWidth(quando) - 4)
        const titulo = truncateToWidth(opcao.title, espaco, "…")
        const folga = " ".repeat(Math.max(0, espaco - visibleWidth(titulo)) + 2)
        const linha = (esta ? tema.fg("accent", "→ " + titulo) : "  " + titulo) + folga + tema.fg("dim", quando)
        linhas.push(truncateToWidth(linha, largura))
      })
      return linhas
    },
  }
}

export default function (pi: ExtensionAPI) {
  const guarda = async (texto: string, ctx: ExtensionContext) => {
    if (texto.trim() === "") return
    try {
      await anexar({ display: texto, pastedContents: {}, timestamp: Date.now(), project: ctx.cwd,
        sessionId: ctx.sessionManager.getSessionId() }, arquivo())
    } catch {
      // o histórico é uma conveniência: falhar não pode atrapalhar o envio
    }
  }

  pi.on("input", async (event, ctx) => {
    // `/nome` de uma skill já chega como `/skill:nome` (a extensão `apelidos`): guarda o nome curto, o que o dono digita.
    if (event.source === "interactive") await guarda(event.text.replace(/^\/skill:/, "/"), ctx)
  })
  pi.on("user_bash", async (event, ctx) => {
    await guarda((event.excludeFromContext ? "!!" : "!") + event.command, ctx)
  })

  let aberta = false
  const abre = async (ctx: ExtensionContext) => {
    if (ctx.mode !== "tui" || aberta) return
    aberta = true
    try {
      const opcoes = opcoesDoHistorico(await lerRegistros(arquivo()))
      const escolhido = await ctx.ui.custom<string | undefined>((_tui, tema, teclas, pronto) => busca(opcoes, tema, teclas, pronto))
      if (escolhido !== undefined) ctx.ui.setEditorText(escolhido)
    } finally {
      aberta = false
    }
  }

  pi.events.on("historico:buscar", (ctx) => abre(ctx as ExtensionContext))
  pi.registerCommand("historico", {
    description: "Busca no histórico de prompts",
    handler: async (_args, ctx) => abre(ctx),
  })
}
