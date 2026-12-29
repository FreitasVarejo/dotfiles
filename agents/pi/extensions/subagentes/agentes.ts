// Os agentes que a ferramenta `agent` lança, das mesmas definições do Claude Code: os do pacote
// (`agents/subagents/`) e, em pasta confiável (`agents/pi/confianca.ts`), os do `.claude/agents` do projeto, que
// vencem os do pacote no mesmo nome. Aqui cada definição vira os argumentos do `pi` do subagente. Não importa o
// pacote do pi, para o teste de `agents/tests/` carregar este arquivo no Node: quem lê o frontmatter é o
// `parseFrontmatter` do pi, que entra por parâmetro. Escreva só sintaxe que o Node apaga (sem enum nem parameter
// property) e importe com `.ts`.
//
// - `tools` e `disallowedTools` viram `--tools` e `--exclude-tools`. Ferramenta sem par no pi sai, e a entrada com
//   especificador (`Bash(git *)`) também sai do `tools`: liberar a ferramenta inteira daria mais do que ela pede.
//   Uma ferramenta MCP nomeada leva junto o `codemode`: por ele se chama a de um servidor que não a declara
//   ao modelo (a exposição padrão do pi), e ele só alcança o que está na lista.
// - `model`: o apelido passa pelo mapa de modelos da máquina (o `modelos.json` do OpenCode, o único);
//   `provider/id` vai como está; `inherit`, ausente ou sem tradução ficam com o modelo da sessão.
// - `effort` vira `--thinking`; ausente, vale o da sessão.
// - `hooks` vão no ambiente, e a extensão `travas` os roda no subagente. O `SubagentStop` vale como o `Stop`.
import { readdirSync, readFileSync, realpathSync } from "node:fs"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"
import { findProject } from "../../../comum/contexto.ts"
import { trusted } from "../../confianca.ts"
import { loadProject, projectAgents } from "../travas/projeto.ts"
import { denyRules } from "../travas/regras.ts"

export type Parse = (content: string) => { frontmatter: Record<string, unknown>; body: string }

export type Definicao = {
  nome: string
  descricao: string
  corpo: string
  /** `undefined`: todas. */
  ferramentas?: string[]
  semFerramentas: string[]
  modelo?: string
  esforco?: string
  hooks?: Record<string, unknown>
  origem: "pacote" | "projeto"
}

export type Sessao = {
  /** O modelo da sessão principal, `provider/id`. */
  modelo?: string
  esforco: string
  /** Apelido → `provider/id`. */
  mapa: Record<string, string>
}

// Do caminho real deste arquivo: a extensão entra na config do pi por symlink.
const PACOTE = join(dirname(realpathSync(fileURLToPath(import.meta.url))), "..", "..", "..", "subagents")

/** Ferramenta do Claude Code → ferramenta do pi; as de MCP têm o mesmo nome nos dois. */
const FERRAMENTAS: Record<string, string> = {
  Read: "read",
  Grep: "grep",
  Glob: "find",
  LS: "ls",
  Bash: "bash",
  Edit: "edit",
  MultiEdit: "edit",
  Write: "write",
}
/** As do pi que já vêm ligadas não incluem estas três, que o Claude Code dá a quem não declara `tools`. */
const ALEM_DAS_PADRAO = ["grep", "find", "ls"]
const APELIDOS = ["opus", "sonnet", "haiku"]
const ESFORCOS = ["low", "medium", "high", "xhigh", "max"]

export function mapaDeModelos(env: Record<string, string | undefined>, home: string): Record<string, string> {
  const config = env.OPENCODE_CONFIG_DIR || join(env.XDG_CONFIG_HOME || join(home, ".config"), "opencode")
  try {
    const data: unknown = JSON.parse(readFileSync(join(config, "modelos.json"), "utf8"))
    if (typeof data !== "object" || data === null) return {}
    return Object.fromEntries(Object.entries(data).filter(([, v]) => typeof v === "string" && v.includes("/")))
  } catch {
    return {}
  }
}

const lista = (value: unknown): string[] | undefined => {
  if (typeof value === "string") value = value.split(/,(?![^(]*\))/)
  if (!Array.isArray(value)) return undefined
  return value.map((item) => String(item).trim()).filter(Boolean)
}

/**
 * O Claude Code aceita `description: Faz isto: e aquilo`, que o YAML recusa: na falha, o valor solto com `: `, de
 * uma chave sem recuo, ganha aspas e se lê de novo. O que é aninhado (os `hooks`) fica como está.
 */
function ler(texto: string, parse: Parse): ReturnType<Parse> {
  try {
    return parse(texto)
  } catch {
    const fim = texto.indexOf("\n---", 3)
    const cabeca = texto.slice(0, fim).replace(
      /^([A-Za-z][\w-]*):[ \t]+(?![\s"'[{|>&*])(.*: .*?)[ \t\r]*$/gm,
      (_linha, chave, valor) => chave + ": " + JSON.stringify(valor),
    )
    return parse(cabeca + texto.slice(fim))
  }
}

function definicao(arquivo: string, origem: Definicao["origem"], parse: Parse): Definicao {
  const { frontmatter, body } = ler(readFileSync(arquivo, "utf8"), parse)
  const { name, description, model, effort, hooks } = frontmatter
  if (typeof name !== "string" || !name.trim() || typeof description !== "string") {
    throw new Error("sem `name` ou `description`")
  }
  return {
    nome: name.trim(),
    descricao: description.trim(),
    corpo: body.trim(),
    ferramentas: lista(frontmatter.tools),
    semFerramentas: lista(frontmatter.disallowedTools) ?? [],
    modelo: typeof model === "string" ? model.trim() : undefined,
    esforco: typeof effort === "string" ? effort.trim() : undefined,
    hooks: typeof hooks === "object" && hooks !== null && !Array.isArray(hooks) ? { ...hooks } : undefined,
    origem,
  }
}

function doPacote(): string[] {
  return readdirSync(PACOTE)
    .filter((name) => name.endsWith(".md"))
    .sort()
    .map((name) => join(PACOTE, name))
}

/** Os agentes que valem nesta pasta; o que não se lê vira aviso, e não agente. */
export function carregar(cwd: string, home: string, parse: Parse): { agentes: Map<string, Definicao>; avisos: string[] } {
  const agentes = new Map<string, Definicao>()
  const avisos: string[] = []
  const juntar = (arquivos: string[], origem: Definicao["origem"]) => {
    for (const arquivo of arquivos) {
      try {
        const agente = definicao(arquivo, origem, parse)
        agentes.set(agente.nome, agente)
      } catch {
        // O erro do YAML cita o trecho do arquivo: só o nome dele sai.
        avisos.push("Agente ignorado, o frontmatter não se lê: " + arquivo)
      }
    }
  }
  juntar(doPacote(), "pacote")
  if (trusted(cwd, home)) juntar(projectAgents(cwd, home), "projeto")
  return { agentes, avisos }
}

/** A regra que barra este agente: a lista `agent` do `deny.json` ou um `Agent(nome)` do projeto confiado. */
export function barrado(nome: string, cwd: string, home: string): string | undefined {
  let regras
  try {
    regras = [denyRules()]
  } catch {
    return "não foi possível conferir o deny.json"
  }
  if (trusted(cwd, home)) regras.push(...(loadProject(cwd, home)?.rules ?? []))
  for (const set of regras) {
    const regra = set.deny.find((rule) => rule === "Agent(" + nome + ")" || rule === "Agent" || rule === "Agent(*)")
    if (regra) return regra + " (" + set.origin + ")"
  }
  return undefined
}

function modeloDe(def: Definicao, sessao: Sessao): { modelo?: string; aviso?: string } {
  const pedido = def.modelo
  if (!pedido || pedido === "inherit") return { modelo: sessao.modelo }
  if (pedido.includes("/")) return { modelo: pedido }
  // Também o nome inteiro de um modelo do Claude (`claude-haiku-...`).
  const apelido = APELIDOS.find((a) => pedido === a || (pedido.startsWith("claude-") && pedido.includes(a)))
  const mapeado = apelido ? sessao.mapa[apelido] : undefined
  if (mapeado) return { modelo: mapeado }
  return {
    modelo: sessao.modelo,
    aviso: "O modelo `" + pedido + "` do agente " + def.nome + " não tem tradução no modelos.json: fica o da sessão.",
  }
}

const traduz = (nome: string): string | undefined => {
  if (!nome.startsWith("mcp__")) return FERRAMENTAS[nome]
  // `mcp__servidor` é o servidor inteiro.
  return nome.split("__").length === 2 ? nome + "__*" : nome
}

function ferramentas(def: Definicao): string[] {
  const nega = [...new Set(def.semFerramentas.map((nome) => traduz(nome.replace(/\(.*$/s, ""))).filter(Boolean))]
  const args: string[] = []
  if (def.ferramentas) {
    const todas = def.ferramentas.includes("*")
    const permitidas = [...new Set(def.ferramentas.map(traduz).filter((nome): nome is string => Boolean(nome)))]
    if (!todas) {
      if (permitidas.length === 0) return ["--no-tools", "--no-mcp"]
      const mcp = permitidas.some((nome) => nome.startsWith("mcp__"))
      args.push("--tools", [...permitidas, ...(mcp ? ["codemode"] : [])].join(","))
      if (!mcp) args.push("--no-mcp")
    }
  }
  if (args.length === 0) args.push("--tools", ALEM_DAS_PADRAO.map((nome) => "+" + nome).join(","))
  if (nega.length > 0) args.push("--exclude-tools", nega.join(","))
  return args
}

/** Os hooks no formato dos settings, com o `SubagentStop` somado ao `Stop`. */
export function ganchos(def: Definicao): Record<string, unknown[]> | undefined {
  const saida: Record<string, unknown[]> = {}
  for (const [evento, grupos] of Object.entries(def.hooks ?? {})) {
    if (!Array.isArray(grupos) || grupos.length === 0) continue
    ;(saida[evento === "SubagentStop" ? "Stop" : evento] ??= []).push(...grupos)
  }
  return Object.keys(saida).length > 0 ? saida : undefined
}

export type Pedido = {
  args: string[]
  /** `provider/id`, para a tela. */
  modelo?: string
  /** Os hooks do agente e a raiz do projeto, para o ambiente. */
  hooks?: { raiz: string; hooks: Record<string, unknown[]> }
  avisos: string[]
}

export function argumentos(def: Definicao, sessao: Sessao, cwd: string): Pedido {
  const { modelo, aviso } = modeloDe(def, sessao)
  const esforco = def.esforco && ESFORCOS.includes(def.esforco) ? def.esforco : sessao.esforco
  const args = [...ferramentas(def), ...(modelo ? ["--model", modelo] : []), "--thinking", esforco]
  if (def.corpo) args.push("--append-system-prompt", def.corpo)
  const hooks = ganchos(def)
  return { args, modelo, hooks: hooks && { raiz: findProject(cwd).root, hooks }, avisos: aviso ? [aviso] : [] }
}

/** A lista que vai no prompt de sistema da sessão principal. */
export function catalogo(agentes: Map<string, Definicao>, permitido: (nome: string) => boolean): string {
  const linhas = [...agentes.values()]
    .filter((agente) => permitido(agente.nome))
    .map((agente) => "- " + agente.nome + ": " + agente.descricao.replace(/\s+/g, " "))
  return "Os agentes que o `subagent_type` da ferramenta `agent` aceita:\n" + linhas.join("\n")
}
