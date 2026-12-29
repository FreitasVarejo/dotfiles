// Extensão `contexto`: leva ao pi o contexto que o Claude Code carrega sozinho. A lógica está em
// `agents/comum/contexto.ts`, e o que é só do pi em `contexto.ts`; aqui só os ganchos.
//
// Antes de cada turno, os arquivos de contexto do prompt de sistema são trocados pela lista completa, e a
// memória e as instruções do pi (`agents/pi/instructions.md`) entram como seções. O pi só reenvia o que mudou.
// Depois de `read`, `edit` ou `write`, o `CLAUDE.md` e o `CLAUDE.local.md` das pastas entre a da sessão e a do
// arquivo, e a regra com `paths:` que casa, vão no fim do resultado da ferramenta, uma vez por sessão e de novo
// depois de compactar. Comando do shell não os traz.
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
import { includedFiles, realOr } from "../../../comum/contexto.ts"
import { contextFiles, folderDocs, memory, pathRules, shown } from "./contexto.ts"
import type { ContextFile } from "./contexto.ts"

// Do caminho real deste arquivo: a extensão entra na config do pi por symlink.
const INSTRUCTIONS = join(dirname(realpathSync(fileURLToPath(import.meta.url))), "..", "..", "instructions.md")

export default function (pi: ExtensionAPI) {
  const home = homedir()
  // O pi não diz às extensões que o dono desligou o contexto; a linha de comando diz.
  const off = process.argv.some((arg) => arg === "-nc" || arg === "--no-context-files")
  // Montado no primeiro turno e refeito depois de compactar, como o Claude Code.
  let cached: { trusted: boolean; files: ContextFile[]; memory: string } | undefined
  // As regras e os `CLAUDE.md` de subpasta já entregues nesta sessão, e os de chamadas aninhadas à espera da
  // ferramenta de fora.
  const given = new Set<string>()
  // O que já está no contexto, pelo caminho real, para um `@import` não o repetir: o do prompt de sistema e o que
  // as subpastas trouxeram.
  let startup = new Set<string>()
  const loaded = new Set<string>()
  const pending = new Map<string, string[]>()

  const forget = () => {
    cached = undefined
    given.clear()
    loaded.clear()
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
      // O aviso de um arquivo que ficou de fora não conta como o destino dele.
      const entered = files.filter((file) => !file.content.startsWith("[arquivo "))
      startup = new Set(entered.flatMap((file) => [realOr(file.path), ...includedFiles(file.content)]))
    }
    options.contextFiles = cached.files.map((file) => ({ ...file }))
    options.sections.memoria = cached.memory
    options.sections.instrucoes_do_pi = readFileSync(INSTRUCTIONS, "utf8").trim()
  })

  pi.on("tool_result", (event, ctx) => {
    const blocks = pending.get(event.toolCallId) ?? []
    pending.delete(event.toolCallId)
    if (!event.isError && !off) {
      const docs: string[] = []
      let outra = false
      const inContext = new Set([...startup, ...loaded])
      const sure = (dir: string) => trusted(dir, home)
      for (const doc of folderDocs(ctx.cwd, home, event.toolName, event.input, inContext, sure)) {
        if (given.has(doc.file)) continue
        given.add(doc.file)
        for (const path of includedFiles(doc.text)) loaded.add(path)
        blocks.push(doc.text)
        outra ||= doc.outra
        docs.push(shown(doc.file, ctx.cwd) + (doc.outra ? " (de outro repo)" : ""))
      }
      const names: string[] = []
      for (const rule of pathRules(ctx.cwd, home, event.toolName, event.input, trusted(ctx.cwd, home))) {
        if (given.has(rule.file)) continue
        given.add(rule.file)
        blocks.push(rule.text)
        names.push(shown(rule.file, ctx.cwd))
      }
      // Um aviso só: no pi, o seguinte toma o lugar do anterior na tela.
      const avisos = [
        docs.length > 0 ? (docs.length > 1 ? "CLAUDE.md carregados: " : "CLAUDE.md carregado: ") + docs.join(", ") : "",
        names.length > 0 ? (names.length > 1 ? "Regras carregadas: " : "Regra carregada: ") + names.join(", ") : "",
      ].filter(Boolean)
      if (avisos.length > 0 && ctx.hasUI) ctx.ui.notify(avisos.join(". "), outra ? "warning" : "info")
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
