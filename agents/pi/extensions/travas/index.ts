// Extensão `travas`: leva ao pi o que barra, o que pergunta e as travas de `agents/travas/` (ADR 0054). Só cola:
// as regras de permissão estão em `regras.ts`; a tradução do evento do pi para o JSON de hook do Claude Code, em
// `adaptador.py`, que `travas.ts` chama; o despacho pelo `travas.json`, no miolo comum, `agents/comum/travas.py`.
// Aqui ficam os ganchos e o que é estado de sessão.
//
// - `tool_call`: primeiro o que barra (`deny.json`), sem aprovação possível; depois a trava que recusa; por fim o
//   que pergunta (`permissions.ask` do pacote e trava com `ask`), num diálogo só. Sem tela, o que perguntaria é
//   recusado. Sem conseguir conferir o `deny.json`, a chamada é recusada; a trava que falha não barra.
// - `tool_result`: tira do `grep` as linhas de arquivo barrado, e roda os toques (`PostToolUse` e
//   `PostToolUseFailure`).
// - `input`: o `UserPromptSubmit`, a cada prompt do dono.
// - `agent_before_settle`: o Stop. Cobra uma vez por prompt (`stop_hook_active` na segunda passada).
//
// A API vem de docs/extensions.md do pi (`tool_call`, `tool_result`, `input`, `agent_before_settle`,
// `agent_settled`, `ctx.hasUI`, `ctx.ui.confirm`); uma versão nova se confere lá.
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent"
import { homedir } from "node:os"
import { askRules, denyRules, evaluate, filterGrep, onDisk } from "./regras.ts"
import type { Call, RuleSet, Verdict } from "./regras.ts"
import { ask, commands } from "./travas.ts"
import type { Request, Response } from "./travas.ts"

/** As ferramentas que as regras alcançam, além das de MCP (`mcp__...`). */
const GATED = new Set(["bash", "read", "grep", "find", "ls", "edit", "write"])

export default function (pi: ExtensionAPI) {
  const home = homedir()
  // O Stop já pediu mais um turno neste prompt.
  let stopActive = false

  const run = async (ctx: ExtensionContext, request: Omit<Request, "sessao" | "cwd">): Promise<Response> => {
    const answer = await ask(
      { ...request, sessao: ctx.sessionManager.getSessionId(), cwd: ctx.cwd },
      ctx.signal,
    )
    if (answer.aviso && ctx.hasUI) ctx.ui.notify(answer.aviso, "warning")
    return answer
  }

  /** As regras em vigor: relidas a cada chamada, e lançam quando o `deny.json` não se confere. */
  const rules = (tool: string): RuleSet[] => {
    const sets = [denyRules()]
    try {
      sets.push(askRules())
    } catch (error) {
      // Sem a lista do que pergunta, só o shell fica sem resposta: é nele que ela pergunta.
      if (tool === "bash") throw error
    }
    return sets
  }

  const permission = async (ctx: ExtensionContext, tool: string, input: Record<string, unknown>): Promise<Verdict> => {
    if (!GATED.has(tool) && !tool.startsWith("mcp__")) return { ask: [] }
    const sets = rules(tool)
    const call: Call = { tool, input, cwd: ctx.cwd }
    if (tool === "bash") call.commands = await commands(String(input.command ?? ""), ctx.cwd, ctx.signal)
    return evaluate(call, sets, home)
  }

  pi.on("tool_call", async (event, ctx) => {
    const input = event.input as Record<string, unknown>
    let verdict: Verdict
    try {
      verdict = await permission(ctx, event.toolName, input)
    } catch (error) {
      const why = error instanceof Error ? error.message : String(error)
      return { block: true, reason: "Não foi possível conferir o deny.json, então a chamada foi recusada: " + why }
    }
    if (verdict.deny) {
      return {
        block: true,
        reason: "Barrado pela regra " + verdict.deny + ". Não há aprovação para este uso, e não o faça por outro caminho.",
      }
    }
    const answer = await run(ctx, {
      evento: "antes",
      ferramenta: event.toolName,
      entrada: input,
      chamada: event.toolCallId,
    })
    if (answer.barra) return { block: true, reason: answer.barra }

    const reasons = [...verdict.ask.map((rule) => "Regra de pergunta: " + rule), ...(answer.pergunta ? [answer.pergunta] : [])]
    if (reasons.length === 0) return
    const why = reasons.join("\n\n")
    if (!ctx.hasUI) {
      return { block: true, reason: "Este uso pede a aprovação do dono e não há tela para perguntar: recusado.\n\n" + why }
    }
    const what = typeof input.command === "string" ? input.command : String(input.path ?? JSON.stringify(input))
    const approved = await ctx.ui.confirm("Aprovar " + event.toolName + "?", what + "\n\n" + why, { signal: ctx.signal })
    if (!approved) return { block: true, reason: "O dono não aprovou este uso.\n\n" + why }
  })

  /** O `grep` varre pastas: o que ele achou em arquivo barrado sai do resultado. */
  const cleanGrep = (ctx: ExtensionContext, input: Record<string, unknown>, text: string): string => {
    const sets = rules("grep")
    const denied = (path: string) => evaluate({ tool: "read", input: { path }, cwd: ctx.cwd }, sets, home).deny !== undefined
    const searched = onDisk(typeof input.path === "string" && input.path ? input.path : ".", ctx.cwd, home)
    return filterGrep(text, searched, denied)
  }

  pi.on("tool_result", async (event, ctx) => {
    await run(ctx, {
      evento: "depois",
      ferramenta: event.toolName,
      entrada: event.input,
      chamada: event.toolCallId,
      erro: event.isError,
    })
    if (event.toolName !== "grep" || event.isError) return
    try {
      let changed = false
      const content = event.content.map((part) => {
        if (part.type !== "text") return part
        const text = cleanGrep(ctx, event.input as Record<string, unknown>, part.text)
        changed ||= text !== part.text
        return { ...part, text }
      })
      if (changed) return { content }
    } catch {
      return {
        content: [{ type: "text" as const, text: "Resultado omitido: não foi possível conferir o deny.json." }],
        isError: true,
      }
    }
  })

  pi.on("input", async (event, ctx) => {
    // Mensagem que uma extensão injetou não é prompt do dono.
    if (event.source === "extension") return
    await run(ctx, { evento: "prompt", prompt: event.text })
  })

  pi.on("agent_before_settle", async (event, ctx) => {
    const answer = await run(ctx, { evento: "parar", parada_ativa: stopActive })
    if (!answer.bloqueia || stopActive) return
    stopActive = true
    return {
      entries: [
        ...event.entries,
        {
          type: "custom_message" as const,
          customType: "travas-stop",
          content: "Uma trava do workflow impediu o fim do turno:\n\n" + answer.bloqueia,
          display: true,
        },
      ],
      continue: true,
    }
  })

  pi.on("agent_settled", () => {
    stopActive = false
  })
}
