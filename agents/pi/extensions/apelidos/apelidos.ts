// Os apelidos do pi: a lógica, sem importar o pacote do pi, para o teste de `agents/tests/` carregar este arquivo
// no Node: escreva só sintaxe que o Node apaga (sem enum nem parameter property).

/** Um comando como `pi.getCommands()` o devolve. */
export type Command = { name: string; source: string }

/**
 * `/nome args` de uma skill vira `/skill:nome args`, que é como o pi a chama. Devolve `undefined` quando o texto
 * fica como veio: não é `/nome` de skill, ou há um comando de verdade com esse nome.
 */
export function skillAlias(text: string, commands: readonly Command[]): string | undefined {
  const match = /^\/([a-z0-9-]+)(\s[\s\S]*)?$/.exec(text)
  if (!match) return undefined
  const [, name, rest = ""] = match
  if (commands.some((command) => command.name === name)) return undefined
  if (!commands.some((command) => command.source === "skill" && command.name === "skill:" + name)) return undefined
  // O pi separa o nome dos argumentos no primeiro espaço: com quebra de linha ali, ele não acharia a skill.
  const args = rest.trim()
  return args ? "/skill:" + name + " " + args : "/skill:" + name
}

type Usage = { input: number; output: number; cacheRead: number; cacheWrite: number; cost: { total: number } }

/** Uma entrada da sessão, só no que a soma de uso lê. */
export type Entry = {
  type: string
  usage?: Usage
  provider?: string
  model?: string
  message?: { role: string; usage?: Usage; provider?: string; model?: string; responseModel?: string }
}

const number = (value: number) => value.toLocaleString("pt-BR")
const dollars = (value: number) => "US$ " + value.toLocaleString("pt-BR", { minimumFractionDigits: 4, maximumFractionDigits: 4 })

/** O modelo (ou o balde) e o uso de uma entrada, contando o que o `/session` do pi conta. */
function spent(entry: Entry): [string, Usage] | undefined {
  const message = entry.type === "message" ? entry.message : undefined
  if (message?.role === "assistant" && message.usage) {
    return [message.provider + "/" + (message.responseModel ?? message.model), message.usage]
  }
  if (message?.role === "toolResult" && message.usage) return ["ferramentas e resumos", message.usage]
  if (entry.type === "usage" && entry.usage) return [entry.provider + "/" + entry.model, entry.usage]
  if ((entry.type === "compaction" || entry.type === "branch_summary") && entry.usage) {
    return ["ferramentas e resumos", entry.usage]
  }
  return undefined
}

/** O custo da sessão em dólares, o mesmo total do `/usage`; a extensão `rodape` o mostra. */
export function custoDaSessao(entries: readonly Entry[]): number {
  return entries.reduce((total, entry) => total + (spent(entry)?.[1].cost.total ?? 0), 0)
}

/** O texto do `/usage`: tokens e custo da sessão, por modelo. */
export function usageReport(entries: readonly Entry[]): string {
  const total = { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, cost: 0 }
  const models = new Map<string, typeof total>()
  for (const entry of entries) {
    const found = spent(entry)
    if (!found) continue
    const [key, usage] = found
    const model = models.get(key) ?? { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, cost: 0 }
    models.set(key, model)
    for (const sum of [total, model]) {
      sum.input += usage.input
      sum.output += usage.output
      sum.cacheRead += usage.cacheRead
      sum.cacheWrite += usage.cacheWrite
      sum.cost += usage.cost.total
    }
  }
  if (models.size === 0) return "Uso desta sessão: nenhuma chamada a modelo ainda."
  const tokens = (sum: typeof total) =>
    "entrada " + number(sum.input) + ", saída " + number(sum.output) +
    ", cache lido " + number(sum.cacheRead) + ", cache gravado " + number(sum.cacheWrite)
  return [
    "Uso desta sessão: " + dollars(total.cost),
    "tokens: " + tokens(total),
    ...[...models].map(([key, sum]) => "  " + key + ": " + dollars(sum.cost) + "; " + tokens(sum)),
  ].join("\n")
}

/** O texto do `/context`, a partir de `ctx.getContextUsage()`. */
export function contextReport(usage: { tokens: number | null; contextWindow: number } | undefined): string {
  if (!usage) return "Contexto: o pi não sabe a janela deste modelo."
  const window = number(usage.contextWindow)
  if (usage.tokens === null) return "Contexto: sem medida até a próxima resposta (janela de " + window + " tokens)."
  const percent = (usage.tokens / usage.contextWindow) * 100
  return (
    "Contexto: " + number(usage.tokens) + " de " + window + " tokens (" +
    percent.toLocaleString("pt-BR", { maximumFractionDigits: 1 }) + "%)."
  )
}
