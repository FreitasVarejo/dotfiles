// O texto pronto de uma skill, como o Claude Code o monta, sem importar o pacote do pi, para o teste de
// `agents/tests/` carregar este arquivo no Node: quem lê o frontmatter é o `parseFrontmatter` do pi, que entra por
// parâmetro. Escreva só sintaxe que o Node apaga (sem enum nem parameter property) e importe com `.ts`.
//
// - `$ARGUMENTS` vale em todos os lugares; a skill sem ele recebe o pedido no fim. `${CLAUDE_SESSION_ID}` é o id da
//   sessão e `${CLAUDE_SKILL_DIR}`, a pasta da skill.
// - O script é a linha que é só `` !`comando` ``, fora de bloco de código, e a saída dele entra no lugar. A linha
//   sai só do arquivo da skill: o que entra pelos argumentos, pela saída de um script ou pelo id da sessão nunca
//   vira comando nem é expandido de novo. Por isso o `$ARGUMENTS` não se troca dentro do comando, e o id e a pasta
//   só entram no texto dele quando não têm nada que o shell leia; senão vão pelo ambiente.
// - Só roda o script da skill do pacote (`agents/skills/`) ou de pasta confiável (`agents/pi/confianca.ts`).
import { realpathSync } from "node:fs"
import { dirname, join, resolve } from "node:path"
import { fileURLToPath } from "node:url"
import { inside, readable, readText, realOr, repoOf } from "../../../comum/contexto.ts"
import { trusted } from "../../confianca.ts"

// Do caminho real deste arquivo: a extensão entra na config do pi por symlink.
export const PACOTE = join(dirname(realpathSync(fileURLToPath(import.meta.url))), "..", "..", "..", "skills")

export type Parse = (content: string) => { frontmatter: Record<string, unknown>; body: string }

/** Uma skill que o pi carregou: o nome e o `SKILL.md` dela. */
export type Achada = { nome: string; arquivo: string }

export type Skill = Achada & {
  corpo: string
  /** `disable-model-invocation`: só o `/nome` digitado a abre. */
  soDoDono: boolean
  /** `context: fork`: roda num subagente, sem a conversa. */
  separada: boolean
  /** O `model` e o `effort`, que só valem para o subagente. */
  modelo?: string
  esforco?: string
}

/** O `SKILL.md` lido; lança quando o `deny.json` o barra ou ele não se lê. */
export function ler(achada: Achada, home: string, parse: Parse): Skill {
  if (!readable(achada.arquivo, home)) throw new Error("o deny.json barra a leitura de " + achada.arquivo)
  const texto = readText(achada.arquivo)
  if (texto === undefined) throw new Error("não se lê " + achada.arquivo)
  const { frontmatter, body } = parse(texto)
  const campo = (nome: string) => (typeof frontmatter[nome] === "string" ? String(frontmatter[nome]) : undefined)
  return {
    ...achada,
    corpo: body.trim(),
    soDoDono: frontmatter["disable-model-invocation"] === true,
    separada: campo("context") === "fork",
    modelo: campo("model"),
    esforco: campo("effort"),
  }
}

/** Uma skill como o pi a lista no prompt de sistema. */
export type Listada = { name: string; description: string; disableModelInvocation?: boolean }

const escapa = (texto: string) => texto.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")

/** A seção de skills do prompt, no lugar da do pi, que manda abrir o `SKILL.md` com `read`; vazia sem skill. */
export function secaoDeSkills(skills: readonly Listada[]): string {
  const visiveis = skills.filter((skill) => !skill.disableModelInvocation)
  if (visiveis.length === 0) return ""
  return [
    "As skills abaixo trazem instruções para tarefas específicas. Quando o pedido casar com a descrição de uma, " +
      "carregue-a com a ferramenta `skill` (nome e argumentos) antes de agir. Não abra o `SKILL.md` com `read`: só a " +
      "ferramenta entrega o texto pronto.",
    "",
    "<available_skills>",
    ...visiveis.map(
      (skill) =>
        "  <skill>\n    <name>" + escapa(skill.name) + "</name>\n    <description>" + escapa(skill.description) +
        "</description>\n  </skill>",
    ),
    "</available_skills>",
  ].join("\n")
}

/** O nome como o modelo às vezes o escreve: `/nome` e `skill:nome` são `nome`. */
export function nomeDaSkill(escrito: string): string {
  return escrito.trim().replace(/^\//, "").replace(/^skill:/, "")
}

/** `/skill:nome pedido`, partido como o pi parte; `undefined` quando não é isso. */
export function comandoDeSkill(texto: string): { nome: string; args: string } | undefined {
  if (!texto.startsWith("/skill:")) return undefined
  const espaco = texto.indexOf(" ")
  return espaco === -1
    ? { nome: texto.slice(7), args: "" }
    : { nome: texto.slice(7, espaco), args: texto.slice(espaco + 1).trim() }
}

/**
 * O script desta skill pode rodar: ela é do pacote (a pasta e o arquivo, pelo caminho real, para um link não emprestar
 * a confiança do pacote aos arquivos de outra pasta) ou está em pasta confiável.
 */
export function rodaScript(arquivo: string, cwd: string, home: string): boolean {
  const pacote = realOr(PACOTE)
  if (inside(pacote, realOr(arquivo)) && inside(pacote, realOr(dirname(arquivo)))) return true
  return trusted(repoOf(dirname(resolve(arquivo)), cwd), home)
}

/** Roda uma linha de script e devolve o que entra no lugar dela: a saída, o erro ou o motivo da recusa. */
export type Rodar = (comando: string, env: Record<string, string>) => Promise<string>

const SCRIPT = /^[ \t]*!`([^`]+)`[ \t]*$/
// Como no CommonMark: crase depois da cerca de crases é código na linha, e quem fecha não leva texto.
const ABRE = /^\s*(```+(?=[^`]*$)|~~~+)/
const FECHA = /^\s*(```+|~~~+)\s*$/
const VARIAVEL = /\$ARGUMENTS|\$\{CLAUDE_(SESSION_ID|SKILL_DIR)\}/g
/** Sem nada que o shell leia como sintaxe: pode entrar no texto de um comando. */
const INERTE = /^[\p{L}\p{N}_@%+=:,./-]+$/u

export const SEM_CONFIANCA = "[script não rodou: a skill não é do pacote nem de pasta confiável]"

export type Pedido = {
  args: string
  /** O id da sessão. */
  sessao: string
  /** Sem ele, o script não roda. */
  rodar?: Rodar
}

/** O texto que o modelo recebe no lugar do `/nome`, na forma em que o pi entrega uma skill. */
export async function textoPronto(skill: Skill, pedido: Pedido): Promise<string> {
  const pasta = dirname(skill.arquivo)
  const valores: Record<string, string> = { CLAUDE_SESSION_ID: pedido.sessao, CLAUDE_SKILL_DIR: pasta }
  let usaArgs = false
  const noTexto = (linha: string) =>
    linha.replace(VARIAVEL, (achado, nome) => {
      if (achado !== "$ARGUMENTS") return valores["CLAUDE_" + nome]
      usaArgs = true
      return pedido.args
    })
  const noComando = (comando: string) =>
    comando.replace(VARIAVEL, (achado, nome) => {
      const valor = nome && valores["CLAUDE_" + nome]
      return valor && INERTE.test(valor) ? valor : achado
    })

  const linhas: string[] = []
  let cerca: string | undefined
  for (const linha of skill.corpo.split(/\r?\n/)) {
    const marca = linha.match(cerca ? FECHA : ABRE)?.[1]
    if (cerca) {
      if (marca && marca[0] === cerca[0] && marca.length >= cerca.length) cerca = undefined
    } else if (marca) cerca = marca
    else {
      const comando = linha.match(SCRIPT)?.[1]
      if (comando !== undefined) {
        linhas.push(pedido.rodar ? await pedido.rodar(noComando(comando), valores) : SEM_CONFIANCA)
        continue
      }
    }
    linhas.push(noTexto(linha))
  }
  const bloco =
    '<skill name="' + skill.nome + '" location="' + skill.arquivo + '">\n' +
    "References are relative to " + pasta + ".\n\n" + linhas.join("\n") + "\n</skill>"
  return !usaArgs && pedido.args ? bloco + "\n\n" + pedido.args : bloco
}
