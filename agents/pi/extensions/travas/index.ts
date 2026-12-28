// Extensão `travas`: leva ao pi as travas de `agents/travas/` (ADR 0054). Só cola: a tradução do evento do pi
// para o JSON de hook do Claude Code está em `adaptador.py`, que `travas.ts` chama, e o despacho pelo
// `travas.json` no miolo comum, `agents/comum/travas.py`. Aqui ficam os ganchos e o que é estado de sessão.
//
// - `tool_call`: a trava que recusa faz a chamada falhar com o motivo dela, que é o texto que o modelo lê. A que
//   pede aprovação (`permissionDecision: "ask"`) também recusa.
// - `tool_result`: os toques (`PostToolUse` e `PostToolUseFailure`).
// - `input`: o `UserPromptSubmit`, a cada prompt do dono.
// - `agent_before_settle`: o Stop. Cobra uma vez por prompt (`stop_hook_active` na segunda passada).
//
// A API vem de docs/extensions.md do pi (`tool_call`, `tool_result`, `input`, `agent_before_settle`,
// `agent_settled`); uma versão nova se confere lá.
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent"
import { ask } from "./travas.ts"
import type { Request, Response } from "./travas.ts"

export default function (pi: ExtensionAPI) {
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

  pi.on("tool_call", async (event, ctx) => {
    const answer = await run(ctx, {
      evento: "antes",
      ferramenta: event.toolName,
      entrada: event.input,
      chamada: event.toolCallId,
    })
    const reason = answer.barra ?? answer.pergunta
    if (reason) return { block: true, reason }
  })

  pi.on("tool_result", async (event, ctx) => {
    await run(ctx, {
      evento: "depois",
      ferramenta: event.toolName,
      entrada: event.input,
      chamada: event.toolCallId,
      erro: event.isError,
    })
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
