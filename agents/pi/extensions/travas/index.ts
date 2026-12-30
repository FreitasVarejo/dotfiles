// Extensão `travas`: leva ao pi o que barra, o que pergunta e as travas de `agents/travas/` (ADR 0054). Só cola:
// as regras de permissão estão em `regras.ts`; a tradução do evento do pi para o JSON de hook do Claude Code, em
// `adaptador.py`, que `travas.ts` chama; o despacho pelo `travas.json`, no miolo comum, `agents/comum/travas.py`.
// Aqui ficam os ganchos e o que é estado de sessão.
//
// - `tool_call`: primeiro o que barra (`deny.json`), sem aprovação possível; depois a trava que recusa; por fim o
//   que pergunta (`permissions.ask` do pacote, escrita no arquivo da confiança e trava com `ask`), num diálogo só.
//   Sem tela, o que perguntaria é recusado. Sem conseguir conferir o `deny.json`, a chamada é recusada (o comando
//   que não se lê, com o motivo); a trava que falha não barra.
// - `tool_result`: tira do `grep` as linhas de arquivo barrado, também da cópia que o `details.truncation` guarda
//   na sessão, e roda os toques (`PostToolUse` e `PostToolUseFailure`).
// - O `bash` em segundo plano (`extensions/segundo-plano/`) volta antes de o comando acabar, e o `PostToolUse` do
//   lançamento não assenta a foto que as travas tiraram antes dele. Ela vai com o processo do pi, para o Stop não a
//   apagar, e é assentada quando a extensão avisa o fim (`pedir.ts`).
// - `input`: o `UserPromptSubmit`, a cada prompt do dono; aceito o prompt, o `/nome` de uma skill vira o texto pronto
//   dela (`agents/pi/extensions/skill/pedir.ts`).
// - `pedir.ts`: o `bash` que outra extensão roda passa pelo mesmo que o `tool_call` e o `tool_result` de um do modelo,
//   o modo plano (`extensions/plano/`) incluído.
// - `agent_before_settle`: o Stop. Cobra uma vez por prompt (`stop_hook_active` na segunda passada).
//
// O `.claude/` do projeto (`projeto.ts`) só entra em pasta confiável (`agents/pi/confianca.ts`). A pergunta é
// feita uma vez, e só quando há o que confiar: na partida, com tela, e antes do primeiro prompt no modo RPC, onde
// o pi só lê a resposta depois de partir (perguntar na partida o travaria, e as skills entram na sessão seguinte).
// - `session_start` e `input`: a pergunta. `resources_discover`: as skills do projeto.
// - O `SessionStart` do projeto roda antes do primeiro `UserPromptSubmit` (e de novo depois de compactar), e o que
//   os dois dizem chega ao modelo pelo `before_agent_start`.
// - As regras do projeto se somam às do `deny.json`, e os hooks dele rodam depois das travas. Sem conseguir ler
//   um arquivo de settings de uma pasta confiável, o que as regras alcançam passa a perguntar.
//
// Num subagente (`agents/pi/subagente.ts`), as travas anotam com o id da sessão principal; o `UserPromptSubmit`, o
// `SessionStart`, o Stop e a pergunta da confiança ficam com ela.
//
// A API vem de docs/extensions.md do pi (`tool_call`, `tool_result`, `input`, `session_start`,
// `resources_discover`, `before_agent_start`, `agent_before_settle`, `agent_settled`, `ctx.hasUI`,
// `ctx.ui.confirm`, `ctx.ui.select`, `createBashToolDefinition`, `getActiveTools`); uma versão nova se confere lá.
import { createBashToolDefinition } from "@earendil-works/pi-coding-agent"
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent"
import { randomUUID } from "node:crypto"
import { homedir } from "node:os"
import { readTrust, saveTrust, trustFile, trustKey, trusted } from "../../confianca.ts"
import { subagente } from "../../subagente.ts"
import { recusaDoPlano } from "../plano/pedir.ts"
import { expandirSkill } from "../skill/pedir.ts"
import { EVENTO as RODAR, FIM, type Envelope, type Fim, type PedidoDeBash, type Saida } from "./pedir.ts"
import { loadProject, needsTrust, projectSkills } from "./projeto.ts"
import type { Project } from "./projeto.ts"
import { askRules, denyRules, evaluate, filterGrep, onDisk, trustRules } from "./regras.ts"
import type { Call, RuleSet, Verdict } from "./regras.ts"
import { adapter, ask, commands, hasHook, merge, TIMEOUT_MS, Unreadable } from "./travas.ts"
import type { Request, Response } from "./travas.ts"

/** As ferramentas que as regras alcançam, além das de MCP (`mcp__...`). */
const GATED = new Set(["bash", "read", "grep", "find", "ls", "edit", "write", "web_fetch", "skill"])
/** O teto de um comando que outra extensão roda, em segundos: o padrão do Bash do Claude Code. */
const PRAZO = 120

export default function (pi: ExtensionAPI) {
  const home = homedir()
  // Num subagente, o que ele toca conta para a sessão principal, e o que é do prompt do dono e do fim do turno dele
  // fica com ela.
  const filho = subagente()
  // O Stop já pediu mais um turno neste prompt.
  let stopActive = false
  // O `.claude/` do projeto confiado, lido uma vez por sessão: editá-lo no meio dela não muda o que vale.
  let snapshot: Project | undefined
  // Já perguntado, ou avisado, nesta sessão: quem fecha a pergunta sem responder só a ouve na próxima.
  const asked = new Set<string>()
  // O que os hooks do projeto têm a dizer ao modelo: na partida, no prompt e por chamada de ferramenta.
  let origin = "startup"
  let startContext: string | undefined
  let promptContext: string | undefined
  const pending = new Map<string, string[]>()
  // Num subagente, os `bash` que as travas fotografaram e que ainda não voltaram.
  const fotografados = new Map<string, Record<string, unknown>>()
  // Os `bash` em segundo plano que ainda não acabaram: o pedido que assenta a foto de cada um.
  const noFundo = new Map<string, Request>()

  const current = (cwd: string): Project | undefined => {
    if (snapshot) return snapshot
    return trusted(cwd, home) ? (snapshot = loadProject(cwd, home)) : undefined
  }

  const askTrust = async (ctx: ExtensionContext) => {
    if (!ctx.hasUI || filho) return
    const answer = readTrust(ctx.cwd, home)
    if (answer === "torta" && !asked.has(answer)) {
      asked.add(answer)
      ctx.ui.notify(
        trustFile(home) + " não se lê: nenhuma pasta vale como confiável até consertar ou apagar o arquivo.",
        "warning",
      )
    }
    if (answer !== undefined) return
    const folder = trustKey(ctx.cwd)
    if (asked.has(folder)) return
    const found = needsTrust(ctx.cwd, home)
    if (found.length === 0) return
    asked.add(folder)
    const title =
      "Confiar em " + folder + "?\nO projeto traz:\n- " + found.join("\n- ") + "\nSem confiança, nada disso entra."
    const choice = await ctx.ui.select(title, ["Sim", "Não"])
    if (choice === undefined) return
    try {
      saveTrust(ctx.cwd, home, choice === "Sim")
    } catch (error) {
      ctx.ui.notify("Resposta não guardada: " + (error as Error).message, "warning")
    }
  }

  const asRequest = (ctx: ExtensionContext, request: Omit<Request, "sessao" | "cwd">): Request => {
    const full: Request = { ...request, sessao: filho?.pai ?? ctx.sessionManager.getSessionId(), cwd: ctx.cwd }
    // Dois processos na mesma sessão podem repetir o id de uma chamada: o do subagente leva o nome dele.
    if (filho && full.chamada) full.chamada = filho.id + "-" + full.chamada
    // O Bash dele, ou o em segundo plano, pode seguir rodando quando o turno principal acaba, e a trava precisa
    // saber que vive.
    if (filho || (full.entrada as { run_in_background?: unknown } | undefined)?.run_in_background) {
      full.agente_pid = process.pid
    }
    return full
  }

  /** Os hooks do frontmatter do agente, num subagente. Um `PreToolUse` que não roda recusa: é ele que restringe. */
  const agentHooks = async (ctx: ExtensionContext, full: Request): Promise<Response> => {
    if (!filho?.hooks || !hasHook(filho.hooks.hooks, full)) return {}
    try {
      return (await adapter([], { ...full, projeto: filho.hooks }, TIMEOUT_MS, ctx.signal)) as Response
    } catch {
      return full.evento === "antes" ? { barra: "O hook do agente não rodou, e sem ele a chamada é recusada." } : {}
    }
  }

  const run = async (ctx: ExtensionContext, request: Omit<Request, "sessao" | "cwd">): Promise<Response> => {
    const full = asRequest(ctx, request)
    // `inicio` é só dos hooks do projeto. Eles rodam em outra chamada: um deles preso não leva as travas junto.
    let answer: Response = request.evento === "inicio" ? {} : await ask(full, ctx.signal)
    const project = current(ctx.cwd)
    if (!answer.barra && project?.hooks && hasHook(project.hooks, request)) {
      const own = await ask({ ...full, projeto: { raiz: project.root, hooks: project.hooks } }, ctx.signal)
      answer = merge(answer, own)
    }
    if (!answer.barra) answer = merge(answer, await agentHooks(ctx, full))
    if (answer.aviso && ctx.hasUI) ctx.ui.notify(answer.aviso, "warning")
    return answer
  }

  /** O `SessionStart` do projeto, uma vez por sessão e depois de cada compactação. */
  const start = async (ctx: ExtensionContext) => {
    // O `SessionStart` é da sessão principal, como no Claude Code.
    if (!filho && current(ctx.cwd) && startContext === undefined) {
      startContext = (await run(ctx, { evento: "inicio", origem: origin })).contexto ?? ""
    }
  }

  const keep = (call: string, text: string) => pending.set(call, [...(pending.get(call) ?? []), text])

  /** As regras em vigor: relidas a cada chamada, e lançam quando o `deny.json` não se confere. */
  const rules = (tool: string, cwd: string): RuleSet[] => {
    const sets = [denyRules(), trustRules(home)]
    try {
      sets.push(askRules())
    } catch (error) {
      // Sem a lista do que pergunta, só o shell fica sem resposta: é nele que ela pergunta.
      if (tool === "bash") throw error
    }
    sets.push(...(current(cwd)?.rules ?? []))
    return sets
  }

  const permission = async (ctx: ExtensionContext, tool: string, input: Record<string, unknown>): Promise<Verdict> => {
    if (!GATED.has(tool) && !tool.startsWith("mcp__")) return { ask: [] }
    const sets = rules(tool, ctx.cwd)
    const call: Call = { tool, input, cwd: ctx.cwd }
    if (tool === "bash") call.commands = await commands(String(input.command ?? ""), ctx.cwd, ctx.signal)
    const verdict = evaluate(call, sets, home)
    const broken = current(ctx.cwd)?.broken
    if (broken) verdict.ask.push(broken + ": as regras dele não se conferem")
    return verdict
  }

  /**
   * O que decide se uma chamada roda: o que barra, a trava e o que pergunta, nesta ordem. Devolve o motivo da recusa.
   * `quem` abre o texto do diálogo quando não é o modelo que pede.
   */
  const conferir = async (
    ctx: ExtensionContext,
    tool: string,
    input: Record<string, unknown>,
    call: string,
    quem?: string,
  ): Promise<string | undefined> => {
    let verdict: Verdict
    try {
      verdict = await permission(ctx, tool, input)
    } catch (error) {
      if (error instanceof Unreadable) return error.message
      const why = error instanceof Error ? error.message : String(error)
      return "Não foi possível conferir o deny.json, então a chamada foi recusada: " + why
    }
    if (verdict.deny) {
      return "Barrado pela regra " + verdict.deny + ". Não há aprovação para este uso, e não o faça por outro caminho."
    }
    const answer = await run(ctx, { evento: "antes", ferramenta: tool, entrada: input, chamada: call })
    if (tool === "bash" && input.run_in_background) {
      const end = { evento: "depois" as const, ferramenta: "bash", entrada: { command: input.command }, chamada: call }
      noFundo.set(call, asRequest(ctx, end))
    } else if (filho && tool === "bash") fotografados.set(call, input)
    if (answer.barra) return answer.barra
    if (answer.contexto) keep(call, answer.contexto)

    const reasons = [...verdict.ask.map((rule) => "Regra de pergunta: " + rule), ...(answer.pergunta ? [answer.pergunta] : [])]
    if (reasons.length === 0) return
    const why = reasons.join("\n\n")
    if (!ctx.hasUI || filho?.semTela) {
      return "Este uso pede a aprovação do dono e não há tela para perguntar: recusado.\n\n" + why
    }
    const what = typeof input.command === "string" ? input.command : String(input.path ?? JSON.stringify(input))
    const asked = (quem ? quem + ":\n" : "") + what
    const approved = await ctx.ui.confirm("Aprovar " + tool + "?", asked + "\n\n" + why, { signal: ctx.signal })
    if (!approved) return "O dono não aprovou este uso.\n\n" + why
  }

  pi.on("tool_call", async (event, ctx) => {
    const reason = await conferir(ctx, event.toolName, event.input as Record<string, unknown>, event.toolCallId)
    if (reason) {
      await assentar(event.toolCallId)
      return { block: true, reason }
    }
  })

  /** O `grep` varre pastas: o que ele achou em arquivo barrado sai do resultado. */
  const cleanGrep = (ctx: ExtensionContext, input: Record<string, unknown>, text: string): string => {
    const sets = rules("grep", ctx.cwd)
    const denied = (path: string) => evaluate({ tool: "read", input: { path }, cwd: ctx.cwd }, sets, home).deny !== undefined
    const searched = onDisk(typeof input.path === "string" && input.path ? input.path : ".", ctx.cwd, home)
    return filterGrep(text, searched, denied)
  }

  // A chamada recusada não tem `tool_result`, e a foto que o `bash` dela deixou ficaria enquanto o subagente vive:
  // o que outro sujasse depois cairia na conta desta sessão.
  const soltar = async (ctx: ExtensionContext, call: string) => {
    const input = fotografados.get(call)
    if (!input) return
    fotografados.delete(call)
    const end = { evento: "depois" as const, ferramenta: "bash", entrada: input, chamada: call, erro: true }
    await ask(asRequest(ctx, end), ctx.signal)
  }
  /** Assenta a foto de um `bash` em segundo plano: ele acabou, ou nem chegou a ser lançado. Só as travas. */
  const assentar = async (call: string) => {
    const end = noFundo.get(call)
    if (!end) return
    noFundo.delete(call)
    await ask(end)
  }
  pi.on("tool_execution_end", async (event, ctx) => {
    await soltar(ctx, event.toolCallId)
    // Abortado antes de rodar, ele não tem `tool_result`. O lançado volta sem erro, e a foto dele espera o fim.
    if (event.isError) await assentar(event.toolCallId)
  })
  pi.events.on(FIM, (dados) => {
    const { chamada, responde } = dados as Fim
    responde(assentar(chamada))
  })

  /** Um `bash` que outra extensão pede (`pedir.ts`), do `tool_call` ao `tool_result`, como um do modelo. */
  const rodar = async ({ ctx, comando, quem, env, sinal }: PedidoDeBash<ExtensionContext>): Promise<Saida> => {
    // Quem não pode rodar shell (um subagente sem `bash`) também não roda por aqui.
    if (!pi.getActiveTools().includes("bash")) return { texto: "Esta sessão não tem a ferramenta bash.", erro: true }
    const call = "skill_" + randomUUID()
    const input = { command: comando, timeout: PRAZO }
    // O `tool_call` do modo plano não vê este comando.
    const plano = await recusaDoPlano("bash", input, ctx.cwd, sinal)
    if (plano) return { texto: plano, erro: true }
    const reason = await conferir(ctx, "bash", input, call, quem)
    if (reason) {
      pending.delete(call)
      await soltar(ctx, call)
      return { texto: reason, erro: true }
    }
    let texto: string
    let erro = false
    try {
      const bash = createBashToolDefinition(ctx.cwd, {
        spawnHook: (spawn) => ({ ...spawn, env: { ...spawn.env, ...env } }),
      })
      const result = await bash.execute(call, input, sinal, undefined, ctx as Parameters<typeof bash.execute>[4])
      texto = result.content.map((part) => (part.type === "text" ? part.text : "")).join("")
      erro = Boolean((result as { isError?: boolean }).isError)
    } catch (error) {
      texto = error instanceof Error ? error.message : String(error)
      erro = true
    }
    fotografados.delete(call)
    const answer = await run(ctx, { evento: "depois", ferramenta: "bash", entrada: input, chamada: call, erro })
    if (answer.contexto) keep(call, answer.contexto)
    const notes = pending.get(call) ?? []
    pending.delete(call)
    if (notes.length > 0) texto += "\n\nHook do projeto:\n" + notes.join("\n\n")
    return { texto: texto.trimEnd(), erro }
  }

  pi.events.on(RODAR, (dados) => {
    const { pedido, responde } = dados as Envelope<ExtensionContext>
    responde(rodar(pedido))
  })

  pi.on("tool_result", async (event, ctx) => {
    fotografados.delete(event.toolCallId)
    if (event.isError) await assentar(event.toolCallId)
    // O Stop da sessão principal tira da lista o arquivo anotado e ainda limpo, e a escrita de um subagente pode vir
    // depois dele (esperando a aprovação): anota de novo, já com o arquivo sujo. Só as travas, sem os hooks do projeto.
    if (filho && !event.isError && (event.toolName === "write" || event.toolName === "edit")) {
      const again = { evento: "antes" as const, ferramenta: event.toolName, entrada: event.input }
      await ask(asRequest(ctx, { ...again, chamada: event.toolCallId }), ctx.signal)
    }
    const answer = await run(ctx, {
      evento: "depois",
      ferramenta: event.toolName,
      entrada: event.input,
      chamada: event.toolCallId,
      erro: event.isError,
    })
    if (answer.contexto) keep(event.toolCallId, answer.contexto)
    const notes = pending.get(event.toolCallId) ?? []
    pending.delete(event.toolCallId)
    // Chamada de dentro de um script do `codemode`: o texto do hook vai no resultado da ferramenta de fora.
    if (event.parentToolCallId) for (const note of notes.splice(0)) keep(event.parentToolCallId, note)

    let content = event.content
    let details = event.details
    let changed = false
    if (event.toolName === "grep" && !event.isError) {
      const clean = (text: string) => {
        const cleaned = cleanGrep(ctx, event.input as Record<string, unknown>, text)
        changed ||= cleaned !== text
        return cleaned
      }
      try {
        content = content.map((part) => (part.type === "text" ? { ...part, text: clean(part.text) } : part))
        // Com a saída truncada, o `grep` do pi guarda nos `details` o texto cru, que vai para o arquivo da sessão.
        const cut = (details as { truncation?: { content?: unknown } } | undefined)?.truncation
        if (typeof cut?.content === "string") {
          details = { ...(details as object), truncation: { ...cut, content: clean(cut.content) } }
        }
      } catch {
        return {
          content: [{ type: "text" as const, text: "Resultado omitido: não foi possível conferir o deny.json." }],
          details: {},
          isError: true,
        }
      }
    }
    if (notes.length > 0) {
      const text = "Hook do projeto:\n" + notes.join("\n\n")
      return {
        content: [...content, { type: "text" as const, text }],
        details,
        structuredContent: changed ? undefined : event.structuredContent,
      }
    }
    if (changed) return { content, details }
  })

  pi.on("session_start", async (event, ctx) => {
    snapshot = undefined
    startContext = undefined
    promptContext = undefined
    pending.clear()
    origin = event.reason === "new" ? "clear" : event.reason === "resume" || event.reason === "fork" ? "resume" : "startup"
    // No RPC o pi ainda não lê o stdin: a pergunta espera o primeiro prompt.
    if (ctx.mode !== "rpc") await askTrust(ctx)
  })

  pi.on("session_compact", () => {
    startContext = undefined
    origin = "compact"
  })

  pi.on("resources_discover", (_event, ctx) => {
    if (trusted(ctx.cwd, home)) return { skillPaths: projectSkills(ctx.cwd, home) }
  })

  pi.on("input", async (event, ctx) => {
    // Mensagem que uma extensão injetou não é prompt do dono.
    // O pedido de um subagente vem da sessão principal, não do dono: o `UserPromptSubmit` não é dele.
    if (event.source === "extension" || filho) return
    await askTrust(ctx)
    await start(ctx)
    const answer = await run(ctx, { evento: "prompt", prompt: event.text })
    if (answer.barra) {
      if (ctx.hasUI) ctx.ui.notify("Prompt recusado por um hook do projeto: " + answer.barra, "warning")
      return { action: "handled" as const }
    }
    // No meio de um turno não há `before_agent_start`: o texto entra junto da mensagem na fila.
    if (answer.contexto && event.streamingBehavior) {
      pi.sendMessage(
        { customType: "travas-hooks", content: answer.contexto, display: false },
        { deliverAs: event.streamingBehavior },
      )
    }
    const skill = await expandirSkill(pi, { ctx, digitado: event.text, emTurno: Boolean(event.streamingBehavior) })
    // Sem texto, o prompt não abre turno: o contexto do hook não sobra para o próximo.
    if (skill && skill.texto === undefined) return { action: "handled" as const }
    if (answer.contexto && !event.streamingBehavior) promptContext = answer.contexto
    if (!skill) return
    return { action: "transform" as const, text: skill.texto, images: event.images }
  })

  pi.on("before_agent_start", async (event, ctx) => {
    await start(ctx)
    if (startContext) event.systemPromptOptions.sections.hooks_do_projeto = startContext
    if (!promptContext) return
    const content = promptContext
    promptContext = undefined
    return { message: { customType: "travas-hooks", content, display: false } }
  })

  pi.on("agent_before_settle", async (event, ctx) => {
    // O Stop cobra a sessão principal, no fim do turno dela; no subagente só roda o do frontmatter dele.
    const stop = { evento: "parar" as const, parada_ativa: stopActive }
    const answer = filho ? await agentHooks(ctx, asRequest(ctx, stop)) : await run(ctx, stop)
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
