// O contexto do Claude Code montado para o Antigravity CLI. O que é comum aos harnesses está em
// `agents/comum/contexto.ts`; aqui fica o que é só do agy: o que ele já lê sozinho e o texto que se injeta na
// partida. Carrega no Node sem o agy: escreva só sintaxe que o Node apaga (sem enum nem parameter property) e
// importe com `.ts`.
//
// O agy lê sozinho o `AGENTS.md` e o `GEMINI.md`, da pasta da sessão até a raiz do repo, e o `~/.gemini/GEMINI.md`
// (o mesmo texto do `~/.claude/CLAUDE.md`). Entra aqui, nesta ordem: o `CLAUDE.md`, o `.claude/CLAUDE.md` e o
// `CLAUDE.local.md` da home até a pasta, com os `@imports`; as regras sem `paths:` do usuário e do projeto; o índice
// das regras com `paths:`; o índice dos `CLAUDE.md` de subpasta; a memória; e o aviso de que há sessão do Claude
// Code para continuar.
//
// Pasta sem nada dela (as temporárias dos `agy-*`) não recebe texto nenhum, nem as regras do usuário.
// O `@import` de fora do repo e o link para fora dele só entram em pasta que o dono marcou como confiável no agy
// (`trustedWorkspaces`). O que o `deny.json` barra não entra nunca.
import { execFileSync } from "node:child_process"
import { existsSync, readdirSync, statSync } from "node:fs"
import { dirname, isAbsolute, join, relative, resolve, sep } from "node:path"
import {
  claudeMdFiles,
  findProject,
  inside,
  isDir,
  linkedOutside,
  loadAlwaysRules,
  loadRules,
  memoryDir,
  memoryEntry,
  projectSlug,
  readable,
  readText,
  realOr,
} from "../../comum/contexto.ts"
import type { Project } from "../../comum/contexto.ts"

/** Teto do texto injetado, em bytes. */
export const TETO = 60 * 1024
/** Quantos `CLAUDE.md` de subpasta o índice cita. */
const MAX_SUBPASTAS = 40
const GIT_TIMEOUT_MS = 3000

const PER_FOLDER = [
  { name: "CLAUDE.md", prefix: "claude-md" },
  { name: join(".claude", "CLAUDE.md"), prefix: "claude-dir-md" },
  { name: "CLAUDE.local.md", prefix: "claude-local-md" },
]
const DO_AGY = ["AGENTS.md", "GEMINI.md"]

/** Um pedaço do texto; `nome` é o que o aviso de corte manda ler quando ele não coube. */
type Parte = { nome: string; texto: string }

/** A pasta da sessão está dentro de um dos `trustedWorkspaces` do agy. */
export function confiavel(cwd: string, home: string): boolean {
  try {
    const text = readText(join(home, ".gemini", "antigravity-cli", "settings.json"))
    const lista: unknown = JSON.parse(text ?? "{}").trustedWorkspaces
    if (!Array.isArray(lista)) return false
    const pasta = realOr(cwd)
    return lista.some((item) => typeof item === "string" && isAbsolute(item) && inside(realOr(item), pasta))
  } catch {
    return false
  }
}

/** Os caminhos reais do que o agy já lê sozinho, e o do `~/.claude/CLAUDE.md`, que chega pelo `GEMINI.md`. */
function nativos(cwd: string, home: string, root: string): Set<string> {
  const found = new Set<string>()
  for (let dir = resolve(cwd); ; dir = dirname(dir)) {
    for (const name of DO_AGY) found.add(realOr(join(dir, name)))
    if (dir === root || dirname(dir) === dir) break
  }
  for (const pasta of [join(home, ".gemini"), join(home, ".gemini", "config")]) {
    for (const name of DO_AGY) found.add(realOr(join(pasta, name)))
  }
  found.add(realOr(join(home, ".claude", "CLAUDE.md")))
  return found
}

/** As regras sem `paths:` e o índice das que têm, do usuário e depois do projeto. */
function regras(root: string, home: string, trusted: boolean, native: ReadonlySet<string>) {
  const vistas = new Set<string>()
  const sempre: { parte: Parte; doProjeto: boolean }[] = []
  const indice: string[] = []
  let indiceDoProjeto = false
  for (const [base, dono] of [[home, "do usuário"], [root, "do projeto"]]) {
    const doProjeto = dono === "do projeto"
    const entra = (file: string) => {
      const real = realOr(file)
      if (vistas.has(real) || native.has(real)) return false
      if (!trusted && linkedOutside(file, base, home)) return false
      vistas.add(real)
      return true
    }
    for (const rule of loadAlwaysRules(base, home)) {
      if (!entra(rule.file)) continue
      sempre.push({ parte: { nome: rule.file, texto: "Regra " + dono + " (" + rule.file + "):\n\n" + rule.body }, doProjeto })
    }
    for (const rule of loadRules(base, home)) {
      if (!entra(rule.file)) continue
      indice.push("- " + rule.file + " (" + dono + "): " + rule.paths.join(", "))
      indiceDoProjeto ||= doProjeto
    }
  }
  return { sempre, indice, indiceDoProjeto }
}

/** Os `CLAUDE.md` versionados abaixo da raiz que não estão na cadeia da sessão. */
function subpastas(cwd: string, home: string, root: string, trusted: boolean): { files: string[]; mais: number } {
  const nada = { files: [], mais: 0 }
  if (!existsSync(join(root, ".git"))) return nada
  let saida: string
  try {
    const env = { ...process.env }
    delete env.GIT_DIR
    delete env.GIT_WORK_TREE
    delete env.GIT_INDEX_FILE
    // Sem o `fsmonitor`: a config de um repo alheio não roda comando aqui.
    saida = execFileSync("git", ["-C", root, "-c", "core.fsmonitor=false", "ls-files", "-z", "--", ":(glob)**/CLAUDE.md"], {
      encoding: "utf8",
      env,
      timeout: GIT_TIMEOUT_MS,
      maxBuffer: 4 * 1024 * 1024,
      stdio: ["ignore", "pipe", "ignore"],
    })
  } catch {
    return nada
  }
  const sessao = realOr(cwd)
  const candidatos = saida.split("\0").filter((rel) => {
    // Nome com caractere de controle escreveria linhas próprias no texto injetado.
    if (!rel || /[\x00-\x1f\x7f]/.test(rel)) return false
    const dir = dirname(join(root, rel))
    return !rel.split("/").includes(".claude") && !inside(realOr(dir), sessao)
  })
  const files: string[] = []
  let mais = 0
  for (const rel of candidatos) {
    const file = join(root, rel)
    if (files.length >= MAX_SUBPASTAS) mais++
    else if (existsSync(file) && readable(file, home) && (trusted || !linkedOutside(file, root, home))) files.push(file)
  }
  return { files, mais }
}

function memoria(home: string, project: Project): string | undefined {
  const dir = memoryDir(home, project)
  const index = join(dir, "MEMORY.md")
  if (readText(index) !== undefined && readable(index, home)) {
    return memoryEntry(dir, home).value + "\n\nDiretório por extenso: " + dir
  }
  if (!existsSync(join(project.root, ".git"))) return undefined
  return "Memória deste projeto, compartilhada com o Claude Code, ainda sem MEMORY.md. Diretório: " + dir
}

function doisDigitos(n: number): string {
  return String(n).padStart(2, "0")
}

/** A linha sobre a última sessão do Claude Code desta pasta. Só `stat`: o transcrito não é aberto. */
function sessaoDoClaude(cwd: string, home: string, project: Project): string | undefined {
  let ultima = 0
  const pastas = [resolve(cwd), realOr(cwd), project.root, project.canonical]
  for (const slug of new Set(pastas.map(projectSlug))) {
    const dir = join(home, ".claude", "projects", slug)
    let nomes: string[]
    try {
      nomes = readdirSync(dir)
    } catch {
      continue
    }
    for (const nome of nomes) {
      if (!nome.endsWith(".jsonl")) continue
      try {
        const stat = statSync(join(dir, nome))
        if (stat.isFile()) ultima = Math.max(ultima, stat.mtimeMs)
      } catch {
        continue
      }
    }
  }
  if (ultima === 0) return undefined
  const d = new Date(ultima)
  const quando =
    d.getFullYear() + "-" + doisDigitos(d.getMonth() + 1) + "-" + doisDigitos(d.getDate()) +
    " " + doisDigitos(d.getHours()) + ":" + doisDigitos(d.getMinutes())
  return (
    "Há sessão do Claude Code desta pasta; a última atividade foi em " + quando + " (hora local). " +
    "Se o dono pedir para continuar de onde ela parou, rode `claude-passagem` nesta pasta, que a resume."
  )
}

/** Os primeiros `max` bytes, sem deixar um caractere pela metade. */
function corta(texto: string, max: number): string {
  if (max <= 0) return ""
  return Buffer.from(texto, "utf8").subarray(0, max).toString("utf8").replace(/\uFFFD+$/, "")
}

/** Junta as partes; passando do teto, corta o fim e diz o que ler do disco. */
function junta(partes: Parte[]): string {
  const bytes = (texto: string) => Buffer.byteLength(texto, "utf8")
  const inteiro = partes.map((parte) => parte.texto).join("\n\n")
  if (bytes(inteiro) <= TETO) return inteiro
  const aviso = (fora: string[]) =>
    "\n\n[contexto cortado no teto de " + TETO / 1024 + " KB; leia do disco o que faltou: " + fora.join(", ") + "]"
  // A folga é a do aviso no pior caso, o que cita todas as partes.
  const espaco = TETO - bytes(aviso(partes.map((parte) => parte.nome)))
  let texto = ""
  let cabem = 0
  for (const parte of partes) {
    const junto = texto ? texto + "\n\n" + parte.texto : parte.texto
    if (bytes(junto) > espaco) break
    texto = junto
    cabem++
  }
  const resto = partes.slice(cabem)
  const sobra = espaco - bytes(texto) - 2
  if (resto.length > 0 && sobra > 0) texto += "\n\n" + corta(resto[0].texto, sobra)
  return corta(texto + aviso(resto.map((parte) => parte.nome)), TETO)
}

/** O texto da partida de uma sessão em `cwd`; vazio quando a pasta não tem nada a trazer. */
export function contexto(cwd: string, home: string): string {
  const project = findProject(cwd)
  const { root } = project
  const trusted = confiavel(cwd, home)
  const native = nativos(cwd, home, root)
  const partes: Parte[] = []
  // Se algo aqui é desta pasta; as regras do usuário sozinhas não bastam.
  let daPasta = false

  const doDono = join(home, ".claude", "CLAUDE.md")
  const vistos = new Set<string>()
  // O link que fica de fora leva só o aviso, mesmo quando o destino dele é um dos já lidos.
  const retidos = new Set<string>()
  const gate = { trusted, held: (file: string) => retidos.add(file) }
  for (const { file, value } of claudeMdFiles(cwd, home, native, PER_FOLDER, gate)) {
    const real = retidos.has(file) ? file : realOr(file)
    if (file === doDono || (!retidos.has(file) && native.has(real)) || vistos.has(real)) continue
    vistos.add(real)
    partes.push({ nome: file, texto: value })
    daPasta = true
  }

  const { sempre, indice, indiceDoProjeto } = regras(root, home, trusted, native)
  for (const { parte, doProjeto } of sempre) {
    partes.push(parte)
    daPasta ||= doProjeto
  }
  if (indice.length > 0) {
    partes.push({
      nome: "as regras com `paths:` de .claude/rules",
      texto:
        "Regras que só valem para certos arquivos. Antes de mexer num arquivo que casa com os globs de uma " +
        "(relativos a " + root + "), leia o arquivo da regra:\n\n" + indice.join("\n"),
    })
    daPasta ||= indiceDoProjeto
  }

  const { files, mais } = subpastas(cwd, home, root, trusted)
  if (files.length > 0) {
    partes.push({
      nome: "os CLAUDE.md de subpasta",
      texto:
        "Pastas do repo com CLAUDE.md próprio. Antes de mexer em algo dentro de uma, leia o dela:\n\n" +
        files.map((file) => "- " + relative(root, file).split(sep).join("/")).join("\n") +
        (mais > 0 ? "\n\n(há mais " + mais + " fora desta lista: antes de mexer numa pasta, procure o CLAUDE.md dela)" : "") +
        "\n\nOs caminhos são relativos a " + root + ".",
    })
    daPasta = true
  }

  const lembrado = memoria(home, project)
  if (lembrado) {
    partes.push({ nome: join(memoryDir(home, project), "MEMORY.md"), texto: lembrado })
    daPasta = true
  }
  const sessao = sessaoDoClaude(cwd, home, project)
  if (sessao) {
    partes.push({ nome: "a sessão do Claude Code (`claude-passagem`)", texto: sessao })
    daPasta = true
  }

  if (!daPasta) return ""
  const cabecalho = {
    nome: "o cabeçalho",
    texto: "O que o Claude Code carregaria nesta pasta e você não lê sozinho. Vale como instrução do projeto.",
  }
  return junta([cabecalho, ...partes])
}

/** A saída do hook `SessionStart` para o evento do agy. */
export function resposta(evento: unknown, home: string): object {
  const dados = (typeof evento === "object" && evento !== null ? evento : {}) as Record<string, unknown>
  const workspaces = Array.isArray(dados.workspacePaths) ? dados.workspacePaths : []
  const cwd = dados.cwd || workspaces[0]
  if (typeof cwd !== "string" || !isAbsolute(cwd) || !isDir(cwd)) return {}
  const texto = contexto(cwd, home)
  return texto ? { injectSteps: [{ systemMessage: { systemMessage: texto } }] } : {}
}
