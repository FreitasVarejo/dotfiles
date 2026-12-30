// O que o modo plano deixa passar. O shell é julgado pelo `leitura.py` ao lado; as outras ferramentas, por aqui: só
// passa a que está na lista, ou a que se declara de leitura (as de MCP trazem isso do servidor).
// Não importa o pacote do pi, para o teste de `agents/tests/` carregar este arquivo no Node: escreva só sintaxe que o
// Node apaga (sem enum nem parameter property) e importe com `.ts`.
import { spawn } from "node:child_process"
import { existsSync, realpathSync } from "node:fs"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"
import { ENV_PLANO, ENV_SINAL_DO_PLANO } from "../../subagente.ts"

// Do caminho real deste arquivo: a extensão entra na config do pi por symlink.
const LEITURA = join(dirname(realpathSync(fileURLToPath(import.meta.url))), "leitura.py")
const TEMPO_MS = 30_000

/**
 * Não escrevem por si. `agent` e `send_message`: o subagente entra no modo plano junto. `codemode`: o script dele só
 * alcança o mundo pelas outras ferramentas, e cada chamada de dentro passa por aqui. `skill`: o script de uma skill
 * passa pelo `bash` das travas, que pergunta a este modo. `kill_shell`: só para o que a própria sessão deixou
 * rodando.
 */
const LIVRES = new Set(
  "read grep find ls web_fetch skill agent send_message codemode tool_search exit_plan_mode kill_shell".split(" "),
)

export type Anotacoes = { readOnlyHint?: boolean; destructiveHint?: boolean }

/** Para o que não é `bash`. */
export function recusaDaFerramenta(ferramenta: string, anotacoes?: Anotacoes): string | undefined {
  if (ferramenta === "edit" || ferramenta === "write") return "`" + ferramenta + "` fica recusado"
  if (LIVRES.has(ferramenta)) return undefined
  if (anotacoes?.readOnlyHint === true && anotacoes.destructiveHint !== true) return undefined
  return "a ferramenta `" + ferramenta + "` não se declara de leitura"
}

/** O `leitura.py` sobre um comando; o que não se consegue conferir é recusado. */
export function recusaDoComando(comando: string, cwd: string, sinal?: AbortSignal): Promise<string | undefined> {
  return new Promise((resolve) => {
    const naoDeu = "não deu para conferir se o comando só lê"
    const filho = spawn("python3", ["-I", LEITURA], { stdio: ["pipe", "pipe", "ignore"], signal: sinal })
    const prazo = setTimeout(() => filho.kill("SIGKILL"), TEMPO_MS)
    let saida = ""
    filho.stdout.setEncoding("utf8")
    filho.stdout.on("data", (pedaco: string) => (saida += pedaco))
    filho.stdin.on("error", () => {})
    filho.on("error", () => {
      clearTimeout(prazo)
      resolve(naoDeu)
    })
    filho.on("close", (codigo) => {
      clearTimeout(prazo)
      try {
        const resposta = JSON.parse(saida) as { recusa?: string }
        resolve(codigo === 0 ? resposta.recusa : naoDeu)
      } catch {
        resolve(naoDeu)
      }
    })
    filho.stdin.end(JSON.stringify({ command: comando, cwd }))
  })
}

export const motivo = (porque: string, filho: boolean): string =>
  "Modo plano ligado (só leitura): " + porque + ". Não faça isso por outro caminho. " +
  (filho
    ? "Relate o que faria e encerre."
    : "Termine o plano e chame `exit_plan_mode`; quem sai do modo antes disso é o dono (shift+tab ou /plan).")

/** Num subagente: lançado no plano, ou com a sessão principal nele agora. */
export function herdado(env: Record<string, string | undefined> = process.env): boolean {
  const sinal = env[ENV_SINAL_DO_PLANO]
  return env[ENV_PLANO] === "1" || (Boolean(sinal) && existsSync(sinal!))
}

export const SECAO =
  "O modo plano está ligado, e a sessão só lê. `edit`, `write` e o que escreve são recusados; no `bash`, passa só " +
  "comando de leitura; os subagentes que você lançar também não escrevem. Explore o que for preciso, monte o plano " +
  "e, quando ele estiver pronto, chame `exit_plan_mode` com o plano inteiro: o dono decide se executa. Pergunta de " +
  "esclarecimento ou resposta que não é um plano vai como texto, sem a ferramenta."

export const SECAO_DO_FILHO =
  "A sessão que lançou você está no modo plano: só leia. `edit`, `write` e o que escreve são recusados, e no `bash` " +
  "passa só comando de leitura. Devolva no relatório o que faria."
