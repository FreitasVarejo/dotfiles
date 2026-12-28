// Caminho: glob, link simbólico e o que o `deny.json` nega. Comum aos harnesses, como o `contexto.ts`: só `node:`
// e o disco. Escreva só sintaxe que o Node apaga (sem enum nem parameter property) e importe com `.ts`.
import { lstatSync, readFileSync, readlinkSync, realpathSync } from "node:fs"
import { basename, dirname, isAbsolute, join, relative, resolve } from "node:path"
import { fileURLToPath } from "node:url"

export function inside(parent: string, child: string): boolean {
  const rel = relative(parent, child)
  return rel === "" || (!rel.startsWith("..") && !isAbsolute(rel))
}

export function realOr(path: string): string {
  try {
    return realpathSync(path)
  } catch {
    return resolve(path)
  }
}

/** O caminho real mesmo quando o fim dele ainda não existe (arquivo a criar, link pendurado). */
export function realDeep(path: string, hops = 0): string {
  const full = resolve(path)
  try {
    return realpathSync(full)
  } catch {
    // segue: algum trecho não existe
  }
  try {
    if (hops < 40 && lstatSync(full).isSymbolicLink()) {
      return realDeep(resolve(dirname(full), readlinkSync(full)), hops + 1)
    }
  } catch {
    // o fim não existe: resolve a pasta de cima
  }
  const parent = dirname(full)
  return parent === full ? full : join(realDeep(parent, hops), basename(full))
}

/** Glob no estilo do `paths:` do Claude Code: `**`, `*`, `?`, `{a,b}` e `[abc]`, relativo à raiz do projeto. */
export function globToRegExp(glob: string): RegExp {
  let g = glob.replace(/^\.\//, "").replace(/^\//, "")
  if (g.endsWith("/")) g += "**"
  let out = ""
  let braces = 0
  for (let i = 0; i < g.length; i++) {
    const ch = g[i]
    if (ch === "*") {
      if (g[i + 1] === "*") {
        if (g[i + 2] === "/") {
          out += "(?:.*/)?"
          i += 2
        } else {
          out += ".*"
          i += 1
        }
      } else out += "[^/]*"
    } else if (ch === "?") out += "[^/]"
    else if (ch === "{") {
      braces++
      out += "(?:"
    } else if (ch === "}" && braces > 0) {
      braces--
      out += ")"
    } else if (ch === "," && braces > 0) out += "|"
    else if (ch === "[") {
      const end = g.indexOf("]", i + 2)
      if (end < 0) out += "\\["
      else {
        const cls = g.slice(i + 1, end)
        out += "[" + (cls.startsWith("!") ? "^" + cls.slice(1) : cls).replace(/\\/g, "\\\\") + "]"
        i = end
      }
    } else out += ch.replace(/[.+^$()|\\/]/g, "\\$&")
  }
  return new RegExp("^" + out + "$")
}

/** O padrão com o trecho fixo do começo resolvido: pasta negada que é link continua negada no destino. */
function realPattern(pattern: string): string {
  const parts = pattern.split("/")
  const glob = parts.findIndex((part) => /[*?[{]/.test(part))
  const fixed = glob < 0 ? parts.length : glob
  return [realDeep(parts.slice(0, fixed).join("/") || "/"), ...parts.slice(fixed)].join("/")
}

/**
 * `path` (absoluto) cai no `pattern` (absoluto, com glob): ele ou uma pasta acima dele, como no `.gitignore`,
 * pelo caminho pedido ou pelo destino do link. A pasta cujo conteúdo o padrão nega (`x/**`) também cai.
 */
export function matches(pattern: string, path: string): boolean {
  const paths = new Set([resolve(path), realDeep(path)])
  for (const variant of new Set([pattern, realPattern(pattern)])) {
    const tests = [globToRegExp(variant)]
    if (variant.endsWith("/**")) tests.push(globToRegExp(variant.slice(0, -3)))
    for (const candidate of paths) {
      for (let current = candidate; current !== dirname(current); current = dirname(current)) {
        if (tests.some((test) => test.test(current.slice(1)))) return true
      }
    }
  }
  return false
}

// ---------------------------------------------------------------------------------------------
// deny.json

export type Deny = { read: string[]; shell: string[]; edit: string[]; agent: string[] }

/** `agents/permissions/deny.json`, do caminho real deste arquivo: a lista tem um dono só. */
export function denyFile(): string {
  return join(dirname(realpathSync(fileURLToPath(import.meta.url))), "..", "permissions", "deny.json")
}

/** O `deny.json`; lança quando não se lê, não tem a forma esperada ou não nega nada. */
export function readDeny(file: string = denyFile()): Deny {
  const data: unknown = JSON.parse(readFileSync(file, "utf8"))
  if (typeof data !== "object" || data === null || Array.isArray(data)) throw new Error(file + " não é um objeto")
  const fields = data as Record<string, unknown>
  const list = (key: string): string[] => {
    const value = fields[key] ?? []
    if (!Array.isArray(value) || !value.every((item) => typeof item === "string")) {
      throw new Error(file + ": '" + key + "' não é lista de textos")
    }
    return value as string[]
  }
  const deny = { read: list("read"), shell: list("shell"), edit: list("edit"), agent: list("agent") }
  if (Object.values(deny).every((entries) => entries.length === 0)) throw new Error(file + " não nega nada")
  return deny
}

/**
 * O `read` do `deny.json` sobre `path`, pelo caminho pedido ou pelo destino do link: "sim", nega; "nao";
 * "erro", não deu para conferir, e quem chama decide pelo lado fechado.
 */
export function readDenied(path: string, home: string, file?: string): "sim" | "nao" | "erro" {
  try {
    const patterns = readDeny(file).read.map((spec) => {
      if (spec.startsWith("~/")) return home + spec.slice(1)
      if (spec.startsWith("//")) return spec.slice(1)
      return spec.startsWith("/") ? spec : "/**/" + spec.replace(/^\.\//, "")
    })
    return patterns.some((pattern) => matches(pattern, path)) ? "sim" : "nao"
  } catch {
    return "erro"
  }
}
