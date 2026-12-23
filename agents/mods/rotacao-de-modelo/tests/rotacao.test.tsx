import { expect, test } from 'claude-code/testing'
import type { Engine } from 'claude-code/testing'
import type { EngineInterface, On, TurnStepInput } from 'claude-code'

import { register } from '../hooks/register'

const ALT_M = { component: 'Prompt', requestId: 'site:prompt', key: 'm', meta: true } as const
const STEP = { turnId: 't1', index: 0, model: 'opus', effort: 'high', messageCount: 3 } as const
const START = { cwd: '/', surface: 'terminal', isInteractive: true } as const

// O kit de teste desta versão não levanta `ui.key` (`$.ui` não tem `key`) e o `$` de um
// hook do teste não toca `$.state`. Então o teste captura o hook que o mod registra e o
// chama com um `$` próprio, de estado e de `ui` em memória; o `turn.step` e o
// `session.start`, esses sim levantados pelo kit, leem o mesmo estado pelos hooks
// `state.get` e `state.set` que o teste põe por baixo.
type KeyHook = ($: EngineInterface, e: object, next: never) => Promise<unknown>
const keyHooks: { matcher: object; hook: KeyHook }[] = []
register(((event: string, matcher: object, hook: KeyHook) => {
  if (event === 'ui.key') keyHooks.push({ matcher, hook })
}) as unknown as On, {} as never)

// O que está sob o mod: o estado em memória e o que o mod mostra e manda ao modelo.
function engine(on: On) {
  const store = { value: undefined as unknown, version: 0 }
  const status: (string | undefined)[] = []
  const toasts: string[] = []
  const steps: { model: string; effort?: unknown; agentId?: string }[] = []

  on('state.get', () => ({ value: { value: store.value, version: store.version } }))
  on('state.set', (_, e) => {
    store.value = e.value
    store.version += 1
    return { value: { isSet: true as const, version: store.version } }
  })
  on('ui.status', (_, e) => {
    status.push(e.text)
    return { value: undefined }
  })
  on('ui.toast', (_, e) => {
    toasts.push(e.text)
    return { value: undefined }
  })
  on('turn.step', async function* (_, e) {
    steps.push({ model: e.model, effort: e.effort, agentId: e.agentId })
    return { turnId: e.turnId, index: e.index, answer: '', toolUses: [], stopReason: 'end_turn', usage: null }
  })

  // O `$` do hook de tecla: o que ele chama (`state`, `ui.status`, `ui.toast`) cai nos
  // mesmos registros que o resto do engine acima.
  const $key = {
    state: {
      get: async () => ({ value: store.value, version: store.version }),
      set: async (_ref: unknown, value: unknown) => {
        store.value = value
        store.version += 1
        return { isSet: true as const, version: store.version }
      },
    },
    ui: {
      status: (text: string | undefined) => void status.push(text),
      toast: (text: string) => void toasts.push(text),
    },
  } as unknown as EngineInterface

  return {
    status,
    toasts,
    steps,
    altM: () => keyHooks[0]!.hook($key, ALT_M, undefined as never),
  }
}

async function step($: Engine, extra: Partial<TurnStepInput> = {}) {
  for await (const _ of $.turn.step({ ...STEP, ...extra })) {
    // drena o stream
  }
}

test('alt+m avança 0, 1, 2 e volta a 0', async ($, on) => {
  const e = engine(on)
  const seen: string[] = []

  for (let i = 0; i < 4; i++) {
    await e.altM()
    await step($)
    seen.push(e.steps.at(-1)!.model)
  }

  expect(seen).toEqual(['claude-sonnet-5-6', 'claude-haiku-5-5', 'opus', 'claude-sonnet-5-6'])
  expect(e.toasts).toEqual([
    'modelo: sonnet high',
    'modelo: haiku high',
    'modelo: opus (o da sessão)',
    'modelo: sonnet high',
  ])
})

test('o status mostra o modelo real fora da posição 0 e some nela', async ($, on) => {
  const e = engine(on)

  for (let i = 0; i < 3; i++) await e.altM()

  expect(e.status).toEqual(['⟳ sonnet', '⟳ haiku', undefined])
})

test('na posição 0 o turn.step passa intacto', async ($, on) => {
  const e = engine(on)

  await step($, { model: 'fable', effort: 'max' })

  expect(e.steps).toEqual([{ model: 'fable', effort: 'max', agentId: undefined }])
})

test('na posição 1 reescreve para sonnet high', async ($, on) => {
  const e = engine(on)

  await e.altM()
  await step($, { effort: 'low' })

  expect(e.steps).toEqual([{ model: 'claude-sonnet-5-6', effort: 'high', agentId: undefined }])
})

test('subagente não é reescrito', async ($, on) => {
  const e = engine(on)

  await e.altM()
  await step($, { agentId: 'a1' })

  expect(e.steps).toEqual([{ model: 'opus', effort: 'high', agentId: 'a1' }])
})

test('o session.start reaplica o status da posição', async ($, on) => {
  const e = engine(on)
  on('session.start', (_, ev) => ({ cwd: ev.cwd }))

  await $.session.start(START)
  expect(e.status).toEqual([undefined])

  await e.altM()
  await $.session.start(START)
  expect(e.status).toEqual([undefined, '⟳ sonnet', '⟳ sonnet'])
})

test('o hook escuta só alt+m no prompt e toma a tecla', async ($, on) => {
  const e = engine(on)

  expect(keyHooks.length).toBe(1)
  expect(keyHooks[0]!.matcher).toEqual({ component: 'Prompt', key: 'm', meta: true })
  expect(await e.altM()).toEqual({})
})
