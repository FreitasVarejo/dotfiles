// A confiança numa pasta, a pergunta que é nossa: o `project_trust` do pi só a faz para `.pi/` e `.agents/skills`.
// Sem ela, nada do `.claude/` do projeto que executa ou amplia o alcance entra. A resposta, sim ou não, vale
// para o repo inteiro (um worktree herda a do clone principal) ou, fora de git, para a pasta, e é guardada fora
// do repo, em `confianca-claude.json` na config do pi; apagar a linha da pasta faz o pi perguntar de novo.
// Não importa o pacote do pi, para o teste de `agents/tests/` carregar este arquivo no Node: escreva só sintaxe
// que o Node apaga (sem enum nem parameter property) e importe com `.ts`.
import { mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs"
import { dirname, join, resolve } from "node:path"
import { realOr } from "../comum/caminhos.ts"
import { findProject, readText } from "../comum/contexto.ts"

export function trustFile(home: string, agentDir: string | undefined = process.env.PI_CODING_AGENT_DIR): string {
  const dir = agentDir ? agentDir.replace(/^~(?=$|\/)/, home) : join(home, ".pi", "agent")
  return join(dir, "confianca-claude.json")
}

/**
 * A pasta a que a confiança se refere: o caminho real do repo principal. Um worktree só herda se o repo principal
 * o reconhece (`<gitdir>/gitdir` aponta de volta): um arquivo `.git` posto à mão não toma a confiança de outro.
 */
export function trustKey(cwd: string): string {
  const { root, canonical } = findProject(cwd)
  if (canonical === root) return realOr(root)
  const gitdir = readText(join(root, ".git"))?.match(/^gitdir:\s*(.+?)\s*$/m)?.[1]
  const back = gitdir ? readText(join(resolve(root, gitdir), "gitdir"))?.trim() : undefined
  const known = gitdir && back && realOr(resolve(root, gitdir, back)) === realOr(join(root, ".git"))
  return realOr(known ? canonical : root)
}

/** As respostas guardadas; `undefined` quando o arquivo existe e não se lê, e então ele não se sobrescreve. */
function stored(file: string): Record<string, unknown> | undefined {
  try {
    const data: unknown = JSON.parse(readFileSync(file, "utf8"))
    return typeof data === "object" && data !== null && !Array.isArray(data) ? (data as Record<string, unknown>) : undefined
  } catch (error) {
    return (error as NodeJS.ErrnoException).code === "ENOENT" ? {} : undefined
  }
}

/** `true` ou `false` é a resposta do dono; `undefined`, ainda sem resposta; `"torta"`, o arquivo não se lê. */
export function readTrust(cwd: string, home: string): boolean | "torta" | undefined {
  const data = stored(trustFile(home))
  if (!data) return "torta"
  const answer = data[trustKey(cwd)]
  return typeof answer === "boolean" ? answer : undefined
}

export function trusted(cwd: string, home: string): boolean {
  return readTrust(cwd, home) === true
}

export function saveTrust(cwd: string, home: string, answer: boolean): void {
  const file = trustFile(home)
  const data = stored(file)
  if (!data) throw new Error(file + " não se lê: conserte ou apague o arquivo")
  data[trustKey(cwd)] = answer
  mkdirSync(dirname(file), { recursive: true })
  const draft = file + "." + process.pid + ".tmp"
  writeFileSync(draft, JSON.stringify(data, null, 2) + "\n", { mode: 0o600 })
  renameSync(draft, file)
}
