// Lógica da linha da hora do plugin `claude-ui`: a hora em que a última resposta do agente terminou.
// Não importa o pacote do OpenCode, para o teste de `agents/tests/` rodá-la no Node.
// Escreva só sintaxe que o Node apaga (sem enum nem parameter property) e importe com `.ts`.

/** O que se lê de uma mensagem da sessão (`SessionMessageInfo` do OpenCode): só o tipo e o fim, em ms de época. */
export type Mensagem = { type: string; time?: { completed?: number } }

/** A mensagem do agente mais recente que terminou: a que ainda corre (sem `time.completed`) não conta. */
export function ultimaConcluida<M extends Mensagem>(mensagens: readonly M[]): M | undefined {
  for (let i = mensagens.length - 1; i >= 0; i--) {
    const m = mensagens[i]!
    if (m.type === "assistant" && typeof m.time?.completed === "number") return m
  }
  return undefined
}

/** `14:32`, na hora local. */
export function horaDoFim(ms: number): string {
  const d = new Date(ms)
  const dois = (n: number) => String(n).padStart(2, "0")
  return `${dois(d.getHours())}:${dois(d.getMinutes())}`
}

/**
 * A linha acima do prompt, ou nada. Enquanto o agente responde não há linha: a hora da resposta anterior ficaria
 * ao lado de uma resposta nova que ainda não terminou, e cada passo concluído do turno a trocaria. Sem resposta
 * concluída na sessão (sessão nova) também não há linha.
 */
export function linhaDaResposta(mensagens: readonly Mensagem[], rodando: boolean): string | undefined {
  if (rodando) return undefined
  const ultima = ultimaConcluida(mensagens)
  return ultima ? `respondeu às ${horaDoFim(ultima.time!.completed!)}` : undefined
}
