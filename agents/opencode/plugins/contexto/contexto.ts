// A parte do contexto que é do OpenCode: os `AGENTS.md` que ele já lê sozinho, e de que repo vêm os `CLAUDE.md` de
// subpasta, que aqui não têm confiança a pedir. O resto está em
// `agents/comum/contexto.ts`, que o pi também importa; este arquivo o reexporta, para `server.ts` ter uma
// porta só, e não importa o pacote do OpenCode, para o teste de `agents/tests/` carregá-lo no Node.
// Escreva só sintaxe que o Node apaga (sem enum nem parameter property) e importe com `.ts`.
import { dirname, join, resolve } from "node:path"
import {
  claudeMdEntries as entradas,
  findProject,
  foldersBelow,
  inside,
  isDir,
  nestedClaudeMd,
  readText,
  realOr,
  repoOf,
  touchedPaths,
} from "../../../comum/contexto.ts"
import type { Entry, Nested } from "../../../comum/contexto.ts"

export * from "../../../comum/contexto.ts"

/**
 * Os `AGENTS.md` que o OpenCode carrega na partida, pelo caminho real: o global
 * (`$OPENCODE_CONFIG_DIR` ou `$XDG_CONFIG_HOME/opencode`) e o de cada pasta da sessão até a home
 * (fora da home, até a raiz do projeto). Os aninhados sob demanda não entram: só valem depois de uma leitura.
 */
export function nativeAgentsMd(cwd: string, home: string, env: Record<string, string | undefined> = process.env): Set<string> {
  const start = resolve(cwd)
  const base = resolve(home)
  const stop = inside(base, start) ? base : findProject(start).root
  const files = [join(env.OPENCODE_CONFIG_DIR || join(env.XDG_CONFIG_HOME || join(base, ".config"), "opencode"), "AGENTS.md")]
  for (let current = start; inside(stop, current); current = dirname(current)) {
    files.push(join(current, "AGENTS.md"))
    if (current === stop || dirname(current) === current) break
  }
  return new Set(files.filter((file) => readText(file) !== undefined).map(realOr))
}

/** O `read` do OpenCode carrega sozinho o `AGENTS.md` das pastas até a do arquivo, ou até a pasta lida. */
export function loadedByRead(cwd: string, tool: string, input: unknown): string[] {
  if (tool !== "read") return []
  // Uma pasta lida conta como o `AGENTS.md` dela.
  const files = touchedPaths(tool, input).map((path) => (isDir(resolve(cwd, path)) ? join(path, "AGENTS.md") : path))
  return foldersBelow(cwd, files).map((dir) => realOr(join(dir, "AGENTS.md")))
}

/**
 * Os `CLAUDE.md` e `CLAUDE.local.md` de subpasta que o arquivo tocado traz (`nestedClaudeMd`), só os do repo da
 * sessão. `inContext` é o que já entrou nela; o `@import` do que o `read` carrega sozinho não se repete.
 */
export function folderEntries(
  cwd: string,
  home: string,
  tool: string,
  input: unknown,
  inContext: ReadonlySet<string> = new Set(),
): Nested[] {
  const touched = touchedPaths(tool, input)
  if (touched.length === 0) return []
  const native = new Set([...nativeAgentsMd(cwd, home), ...inContext, ...loadedByRead(cwd, tool, input)])
  return nestedClaudeMd(cwd, home, touched, native, { only: repoOf(cwd, cwd) })
}

/** As entradas dos `CLAUDE.md`, sem o `@import` dos `AGENTS.md` que o OpenCode já lê. */
export function claudeMdEntries(cwd: string, home: string): Entry[] {
  return entradas(cwd, home, nativeAgentsMd(cwd, home))
}
