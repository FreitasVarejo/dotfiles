// A conversa com o `adaptador.py` ao lado, sem importar o pacote do pi, para o teste de `agents/tests/` carregar
// este arquivo no Node: escreva só sintaxe que o Node apaga (sem enum nem parameter property) e importe com `.ts`.
import { spawn } from "node:child_process"
import { realpathSync } from "node:fs"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"
import type { Command } from "./regras.ts"

/** O pedido ao `adaptador.py`; o que cada campo quer dizer está no docstring dele. */
export type Request = {
  evento: "antes" | "depois" | "prompt" | "parar"
  sessao: string
  cwd: string
  ferramenta?: string
  entrada?: unknown
  chamada?: string
  erro?: boolean
  prompt?: string
  parada_ativa?: boolean
}

/** As formas da resposta do miolo (`agents/comum/travas.py`); vazio é "nada a dizer". */
export type Response = { barra?: string; pergunta?: string; bloqueia?: string; aviso?: string }

// Do caminho real deste arquivo: a extensão entra na config do pi por symlink.
const ADAPTER = join(dirname(realpathSync(fileURLToPath(import.meta.url))), "adaptador.py")
/** Teto da chamada inteira; cada hook tem o seu no `travas.json`. */
const TIMEOUT_MS = 20 * 60_000

/** Roda o adaptador e devolve o JSON que ele disser; rejeita se ele não rodar ou não responder um objeto. */
export function adapter(args: string[], request: unknown, timeout: number, signal?: AbortSignal): Promise<unknown> {
  return new Promise((resolve, reject) => {
    const child = spawn("python3", ["-I", ADAPTER, ...args], { stdio: ["pipe", "pipe", "ignore"], signal })
    const timer = setTimeout(() => {
      child.kill("SIGKILL")
      reject(new Error("o adaptador das travas não respondeu a tempo"))
    }, timeout)
    let out = ""
    child.on("error", (error) => {
      clearTimeout(timer)
      reject(error)
    })
    child.stdin?.on("error", () => {})
    child.stdout?.setEncoding("utf8")
    child.stdout?.on("data", (chunk: string) => (out += chunk))
    child.on("close", () => {
      clearTimeout(timer)
      try {
        const parsed: unknown = JSON.parse(out)
        if (typeof parsed !== "object" || parsed === null) throw new Error("não é um objeto")
        resolve(parsed)
      } catch {
        reject(new Error("o adaptador das travas respondeu o que não é JSON"))
      }
    })
    child.stdin?.end(JSON.stringify(request))
  })
}

/** Os comandos simples de um Bash, para as regras de permissão; rejeita quando não dá para ler. */
export async function commands(command: string, cwd: string, signal?: AbortSignal): Promise<Command[]> {
  const answer = (await adapter(["comandos"], { command, cwd }, 30_000, signal)) as { comandos?: unknown }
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
