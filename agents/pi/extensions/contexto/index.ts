// Extensão `contexto`: leva ao pi o contexto que o Claude Code carrega sozinho. A lógica está em
// `agents/comum/contexto.ts`, e o que é só do pi em `contexto.ts`; aqui só os ganchos.
//
// Antes de cada turno, os arquivos de contexto do prompt de sistema são trocados pela lista completa, e a
// memória e as instruções do pi (`agents/pi/instructions.md`) entram como seções. O pi só reenvia o que mudou.
// Depois de `read`, `edit` ou `write`, a regra com `paths:` que casa vai no fim do resultado da ferramenta.
// A confiança na pasta, que o `@import` de fora do repo e o link para fora dele exigem, se lê de
// `agents/pi/confianca.ts`; quem a pergunta é a extensão `travas`, antes do primeiro turno.
// Com `pi -nc` (`--no-context-files`), nada de arquivo de instrução nem regra entra: só a memória.
//
// A API vem de docs/extensions.md do pi (`before_agent_start`, `tool_result`, `session_compact`); uma versão
// nova se confere lá.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent"
import { readFileSync, realpathSync } from "node:fs"
import { homedir } from "node:os"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"
import { trusted } from "../../confianca.ts"
import { contextFiles, memory, pathRules, shown } from "./contexto.ts"
import type { ContextFile } from "./contexto.ts"

// Do caminho real deste arquivo: a extensão entra na config do pi por symlink.
const INSTRUCTIONS = join(dirname(realpathSync(fileURLToPath(import.meta.url))), "..", "..", "instructions.md")

export default function (pi: ExtensionAPI) {
  const home = homedir()
  // O pi não diz às extensões que o dono desligou o contexto; a linha de comando diz.
  const off = process.argv.some((arg) => arg === "-nc" || arg === "--no-context-files")
  // Montado no primeiro turno e refeito depois de compactar, como o Claude Code.
  let cached: { trusted: boolean; files: ContextFile[]; memory: string } | undefined
  // As regras já entregues nesta sessão, e as de chamadas aninhadas à espera da ferramenta de fora.
  const given = new Set<string>()
  const pending = new Map<string, string[]>()

  const forget = () => {
    cached = undefined
    given.clear()
    pending.clear()
  }
  pi.on("session_start", forget)
  pi.on("session_compact", forget)
  pi.on("session_tree", forget)

  pi.on("before_agent_start", (event, ctx) => {
    const options = event.systemPromptOptions
    const sure = trusted(ctx.cwd, home)
    if (cached?.trusted !== sure) {
      const files = off ? [] : contextFiles(ctx.cwd, home, options.contextFiles, sure)
      cached = { trusted: sure, files, memory: memory(ctx.cwd, home) }
    }
    options.contextFiles = cached.files.map((file) => ({ ...file }))
    options.sections.memoria = cached.memory
    options.sections.instrucoes_do_pi = readFileSync(INSTRUCTIONS, "utf8").trim()
  })

  pi.on("tool_result", (event, ctx) => {
    const blocks = pending.get(event.toolCallId) ?? []
    pending.delete(event.toolCallId)
    if (!event.isError && !off) {
      const names: string[] = []
      for (const rule of pathRules(ctx.cwd, home, event.toolName, event.input, trusted(ctx.cwd, home))) {
        if (given.has(rule.file)) continue
        given.add(rule.file)
        blocks.push(rule.text)
        names.push(shown(rule.file, ctx.cwd))
      }
      // Um aviso só: no pi, o seguinte toma o lugar do anterior na tela.
      if (names.length > 0 && ctx.hasUI) {
        ctx.ui.notify((names.length > 1 ? "Regras carregadas: " : "Regra carregada: ") + names.join(", "), "info")
      }
    }
    if (blocks.length === 0) return
    // Chamada de dentro de um script do `codemode`: o script recebe o valor da ferramenta, não o texto. A regra
    // vai no resultado da ferramenta de fora, que é o que o modelo lê.
    if (event.parentToolCallId) {
      pending.set(event.parentToolCallId, [...(pending.get(event.parentToolCallId) ?? []), ...blocks])
      return
    }
    return {
      content: [...event.content, { type: "text" as const, text: blocks.join("\n\n") }],
      structuredContent: event.structuredContent,
    }
  })
}
