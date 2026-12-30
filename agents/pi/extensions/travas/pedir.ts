// O que outra extensão pede às travas: rodar um comando de shell pelo mesmo caminho de um `bash` do modelo (o que
// barra, o que pergunta, as travas e os hooks do projeto), e avisar que um `bash` em segundo plano acabou. O pedido
// vai pelo barramento de eventos do pi (`pi.events`), porque cada extensão carrega a própria cópia dos módulos; quem
// atende é o `index.ts` ao lado. Não importa o pacote do pi: escreva só sintaxe que o Node apaga (sem enum nem
// parameter property) e importe com `.ts`.

export const EVENTO = "travas:bash"
export const FIM = "travas:segundo-plano"

export type PedidoDeBash<Contexto> = {
  ctx: Contexto
  comando: string
  /** Quem pede, para o diálogo de aprovação. */
  quem: string
  /** O que se soma ao ambiente do comando. */
  env?: Record<string, string>
  sinal?: AbortSignal
}

/** `texto` é a saída, o erro ou o motivo da recusa. */
export type Saida = { texto: string; erro: boolean }

export type Envelope<Contexto> = { pedido: PedidoDeBash<Contexto>; responde: (saida: Promise<Saida>) => void }

export type Fim = { chamada: string; responde: (feito: Promise<void>) => void }

type Barramento = { events: { emit: (canal: string, dados: unknown) => void } }

/**
 * O comando que a chamada `chamada` deixou em segundo plano acabou: as travas assentam a foto tirada antes dele. Sem
 * a extensão `travas`, não há o que assentar.
 */
export function assentarSegundoPlano(pi: Barramento, chamada: string): Promise<void> {
  let resposta: Promise<void> | undefined
  pi.events.emit(FIM, { chamada, responde: (feito) => (resposta = feito) } satisfies Fim)
  return resposta ?? Promise.resolve()
}

/** Rejeita quando a extensão `travas` não está carregada: sem ela, o comando não roda. */
export function rodarPelasTravas<Contexto>(pi: Barramento, pedido: PedidoDeBash<Contexto>): Promise<Saida> {
  let resposta: Promise<Saida> | undefined
  // O barramento entrega na hora: quem atende responde antes de `emit` voltar.
  pi.events.emit(EVENTO, { pedido, responde: (saida) => (resposta = saida) } satisfies Envelope<Contexto>)
  return resposta ?? Promise.reject(new Error("a extensão travas não está carregada nesta sessão"))
}
