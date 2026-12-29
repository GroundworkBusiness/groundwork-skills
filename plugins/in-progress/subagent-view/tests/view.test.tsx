import { expect, test } from 'claude-code/testing'

import { elapsed, shortModel, tokens } from '../hooks/register'

const ROW = { plugin: 'subagent-view', component: 'AgentRow' } as const

function agent(type: string) {
  return {
    id: `agent-${type}`, type, description: `a ${type} run`, status: 'running', kind: 'local_agent',
    taskStatus: 'running', label: '', startTime: 0, cwd: '/', tokenCount: 0, tokenSamples: [],
    rowIds: [`agent-${type}`], isHidden: false,
  } as any
}

test('a built-in agent gets its fixed colour on every surface', async $ => {
  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ ...ROW, surface, props: agent('Explore') })
    expect((await ui.find({ type: 'Text', text: '●' }))?.props?.color).toBe('#39c5cf')
    await ui.unmount()
  }
})

test('an agent with no colour keeps the plain row', async $ => {
  const ui = await $.ui.mount({ ...ROW, surface: 'desktop', props: agent('other-plugin:planner') })
  expect(await ui.find({ type: 'Text', text: '●' })).toBeUndefined()
  await ui.unmount()
})

function agentFiles(on: any, files: Record<string, string>, reads: string[] = [], failFirst = false) {
  on('session.root', () => ({ value: '/repo' }))
  on('fs.read', ($: any, e: any) => {
    reads.push(e.path)
    if (failFirst && reads.length === 1) throw new Error('EIO')
    const text = files[e.path]
    if (text === undefined) throw new Error('ENOENT')
    return { value: text }
  })
}

test('an agent file is read from the project root, wherever the working folder is', async ($, on) => {
  const reads: string[] = []
  agentFiles(on, { '/repo/.claude/agents/builder.md': '---\nname: builder\ncolor: green\n---\nBody' }, reads)
  const ui = await $.ui.mount({ ...ROW, surface: 'desktop', props: agent('builder') })
  expect((await ui.find({ type: 'Text', text: '●' }))?.props?.color).toBe('#57ab5a')
  expect(reads).toEqual(['/repo/.claude/agents/builder.md'])
  await ui.unmount()
})

test('a failed read is tried again rather than kept', async ($, on) => {
  const reads: string[] = []
  agentFiles(on, { '/repo/.claude/agents/planner.md': '---\nname: planner\ncolor: purple\n---\nBody' }, reads, true)
  const first = await $.ui.mount({ ...ROW, surface: 'desktop', props: agent('planner') })
  expect(await first.find({ type: 'Text', text: '●' })).toBeUndefined()
  await first.unmount()
  const second = await $.ui.mount({ ...ROW, surface: 'desktop', props: agent('planner') })
  expect((await second.find({ type: 'Text', text: '●' }))?.props?.color).toBe('#b083f0')
  expect(reads.length).toBe(2)
  await second.unmount()
})

const BAND = {
  plugin: 'subagent-view',
  component: 'AbovePrompt',
  props: { hasSurvey: false, isCollapsed: false, isWorking: true, maxRows: 10 },
} as any

function band(a: Record<string, unknown>) {
  return { model: null, effort: null, minutes: 0, context: 0, window: null, total: 0, label: '', ...a }
}

function seed(on: any, running: Record<string, unknown>[], sandboxed: string[] = [], held: Record<string, unknown> = {}) {
  on('state.get', ($: any, e: any) => {
    const kept: Record<string, unknown> = { running: running.map(band), expanded: [], counts: {}, ...held }
    return { value: { value: e.plugin === 'subagent-sandbox' ? sandboxed : kept[e.key], version: 1 } }
  })
}

test('the band lists each running agent with its dot', async ($, on) => {
  seed(on, [
    { id: 'a1', type: 'reviewer', description: 'Review the change', colour: '#539bf5' },
    { id: 'a2', type: 'other-plugin:planner', description: 'Plan the work', colour: null },
  ])
  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ ...BAND, surface })
    expect((await ui.find({ type: 'Button', text: 'Review the change' }))?.text).toBe('Review the change')
    expect((await ui.find({ type: 'Text', text: '●' }))?.props?.color).toBe('#539bf5')
    expect((await ui.find({ type: 'Button', text: 'Plan the work' }))?.text).toBe('Plan the work')
    await ui.unmount()
  }
})

test('the band draws nothing of its own with no agent running', async ($, on) => {
  seed(on, [])
  on('ui.render', ($, e) => {
    const { Text } = $.ui.resolve(e)
    return <Text>engine</Text>
  })
  const ui = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await ui.find({ type: 'Text', text: '●' })).toBeUndefined()
  await ui.unmount()
})

test('the band marks an agent the sandbox mod runs offline with 🚫', async ($, on) => {
  seed(on, [
    { id: 'a1', type: 'builder', description: 'Build the page', colour: '#57ab5a' },
    { id: 'a2', type: 'other-plugin:planner', description: 'Plan the work', colour: null },
  ], ['a1'])
  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ ...BAND, surface })
    expect((await ui.findAll({ type: 'Text', text: '🚫' })).length).toBe(1)
    await ui.unmount()
  }
})

test('the band shows no 🚫 without a record from the sandbox mod', async ($, on) => {
  seed(on, [{ id: 'a1', type: 'builder', description: 'Build the page', colour: '#57ab5a' }])
  const ui = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect(await ui.find({ type: 'Text', text: '🚫' })).toBeUndefined()
  await ui.unmount()
})

test('without the sandbox mod, the rows are drawn from an unset record and carry no 🚫', async ($, on) => {
  on('state.get', ($: any, e: any, next: any) => {
    if (e.plugin === 'subagent-sandbox') return next(e)
    const kept: Record<string, unknown> = {
      running: [band({ id: 'a1', type: 'builder', description: 'Build the page', colour: '#57ab5a' })], expanded: [], counts: {},
    }
    return { value: { value: kept[e.key], version: 1 } }
  })
  const drawn = await $.ui.mount({ ...BAND, surface: 'desktop' })
  expect((await drawn.find({ type: 'Button', text: 'Build the page' }))?.text).toBe('Build the page')
  expect(await drawn.find({ type: 'Text', text: '🚫' })).toBeUndefined()
  await drawn.unmount()
  const row = await $.ui.mount({ ...ROW, surface: 'desktop', props: agent('Explore') })
  expect((await row.find({ type: 'Text', text: '●' }))?.props?.color).toBe('#39c5cf')
  expect(await row.find({ type: 'Text', text: '🚫' })).toBeUndefined()
  await row.unmount()
})

test('the background tasks row marks an offline agent, even one with no colour', async ($, on) => {
  on('state.get', ($: any, e: any) => ({
    value: { value: e.plugin === 'subagent-sandbox' ? ['agent-other-plugin:planner'] : [], version: 1 },
  }))
  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ ...ROW, surface, props: agent('other-plugin:planner') })
    expect((await ui.find({ type: 'Text', text: '🚫' }))?.text).toBe('🚫')
    expect(await ui.find({ type: 'Text', text: '●' })).toBeUndefined()
    await ui.unmount()
  }
})

test('the band row shows model, effort, time, steps, tools and context', async ($, on) => {
  seed(on, [{
    id: 'a1', type: 'builder', description: 'Build the page', colour: '#57ab5a',
    model: 'claude-opus-5-5', effort: 'high', minutes: 65, context: 61_000, window: 200_000,
  }], [], { counts: { a1: { steps: 12, tools: { Bash: 7, Read: 3 }, refused: 0 } } })
  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ ...BAND, surface })
    for (const text of ['opus 5.5 · high', '1h 05m', '12 steps · 10 tools', 'ctx 61k/200k']) {
      expect((await ui.find({ type: 'Text', text }))?.text).toBe(text)
    }
    expect((await ui.find({ type: 'Button', text: '▸' }))?.text).toBe('▸')
    expect(await ui.find({ type: 'Text', text: /^Tools/ })).toBeUndefined()
    await ui.unmount()
  }
})

test('an open agent shows its tools, refusals, tokens and latest step', async ($, on) => {
  seed(on, [{
    id: 'a1', type: 'builder', description: 'Build the page', colour: '#57ab5a',
    context: 50_000, window: 200_000, total: 1_234_567, label: 'Running the tests',
  }], [], { expanded: ['a1'], counts: { a1: { steps: 4, tools: { Read: 2, Bash: 5 }, refused: 2 } } })
  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ ...BAND, surface })
    for (const text of [
      'Tools   Bash 5 · Read 2   (2 refused)',
      'Tokens  1.2M processed in total · 50k in context now (25%)',
      'Now     Running the tests',
    ]) {
      expect((await ui.find({ type: 'Text', text }))?.text).toBe(text)
    }
    expect((await ui.find({ type: 'Button', text: '▾' }))?.text).toBe('▾')
    await ui.unmount()
  }
})

test('pressing the arrow opens and closes an agent', async ($, on) => {
  const writes: unknown[] = []
  seed(on, [{ id: 'a1', type: 'builder', description: 'Build the page', colour: null }])
  on('state.set', ($: any, e: any) => {
    if (e.key === 'expanded') writes.push(e.value)
    return { value: { isSet: true, version: 2 } }
  })
  const ui = await $.ui.mount({ ...BAND, surface: 'desktop' })
  await ui.press({ key: 'toggle-a1' })
  expect(writes).toEqual([['a1']])
  await ui.unmount()
})

test('a subagent tool call is counted by tool, and a refused one as refused', async ($, on) => {
  let written: unknown
  on('state.set', ($: any, e: any, next: any) => {
    if (e.key === 'counts') written = e.value
    return next(e)
  })
  on('classic.PreToolUse', ($: any, e: any) => (e.command === 'rm -rf /' ? { deny: 'no' } : {}))
  on('tool.call', () => ({ result: '', text: '' }))
  await $.tool.call({ tool: 'Bash', command: 'ls', agentId: 'a1' } as any)
  await $.tool.call({ tool: 'Bash', command: 'rm -rf /', agentId: 'a1' } as any)
  await $.tool.call({ tool: 'Bash', command: 'ls' } as any)
  expect(written).toEqual({ a1: { steps: 0, tools: { Bash: 2 }, refused: 1 } })
})

test('numbers are short and plain', () => {
  expect(shortModel('claude-opus-5-5')).toBe('opus 5.5')
  expect(shortModel('some-other-model')).toBe('some-other-model')
  expect([tokens(950), tokens(61_400), tokens(1_250_000)]).toEqual(['950', '61k', '1.3M'])
  expect([elapsed(0), elapsed(12), elapsed(65)]).toEqual(['<1m', '12m', '1h 05m'])
})
