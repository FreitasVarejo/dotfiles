// O que um `pi` que é subagente sabe de si, por variáveis de ambiente nossas que quem o lança põe
// (`extensions/subagentes/`). Lê quem precisa agir diferente num subagente. Não importa o pacote do pi: escreva só
// sintaxe que o Node apaga (sem enum nem parameter property) e importe com `.ts`.

/** O id da sessão principal: o que o subagente toca conta para as travas dela. */
export const ENV_PAI = "PI_SUBAGENTE_DE"
/** O nome do subagente na sessão principal. */
export const ENV_ID = "PI_SUBAGENTE_ID"
/** A sessão principal não tem tela: o que perguntaria é recusado. */
export const ENV_SEM_TELA = "PI_SUBAGENTE_SEM_TELA"
/** Os hooks do frontmatter do agente, em JSON: `{"raiz": <pasta do projeto>, "hooks": {...}}`. */
export const ENV_HOOKS = "PI_SUBAGENTE_HOOKS"
/** "1": lançado no modo plano (`extensions/plano/`), e só lê até o fim. */
export const ENV_PLANO = "PI_SUBAGENTE_PLANO"
/** Um arquivo que existe enquanto a sessão principal está no modo plano. */
export const ENV_SINAL_DO_PLANO = "PI_SUBAGENTE_PLANO_SINAL"

export type Hooks = { raiz: string; hooks: Record<string, unknown> }
export type Subagente = { pai: string; id: string; semTela: boolean; hooks?: Hooks }

/** `undefined` na sessão principal. */
export function subagente(env: Record<string, string | undefined> = process.env): Subagente | undefined {
  const pai = env[ENV_PAI]
  if (!pai) return undefined
  // Quem escreve a variável é a sessão principal: o que não se lê lança, e a extensão que dependia dela não entra.
  const hooks = env[ENV_HOOKS] ? (JSON.parse(env[ENV_HOOKS]) as Hooks) : undefined
  return { pai, id: env[ENV_ID] ?? "", semTela: Boolean(env[ENV_SEM_TELA]), hooks }
}
