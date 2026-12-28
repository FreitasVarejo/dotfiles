// Lógica do rodapé do plugin `claude-ui`: o uso da assinatura. A faixa das travas pendentes é de
// `agents/comum/pendentes.ts`, que o pi também usa.
// Não importa o pacote do OpenCode, para o teste de `agents/tests/` rodá-la no Node.
// Escreva só sintaxe que o Node apaga (sem enum nem parameter property) e importe com `.ts`.

type Orcamento = {
  coverage: "all" | "models"
  per: "set" | "model"
  limit: number
  spent: number
  models: { providerID: string; modelID: string; spent?: number }[]
}
type Modelo = { id: string; providerID: string; cost: { input: number }[] }
type Provedor = { id: string; integrationID?: string }

/**
 * O que a rota `/api/experimental/usage/limits` deixa para o modelo da sessão, ou nada: a rota é a do
 * OpenCode Console (limites do workspace), então só responde por modelo que ele serve (ou por modelo que um
 * orçamento nomeia). Mesma regra do `modelUsage` do OpenCode (packages/tui/src/util/usage-limits.ts).
 */
export function usoDaAssinatura(info: { budgets: Orcamento[] } | null | undefined, model: Modelo | undefined, provider: Provedor | undefined): { texto: string; esgotado: boolean } | undefined {
  if (!info || !model) return undefined
  if (model.cost.length > 0 && model.cost.every((c) => c.input === 0)) return undefined
  const servido = provider?.integrationID === "opencode" && provider.id !== "opencode-go"
  const sobras = info.budgets
    .flatMap((b) => {
      if (b.coverage === "all") return servido ? [Math.max(0, b.limit - b.spent)] : []
      const entry = b.models.find((m) => m.providerID === model.providerID && m.modelID === model.id)
      if (!entry) return []
      return [Math.max(0, b.limit - (b.per === "model" ? (entry.spent ?? 0) : b.spent))]
    })
    .sort((a, b) => a - b)
  if (sobras.length === 0) return undefined
  const left = sobras[0]!
  const valor = left > 0 && left < 0.01 ? "<$0.01" : "$" + (Number.isInteger(left) ? String(left) : left.toFixed(2))
  return { texto: `${valor} left`, esgotado: left <= 0 }
}
