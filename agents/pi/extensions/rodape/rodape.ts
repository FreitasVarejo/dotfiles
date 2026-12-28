// O rodapé do pi: o que vai ao `claude-statusline` e o que a extensão põe depois dele. Sem importar o pacote do
// pi, para o teste de `agents/tests/` carregar este arquivo no Node: escreva só sintaxe que o Node apaga (sem enum
// nem parameter property).
import { custoDaSessao, type Entry } from "../apelidos/apelidos.ts"

type Modelo = { id: string; name?: string; contextWindow?: number; reasoning?: boolean }
type Contexto = { tokens: number | null; contextWindow: number; percent: number | null }

export type Sessao = {
  modelo: Modelo | undefined
  contexto: Contexto | undefined
  /** As entradas do ramo atual, da mais antiga para a mais nova. */
  ramo: readonly Entry[]
}

/**
 * O JSON que o Claude Code manda ao status line, só no que o script lê. Sem `rate_limits`, ele omite os limites da
 * assinatura e não registra uso nenhum.
 */
export function entradaDoStatusline({ modelo, contexto, ramo }: Sessao): string {
  const ultima = [...ramo].reverse().find((e) => e.type === "message" && e.message?.role === "assistant" && e.message.usage)
  const uso = ultima?.message?.usage
  return JSON.stringify({
    model: { id: modelo?.id, display_name: modelo?.name ?? modelo?.id },
    context_window: {
      used_percentage: contexto?.percent ?? null,
      total_input_tokens: contexto?.tokens ?? null,
      context_window_size: contexto?.contextWindow ?? modelo?.contextWindow ?? null,
      current_usage: uso ?? null,
      total_output_tokens: uso?.output ?? null,
    },
  })
}

/** O que o script não sabe: o custo da sessão e, num modelo que pensa, o nível de pensamento. */
export function complemento(entradas: readonly Entry[], modelo: Modelo | undefined, nivel: string): string {
  const custo = custoDaSessao(entradas).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  return " · US$ " + custo + (modelo?.reasoning ? " · " + nivel : "")
}

/** A linha de baixo: o modo do vim e, depois, o status das outras extensões. */
export function linhaDosStatus(status: ReadonlyMap<string, string>): string {
  const modo = status.get("vim-modo")
  const outros = [...status].filter(([chave]) => chave !== "vim-modo").sort().map(([, texto]) => texto)
  // Uma quebra de linha no status de uma extensão desmontaria a tela: a mesma limpeza do rodapé padrão do pi.
  return [modo, ...outros].map((texto) => texto?.replace(/[\r\n\t]/g, " ").replace(/ +/g, " ").trim()).filter(Boolean).join("  ")
}
