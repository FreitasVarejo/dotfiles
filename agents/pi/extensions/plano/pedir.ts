// O que o modo plano responde às outras extensões: se um comando que elas vão rodar é recusado, e o ambiente que um
// subagente leva. O `index.ts` ao lado publica num símbolo global, que vale entre as cópias dos módulos que cada
// extensão carrega. Sem a extensão `plano` não há modo plano: nada se recusa e nada se acrescenta.
// Não importa o pacote do pi: escreva só sintaxe que o Node apaga (sem enum nem parameter property).

const CHAVE = Symbol.for("dotfiles:plano")

export type Plano = {
  /** O motivo da recusa; `undefined` fora do modo plano e no que ele deixa passar. */
  recusa: (ferramenta: string, entrada: Record<string, unknown>, cwd: string, sinal?: AbortSignal) => Promise<string | undefined>
  /** As variáveis de quem vai ser lançado como subagente agora. */
  ambiente: () => Record<string, string>
}

type Registro = { [CHAVE]?: Plano }

export function publica(plano: Plano): void {
  ;(globalThis as Registro)[CHAVE] = plano
}

export async function recusaDoPlano(
  ferramenta: string,
  entrada: Record<string, unknown>,
  cwd: string,
  sinal?: AbortSignal,
): Promise<string | undefined> {
  return (globalThis as Registro)[CHAVE]?.recusa(ferramenta, entrada, cwd, sinal)
}

export function ambienteDoPlano(): Record<string, string> {
  return (globalThis as Registro)[CHAVE]?.ambiente() ?? {}
}
