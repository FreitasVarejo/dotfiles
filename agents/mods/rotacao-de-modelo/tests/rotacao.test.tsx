import { expect, test } from 'claude-code/testing'
import type { Engine } from 'claude-code/testing'
import type { EngineInterface, On, TurnStepInput } from 'claude-code'

import { register } from '../hooks/register'

const PROMPT = { component: 'Prompt', requestId: 'site:prompt' } as const
const SHIFT_DIREITA = { ...PROMPT, key: 'right', shift: true } as const
const SHIFT_ESQUERDA = { ...PROMPT, key: 'left', shift: true } as const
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

  // Chama o hook cujo matcher nomeia a tecla apertada.
  const apertar = (tecla: { key: string }) => {
    const { hook } = keyHooks.find(k => (k.matcher as { key: string }).key === tecla.key)!
    return hook($key, tecla, undefined as never)
  }

  return {
    status,
    toasts,
    steps,
    posicionar: (n: unknown) => void (store.value = n),
    avancar: () => apertar(SHIFT_DIREITA),
    voltar: () => apertar(SHIFT_ESQUERDA),
  }
}

async function step($: Engine, extra: Partial<TurnStepInput> = {}) {
  for await (const _ of $.turn.step({ ...STEP, ...extra })) {
    // drena o stream
  }
}

// Aperta a tecla `vezes` vezes e devolve o modelo que cada turno seguinte mandou.
async function girando($: Engine, e: ReturnType<typeof engine>, tecla: () => Promise<unknown>, vezes: number) {
  const seen: string[] = []

  for (let i = 0; i < vezes; i++) {
    await tecla()
    await step($)
    seen.push(e.steps.at(-1)!.model)
  }

  return seen
}

test('shift+→ avança opus, sonnet, haiku e volta ao opus', async ($, on) => {
  const e = engine(on)

  const seen = await girando($, e, e.avancar, 4)

  expect(seen).toEqual(['claude-sonnet-5-6', 'claude-haiku-5-5', 'opus', 'claude-sonnet-5-6'])
  expect(e.toasts).toEqual([
    'modelo: sonnet',
    'modelo: haiku',
    'modelo: opus (o da sessão)',
    'modelo: sonnet',
  ])
})

test('shift+← volta opus, haiku, sonnet e volta ao opus', async ($, on) => {
  const e = engine(on)

  const seen = await girando($, e, e.voltar, 4)

  expect(seen).toEqual(['claude-haiku-5-5', 'claude-sonnet-5-6', 'opus', 'claude-haiku-5-5'])
  expect(e.status).toEqual(['⟳ haiku', '⟳ sonnet', undefined, '⟳ haiku'])
  expect(e.toasts).toEqual([
    'modelo: haiku',
    'modelo: sonnet',
    'modelo: opus (o da sessão)',
    'modelo: haiku',
  ])
})

test('as duas teclas andam na mesma posição', async ($, on) => {
  const e = engine(on)

  await e.avancar()
  await e.avancar()
  await e.voltar()
  await step($)

  expect(e.status).toEqual(['⟳ sonnet', '⟳ haiku', '⟳ sonnet'])
  expect(e.steps.at(-1)!.model).toBe('claude-sonnet-5-6')
})

test('um valor fora da rotação volta a 0 antes de girar', async ($, on) => {
  const e = engine(on)

  e.posicionar(7)
  await e.avancar()
  e.posicionar(-1)
  await e.voltar()

  expect(e.status).toEqual(['⟳ sonnet', '⟳ haiku'])
})

test('o status mostra o modelo real fora da posição 0 e some nela', async ($, on) => {
  const e = engine(on)

  for (let i = 0; i < 3; i++) await e.avancar()

  expect(e.status).toEqual(['⟳ sonnet', '⟳ haiku', undefined])
})

test('na posição 0 o turn.step passa intacto', async ($, on) => {
  const e = engine(on)

  await step($, { model: 'fable', effort: 'max' })

  expect(e.steps).toEqual([{ model: 'fable', effort: 'max', agentId: undefined }])
})

test('na posição 1 reescreve só o modelo e mantém o nível da sessão', async ($, on) => {
  const e = engine(on)

  await e.avancar()
  await step($, { effort: 'low' })
  await step($, { effort: 'max' })
  await step($, { effort: undefined })

  expect(e.steps).toEqual([
    { model: 'claude-sonnet-5-6', effort: 'low', agentId: undefined },
    { model: 'claude-sonnet-5-6', effort: 'max', agentId: undefined },
    { model: 'claude-sonnet-5-6', effort: undefined, agentId: undefined },
  ])
})

test('na posição 2 reescreve só o modelo e mantém o nível da sessão', async ($, on) => {
  const e = engine(on)

  await e.voltar()
  await step($, { effort: 'low' })
  await step($, { effort: undefined })

  expect(e.steps).toEqual([
    { model: 'claude-haiku-5-5', effort: 'low', agentId: undefined },
    { model: 'claude-haiku-5-5', effort: undefined, agentId: undefined },
  ])
})

test('subagente não é reescrito', async ($, on) => {
  const e = engine(on)

  await e.avancar()
  await step($, { agentId: 'a1' })

  expect(e.steps).toEqual([{ model: 'opus', effort: 'high', agentId: 'a1' }])
})

test('o session.start reaplica o status da posição', async ($, on) => {
  const e = engine(on)
  on('session.start', (_, ev) => ({ cwd: ev.cwd }))

  await $.session.start(START)
  expect(e.status).toEqual([undefined])

  await e.avancar()
  await $.session.start(START)
  expect(e.status).toEqual([undefined, '⟳ sonnet', '⟳ sonnet'])
})

test('os hooks escutam só shift+→ e shift+← no prompt e tomam a tecla', async ($, on) => {
  const e = engine(on)

  expect(keyHooks.map(k => k.matcher)).toEqual([
    { component: 'Prompt', key: 'right', shift: true },
    { component: 'Prompt', key: 'left', shift: true },
  ])
  expect(await e.avancar()).toEqual({})
  expect(await e.voltar()).toEqual({})
})

// Desenha o rodapé como o engine: o hook do teste mostra o `text` que chegou até ele.
async function rodape($: Engine, on: On, text: string | null) {
  on('ui.render', { component: 'StatusLine' }, (engine$, e) => {
    const { Text } = engine$.ui.resolve(e)
    return <Text>{e.props.text ?? '(vazio)'}</Text>
  })
  const ui = await $.ui.mount({
    plugin: 'claude-code',
    component: 'StatusLine',
    requestId: 'site:status-line',
    surface: 'terminal',
    props: { text, isManaged: false, isWorking: false, maxRows: 1, columns: 120 },
  })
  const visto = (await ui.find({ type: 'Text' }))?.text
  await ui.unmount()
  return visto
}

const LINHA = 'Opus 5.6 · ctx 43.9k/1M 15% · 5h 8%'

test('o rodapé diz o sonnet na posição 1 e mantém o resto da linha', async ($, on) => {
  engine(on).posicionar(1)
  expect(await rodape($, on, LINHA)).toBe('Sonnet 5.6 · ctx 43.9k/1M 15% · 5h 8%')
})

test('o rodapé diz o haiku na posição 2', async ($, on) => {
  engine(on).posicionar(2)
  expect(await rodape($, on, LINHA)).toBe('Haiku 5.5 · ctx 43.9k/1M 15% · 5h 8%')
})

test('na posição 0 o rodapé passa intacto', async ($, on) => {
  engine(on)
  expect(await rodape($, on, LINHA)).toBe(LINHA)
})

test('o aviso do script no rodapé passa intacto', async ($, on) => {
  engine(on).posicionar(1)
  expect(await rodape($, on, 'statusline: falta jq')).toBe('statusline: falta jq')
})

test('rodapé sem texto continua sem texto', async ($, on) => {
  engine(on).posicionar(1)
  expect(await rodape($, on, null)).toBe('(vazio)')
})
