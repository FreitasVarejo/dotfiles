// O que o projeto traz e só entra em pasta confiável (`agents/pi/confianca.ts`): do `.claude/`, as skills, o
// `permissions.deny` e o `permissions.ask` e os hooks do `.claude/settings.json`, lidos aqui da cópia de
// trabalho (o `settings.local.json` não se lê); e os `@imports` de fora do repo, que a extensão `contexto`
// leva. Não importa o pacote do pi, para o teste de `agents/tests/` carregar este
// arquivo no Node: escreva só sintaxe que o Node apaga (sem enum nem parameter property) e importe com `.ts`.
import { existsSync, readdirSync, readFileSync } from "node:fs"
import { join } from "node:path"
import { realOr } from "../../../comum/caminhos.ts"
import { findProject } from "../../../comum/contexto.ts"
import { outsideImports } from "../contexto/contexto.ts"
import { denyRules, evaluate, settingsRules } from "./regras.ts"
import type { RuleSet } from "./regras.ts"

export type Project = {
  root: string
  rules?: RuleSet
  /** O campo `hooks` do `settings.json`, como está lá. */
  hooks?: Record<string, unknown>
  /** Por que o `settings.json` que existe não se confere. */
  broken?: string
}

const SETTINGS = ".claude/settings.json do projeto"

/** A raiz da cópia de trabalho, ou `undefined` quando o `.claude/` dela é o do próprio usuário. */
function projectRoot(cwd: string, home: string): string | undefined {
  const { root } = findProject(cwd)
  return realOr(join(root, ".claude")) === realOr(join(home, ".claude")) ? undefined : root
}

/** O `deny.json` nega a leitura de `path`, ou não deu para conferir. */
function barred(path: string, cwd: string, home: string): boolean {
  try {
    return evaluate({ tool: "read", input: { path }, cwd }, [denyRules()], home).deny !== undefined
  } catch {
    return true
  }
}

export function loadProject(cwd: string, home: string): Project | undefined {
  const root = projectRoot(cwd, home)
  if (!root) return undefined
  const file = join(root, ".claude", "settings.json")
  if (!existsSync(file)) return { root }
  if (barred(file, cwd, home)) return { root, broken: SETTINGS + " leva a um arquivo que o deny.json barra" }
  try {
    const data = JSON.parse(readFileSync(file, "utf8")) as Record<string, unknown>
    const rules = settingsRules(data, SETTINGS, root)
    const hooks = data.hooks
    const object = typeof hooks === "object" && hooks !== null && !Array.isArray(hooks)
    return { root, rules, hooks: object ? (hooks as Record<string, unknown>) : undefined }
  } catch {
    // O erro do `JSON.parse` cita o conteúdo do arquivo: não se repassa.
    return { root, broken: SETTINGS + " não se lê como settings do Claude Code" }
  }
}

/** As pastas de `.claude/skills/` com `SKILL.md`, sem as que levam a arquivo barrado. */
export function projectSkills(cwd: string, home: string): string[] {
  const root = projectRoot(cwd, home)
  if (!root) return []
  const base = join(root, ".claude", "skills")
  let names: string[]
  try {
    names = readdirSync(base).sort()
  } catch {
    return []
  }
  return names
    .map((name) => join(base, name))
    .filter((dir) => existsSync(join(dir, "SKILL.md")) && !barred(join(dir, "SKILL.md"), cwd, home))
}

/** O que neste projeto depende da confiança, em palavras para a pergunta; vazio, não há o que perguntar. */
export function needsTrust(cwd: string, home: string): string[] {
  const found: string[] = []
  const project = loadProject(cwd, home)
  if (project?.broken) found.push(project.broken)
  const events = Object.entries(project?.hooks ?? {})
    .filter(([, groups]) => Array.isArray(groups) && groups.length > 0)
    .map(([event]) => event)
  if (events.length > 0) found.push("hooks, que rodam comandos (" + events.join(", ") + ")")
  if (project?.rules && project.rules.deny.length + project.rules.ask.length > 0) {
    found.push("regras de permissão (deny e ask)")
  }
  const skills = projectSkills(cwd, home).map((dir) => dir.slice(dir.lastIndexOf("/") + 1))
  if (skills.length > 0) found.push("skills (" + skills.join(", ") + ")")
  const imports = outsideImports(cwd, home)
  if (imports.length > 0) found.push("@import de arquivo de fora do repo (" + imports.join(", ") + ")")
  return found
}
