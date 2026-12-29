// O que o projeto traz e só entra em pasta confiável (`agents/pi/confianca.ts`): do `.claude/`, as skills, os
// agentes, o `permissions.deny` e o `permissions.ask` e os hooks do `settings.json` e do `settings.local.json`, lidos aqui da
// cópia de trabalho e, num worktree, também o local da raiz do clone principal, que é onde o Claude Code o lê; e os
// `@imports` de fora do repo e os links para fora dele, que a extensão `contexto` leva. Não importa o pacote do pi,
// para o teste de `agents/tests/` carregar este arquivo no Node: escreva só sintaxe que o Node apaga (sem enum nem
// parameter property) e importe com `.ts`.
import { existsSync, readdirSync, readFileSync } from "node:fs"
import { join } from "node:path"
import { realOr } from "../../../comum/caminhos.ts"
import { findProject } from "../../../comum/contexto.ts"
import { trustKey } from "../../confianca.ts"
import { outsideImports, outsideLinks } from "../contexto/contexto.ts"
import { denyRules, evaluate, settingsRules } from "./regras.ts"
import type { RuleSet } from "./regras.ts"

export type Project = {
  root: string
  /** Um conjunto por arquivo de settings que se leu, cada um com a sua origem. */
  rules: RuleSet[]
  /** Os `hooks` dos arquivos, evento a evento, na ordem em que eles entram. */
  hooks?: Record<string, unknown>
  /** Por que um arquivo de settings que existe não se confere. */
  broken?: string
}

/**
 * Os arquivos de settings do projeto e a origem de cada um. O local costuma ficar fora do git, então num worktree
 * quem vale é o da raiz do clone principal, como no Claude Code; um que esteja no próprio worktree também se lê.
 */
function settingsFiles(root: string, cwd: string, home: string): { file: string; origin: string }[] {
  const files = ["settings.json", "settings.local.json"].map((name) => ({
    file: join(root, ".claude", name),
    origin: ".claude/" + name + " do projeto",
  }))
  // A mesma conferência da confiança: um `.git` posto à mão não traz os settings de outro repo.
  const main = trustKey(cwd)
  if (main !== realOr(root) && realOr(join(main, ".claude")) !== realOr(join(home, ".claude"))) {
    const origin = ".claude/settings.local.json do clone principal"
    files.push({ file: join(main, ".claude", "settings.local.json"), origin })
  }
  return files
}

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
  const rules: RuleSet[] = []
  const hooks: Record<string, unknown[]> = {}
  const broken: string[] = []
  // O arquivo que não se confere não tira o que os outros dizem.
  for (const { file, origin } of settingsFiles(root, cwd, home)) {
    if (!existsSync(file)) continue
    if (barred(file, cwd, home)) {
      broken.push(origin + " leva a um arquivo que o deny.json barra")
      continue
    }
    try {
      const data = JSON.parse(readFileSync(file, "utf8")) as Record<string, unknown>
      rules.push(settingsRules(data, origin, root))
      const own = data.hooks
      if (typeof own !== "object" || own === null || Array.isArray(own)) continue
      for (const [event, groups] of Object.entries(own)) {
        if (Array.isArray(groups)) (hooks[event] ??= []).push(...groups)
      }
    } catch {
      // O erro do `JSON.parse` cita o conteúdo do arquivo: não se repassa.
      broken.push(origin + " não se lê como settings do Claude Code")
    }
  }
  return {
    root,
    rules,
    hooks: Object.keys(hooks).length > 0 ? hooks : undefined,
    broken: broken.length > 0 ? broken.join("; ") : undefined,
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

/** Os `.md` de `.claude/agents/`, também em subpastas, sem os que levam a arquivo barrado. */
export function projectAgents(cwd: string, home: string): string[] {
  const root = projectRoot(cwd, home)
  if (!root) return []
  const base = join(root, ".claude", "agents")
  let names: string[]
  try {
    names = readdirSync(base, { recursive: true, encoding: "utf8" }).sort()
  } catch {
    return []
  }
  return names
    .filter((name) => name.endsWith(".md"))
    .map((name) => join(base, name))
    .filter((file) => !barred(file, cwd, home))
}

/** O que neste projeto depende da confiança, em palavras para a pergunta; vazio, não há o que perguntar. */
export function needsTrust(cwd: string, home: string): string[] {
  const found: string[] = []
  const project = loadProject(cwd, home)
  if (project?.broken) found.push(project.broken)
  const events = Object.entries(project?.hooks ?? {})
    .filter(([, groups]) => (groups as unknown[]).length > 0)
    .map(([event]) => event)
  if (events.length > 0) found.push("hooks, que rodam comandos (" + events.join(", ") + ")")
  if (project?.rules.some((set) => set.deny.length + set.ask.length > 0)) {
    found.push("regras de permissão (deny e ask)")
  }
  const skills = projectSkills(cwd, home).map((dir) => dir.slice(dir.lastIndexOf("/") + 1))
  if (skills.length > 0) found.push("skills (" + skills.join(", ") + ")")
  const agents = projectAgents(cwd, home).map((file) => file.slice(file.lastIndexOf("/") + 1, -3))
  if (agents.length > 0) found.push("agentes (" + agents.join(", ") + ")")
  const imports = outsideImports(cwd, home)
  if (imports.length > 0) found.push("@import de arquivo de fora do repo (" + imports.join(", ") + ")")
  const links = outsideLinks(cwd, home)
  if (links.length > 0) found.push("link para arquivo de fora do repo (" + links.join(", ") + ")")
  return found
}
