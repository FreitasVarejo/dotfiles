// A conversa com o `adaptador.py` ao lado, sem importar o pacote do pi, para o teste de `agents/tests/` carregar
// este arquivo no Node: escreva só sintaxe que o Node apaga (sem enum nem parameter property) e importe com `.ts`.
import { spawn } from "node:child_process"
import { realpathSync } from "node:fs"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"
import type { Command } from "./regras.ts"

/** O pedido ao `adaptador.py`; o que cada campo quer dizer está no docstring dele. */
export type Request = {
  evento: "antes" | "depois" | "prompt" | "parar" | "inicio"
  sessao: string
  cwd: string
  ferramenta?: string
  entrada?: unknown
  chamada?: string
  /** O processo do pi que roda um `bash` que pode passar do turno: o de um subagente, ou um em segundo plano. */
  agente_pid?: number
  erro?: boolean
  prompt?: string
  parada_ativa?: boolean
  origem?: string
  projeto?: { raiz: string; hooks: Record<string, unknown> }
}

/** As formas da resposta do miolo (`agents/comum/travas.py`) e dos hooks do projeto; vazio é "nada a dizer". */
export type Response = { barra?: string; pergunta?: string; bloqueia?: string; aviso?: string; contexto?: string }

const EVENTS = { antes: "PreToolUse", depois: "PostToolUse", prompt: "UserPromptSubmit", parar: "Stop", inicio: "SessionStart" }

/** O projeto tem hook para este pedido: sem isto, não há por que chamar o adaptador. */
export function hasHook(hooks: Record<string, unknown>, request: Pick<Request, "evento" | "erro">): boolean {
  return (request.erro ? "PostToolUseFailure" : EVENTS[request.evento]) in hooks
}

/** A resposta das travas com a dos hooks do projeto: quem recusa vale, e o resto se junta. */
export function merge(first: Response, second: Response): Response {
  const both = (key: keyof Response) => [first[key], second[key]].filter(Boolean).join("\n\n") || undefined
  return {
    barra: first.barra ?? second.barra,
    pergunta: both("pergunta"),
    bloqueia: both("bloqueia"),
    aviso: both("aviso"),
    contexto: both("contexto"),
  }
}

// Do caminho real deste arquivo: a extensão entra na config do pi por symlink.
const ADAPTER = join(dirname(realpathSync(fileURLToPath(import.meta.url))), "adaptador.py")
/** Teto da chamada inteira; cada hook tem o seu no `travas.json`. */
export const TIMEOUT_MS = 20 * 60_000

/**
 * Roda o adaptador e devolve o JSON que ele disser; rejeita se ele não rodar ou não responder um objeto, com a
 * última linha do que ele escreveu no stderr.
 */
export function adapter(args: string[], request: unknown, timeout: number, signal?: AbortSignal): Promise<unknown> {
  return new Promise((resolve, reject) => {
    const child = spawn("python3", ["-I", ADAPTER, ...args], { stdio: ["pipe", "pipe", "pipe"], signal })
    const timer = setTimeout(() => {
      child.kill("SIGKILL")
      reject(new Error("o adaptador das travas não respondeu a tempo"))
    }, timeout)
    let out = ""
    // Só o fim: é onde o Python diz o erro.
    let errors = ""
    child.on("error", (error) => {
      clearTimeout(timer)
      reject(error)
    })
    child.stdin?.on("error", () => {})
    child.stdout?.setEncoding("utf8")
    child.stdout?.on("data", (chunk: string) => (out += chunk))
    child.stderr?.setEncoding("utf8")
    child.stderr?.on("data", (chunk: string) => (errors = (errors + chunk).slice(-4000)))
    child.on("close", () => {
      clearTimeout(timer)
      try {
        const parsed: unknown = JSON.parse(out)
        if (typeof parsed !== "object" || parsed === null) throw new Error("não é um objeto")
        resolve(parsed)
      } catch {
        const last = errors.trimEnd().split("\n").pop()
        const why = last ? "o adaptador das travas falhou: " + last : "o adaptador das travas respondeu o que não é JSON"
        reject(new Error(why))
      }
    })
    child.stdin?.end(JSON.stringify(request))
  })
}

/** O comando que não se lê: a mensagem é a recusa inteira, para o dono e para o modelo. */
export class Unreadable extends Error {}

type CommandsAnswer = { comandos?: unknown; ilegivel?: { motivo: string; aninhado: boolean } }

/** Os comandos simples de um Bash, para as regras de permissão; rejeita quando não dá para ler. */
export async function commands(command: string, cwd: string, signal?: AbortSignal): Promise<Command[]> {
  const answer = (await adapter(["comandos"], { command, cwd }, 30_000, signal)) as CommandsAnswer
  if (answer.ilegivel) {
    const { motivo, aninhado } = answer.ilegivel
    throw new Unreadable(
      "O comando não pôde ser lido: " + motivo + ". A chamada foi recusada porque, sem ler, não dá para conferir " +
        "as regras. " + (aninhado ? "Parta em comandos menores." : "Corrija e mande de novo."),
    )
  }
  if (!Array.isArray(answer.comandos)) throw new Error("o adaptador das travas não leu o comando")
  return answer.comandos as Command[]
}

/** Pergunta às travas. Falha do adaptador vira resposta vazia: a trava que falha não barra (ADR 0027). */
export async function ask(request: Request, signal?: AbortSignal): Promise<Response> {
  try {
    return (await adapter([], request, TIMEOUT_MS, signal)) as Response
  } catch {
    return {}
  }
}
