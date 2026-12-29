// Como a extensão `travas` pede o texto pronto de um `/skill:nome` digitado, depois de o prompt passar pelos hooks
// dele. O pedido vai pelo barramento de eventos do pi (`pi.events`), e quem atende é o `index.ts` ao lado: é quem
// chama que fixa a ordem, e não a de carga das extensões. Não importa o pacote do pi: escreva só sintaxe que o Node
// apaga (sem enum nem parameter property) e importe com `.ts`.

export const EVENTO = "skills:expandir"

/** `texto` entra no lugar do que o dono digitou; sem ele, o comando já foi atendido e nada segue ao modelo. */
export type Expansao = { texto?: string }

export type Pedido<Contexto> = {
  ctx: Contexto
  digitado: string
  /** Digitado no meio de um turno: o texto entra na fila dele. */
  emTurno: boolean
}

export type Envelope<Contexto> = Pedido<Contexto> & { responde: (expansao: Promise<Expansao | undefined>) => void }

type Barramento = { events: { emit: (canal: string, dados: unknown) => void } }

/** `undefined` quando o texto não é de skill, ou a extensão `skill` não está carregada. */
export function expandirSkill<Contexto>(pi: Barramento, pedido: Pedido<Contexto>): Promise<Expansao | undefined> {
  let resposta: Promise<Expansao | undefined> | undefined
  // O barramento entrega na hora: quem atende responde antes de `emit` voltar.
  pi.events.emit(EVENTO, { ...pedido, responde: (expansao) => (resposta = expansao) } satisfies Envelope<Contexto>)
  return resposta ?? Promise.resolve(undefined)
}
