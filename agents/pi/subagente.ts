// O que um `pi` que é subagente sabe de si, por variáveis de ambiente nossas que quem o lança põe
// (`extensions/subagentes/`). Lê quem precisa agir diferente num subagente. Não importa o pacote do pi: escreva só
// sintaxe que o Node apaga (sem enum nem parameter property) e importe com `.ts`.

/** O id da sessão principal: o que o subagente toca conta para as travas dela. */
export const ENV_PAI = "PI_SUBAGENTE_DE"
/** O nome do subagente na sessão principal. */
export const ENV_ID = "PI_SUBAGENTE_ID"
/** A sessão principal não tem tela: o que perguntaria é recusado. */
export const ENV_SEM_TELA = "PI_SUBAGENTE_SEM_TELA"

export type Subagente = { pai: string; id: string; semTela: boolean }

/** `undefined` na sessão principal. */
export function subagente(env: Record<string, string | undefined> = process.env): Subagente | undefined {
  const pai = env[ENV_PAI]
  return pai ? { pai, id: env[ENV_ID] ?? "", semTela: Boolean(env[ENV_SEM_TELA]) } : undefined
}
