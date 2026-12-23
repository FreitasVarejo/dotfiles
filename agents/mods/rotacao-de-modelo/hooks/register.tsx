// alt+m, no prompt, gira o modelo da sessão principal numa rotação fixa.
//
// A posição 0 não reescreve nada: o modelo é o da sessão (o `settings.json` abre o chat
// em `opus` + `effortLevel: high`, e um `/model` do dono vale). As outras reescrevem o
// `turn.step` da sessão principal; nada vai para o settings, a posição é do `$.state`
// (some com a sessão, sobrevive a reload). `/model` e a status line seguem dizendo o
// modelo da sessão enquanto o mod reescreve, por isso o status mostra o modelo real.

import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

// A rotação: o dono muda aqui. `model: null` deixa passar o modelo da sessão.
const ROTACAO: readonly { nome: string; model: string | null }[] = [
  { nome: 'opus', model: null },
  { nome: 'sonnet', model: 'claude-sonnet-5-6' },
  { nome: 'haiku', model: 'claude-haiku-5-5' },
]
const EFFORT = 'high'

const posicao = atom({ plugin: 'rotacao-de-modelo', key: 'posicao' } as const, 0)

// Um valor fora da rotação (a lista encurtou num reload) volta a 0.
async function atual($: EngineInterface) {
  const n = await read($, posicao)
  return Number.isInteger(n) && n >= 0 && n < ROTACAO.length ? n : 0
}

function mostrar($: EngineInterface, n: number) {
  const { nome, model } = ROTACAO[n]!
  $.ui.status(model === null ? undefined : `⟳ ${nome}`)
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const r = await next(e)
    mostrar($, await atual($))
    return r
  })

  on('ui.key', { component: 'Prompt', key: 'm', meta: true }, async ($, _e) => {
    const n = await update($, posicao, p => {
      const de = Number.isInteger(p) && p >= 0 && p < ROTACAO.length ? p : 0
      return (de + 1) % ROTACAO.length
    })
    const { nome, model } = ROTACAO[n]!
    mostrar($, n)
    $.ui.toast(model === null ? `modelo: ${nome} (o da sessão)` : `modelo: ${nome} ${EFFORT}`)
    return {}
  })

  on('turn.step', async function* ($, e, next) {
    if (e.agentId !== undefined) return yield* next(e)
    const { model } = ROTACAO[await atual($)]!
    if (model === null) return yield* next(e)
    return yield* next({ ...e, model, effort: EFFORT })
  })
}
