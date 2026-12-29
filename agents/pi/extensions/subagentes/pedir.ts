// Como outra extensão lança um subagente por código. O pedido vai pelo barramento de eventos do pi (`pi.events`),
// porque cada extensão carrega a própria cópia dos módulos; quem atende é o `index.ts` ao lado. Não importa o pacote
// do pi: escreva só sintaxe que o Node apaga (sem enum nem parameter property) e importe com `.ts`.
//
//     const { texto, erro } = await lancarSubagente(pi, { ctx, tarefa, descricao })
import type { Resultado } from "./lancador.ts"

export const EVENTO = "subagentes:lancar"

export type PedidoDeSubagente<Contexto> = {
  /** O contexto do evento ou do comando em que se pede: é nele que a aprovação pergunta. */
  ctx: Contexto
  /** O nome de um agente; sem ele, um `pi` com as ferramentas e o modelo da sessão. */
  agente?: string
  tarefa: string
  /** A tarefa em poucas palavras, para o painel. */
  descricao: string
  /** Como no frontmatter de um agente: apelido (`opus`), `provider/id` ou `inherit`. Vale sobre o do agente. */
  modelo?: string
  esforco?: string
  /** Para o subagente quando aborta. */
  sinal?: AbortSignal
  /** Quem espera não tem `sinal` (um comando digitado): o Esc na tela para o subagente. */
  esc?: boolean
}

export type Envelope<Contexto> = { pedido: PedidoDeSubagente<Contexto>; responde: (resultado: Promise<Resultado>) => void }

type Barramento = { events: { emit: (canal: string, dados: unknown) => void } }

/** Resolve com o relatório quando o subagente termina; rejeita se ele não puder ser lançado. */
export function lancarSubagente<Contexto>(pi: Barramento, pedido: PedidoDeSubagente<Contexto>): Promise<Resultado> {
  let resposta: Promise<Resultado> | undefined
  // O barramento entrega na hora: quem atende responde antes de `emit` voltar.
  pi.events.emit(EVENTO, { pedido, responde: (resultado) => (resposta = resultado) } satisfies Envelope<Contexto>)
  return resposta ?? Promise.reject(new Error("a extensão subagentes não está carregada nesta sessão"))
}
