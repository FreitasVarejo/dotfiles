// No prompt, shift+→ e alt+m giram o modelo da sessão principal para a frente numa rotação
// fixa, e shift+← gira para trás.
//
// A posição 0 não reescreve nada: o modelo é o da sessão (o `settings.json` abre o chat
// em `opus` + `effortLevel: high`, e um `/model` do dono vale). As outras reescrevem só o
// `model` do `turn.step` da sessão principal: o nível de pensamento é o da sessão em
// qualquer posição. Nada vai para o settings, a posição é do `$.state` (some com a sessão,
// sobrevive a reload). `/model` e a status line seguem dizendo o modelo da sessão enquanto
// o mod reescreve, por isso o status mostra o modelo real.

import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

// A rotação: o dono muda aqui. `model: null` deixa passar o modelo da sessão.
const ROTACAO: readonly { nome: string; model: string | null }[] = [
  { nome: 'opus', model: null },
  { nome: 'sonnet', model: 'claude-sonnet-5-6' },
  { nome: 'haiku', model: 'claude-haiku-5-5' },
]

const posicao = atom({ plugin: 'rotacao-de-modelo', key: 'posicao' } as const, 0)

// Um valor fora da rotação (a lista encurtou num reload) volta a 0.
function dentro(n: number) {
  return Number.isInteger(n) && n >= 0 && n < ROTACAO.length ? n : 0
}

async function atual($: EngineInterface) {
  return dentro(await read($, posicao))
}

function mostrar($: EngineInterface, n: number) {
  const { nome, model } = ROTACAO[n]!
  $.ui.status(model === null ? undefined : `⟳ ${nome}`)
}

// `passo` 1 avança e -1 volta. Somar o tamanho antes do módulo evita a posição negativa.
async function girar($: EngineInterface, passo: 1 | -1): Promise<Record<string, never>> {
  const n = await update($, posicao, p => (dentro(p) + passo + ROTACAO.length) % ROTACAO.length)
  const { nome, model } = ROTACAO[n]!
  mostrar($, n)
  $.ui.toast(model === null ? `modelo: ${nome} (o da sessão)` : `modelo: ${nome}`)
  return {}
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const r = await next(e)
    mostrar($, await atual($))
    return r
  })

  // A tecla sem shift não casa: o evento só traz o modificador que está apertado.
  on('ui.key', { component: 'Prompt', key: 'right', shift: true }, ($, _e) => girar($, 1))
  on('ui.key', { component: 'Prompt', key: 'left', shift: true }, ($, _e) => girar($, -1))
  on('ui.key', { component: 'Prompt', key: 'm', meta: true }, ($, _e) => girar($, 1))

  on('turn.step', async function* ($, e, next) {
    if (e.agentId !== undefined) return yield* next(e)
    const { model } = ROTACAO[await atual($)]!
    if (model === null) return yield* next(e)
    return yield* next({ ...e, model })
  })
}
