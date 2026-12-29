import { atom, read, update } from 'claude-code'
import type { AgentInfo, EngineInterface, Register } from 'claude-code'

import type { AgentCounts, BandAgent } from '../types'

const SHADES: Record<string, string> = {
  red: '#e5534b',
  orange: '#e0823d',
  yellow: '#c69026',
  green: '#57ab5a',
  blue: '#539bf5',
  purple: '#b083f0',
  pink: '#e275ad',
  cyan: '#39c5cf',
}

const BUILT_IN: Record<string, string> = {
  Explore: '#39c5cf',
  'general-purpose': '#8b8b87',
  Plan: '#8b8b87',
  'claude-code-guide': '#8b8b87',
  'statusline-setup': '#8b8b87',
}

// Agent types become a file path, so only a plain name may reach $.fs.read.
const FILE_AGENT = /^[A-Za-z0-9_-]{1,64}$/

const ACTIVE = new Set(['pending', 'running', 'waiting'])

const running = atom({ plugin: 'subagent-view', key: 'running' } as const, [] as BandAgent[])
const expanded = atom({ plugin: 'subagent-view', key: 'expanded' } as const, [] as string[])
const counts = atom({ plugin: 'subagent-view', key: 'counts' } as const, {} as Record<string, AgentCounts>)

const NONE: AgentCounts = { steps: 0, tools: {}, refused: 0 }

// A PreToolUse refusal reaches tool.call as an ordinary errored result, so it is recorded by call id here.
const refusedCalls = new Set<string>()

const offline = { plugin: 'subagent-sandbox', key: 'sandboxed' } as const

const fileColours = new Map<string, Promise<string | undefined>>()

// A relative path would follow the session's working folder, which moves; the project root does not.
async function readColour($: EngineInterface, type: string): Promise<string | undefined> {
  const text = await $.fs.read(`${await $.session.root()}/.claude/agents/${type}.md`)
  const frontmatter = String(text).split('---\n')[1] ?? ''
  const name = /^color:\s*([a-z]+)\s*$/m.exec(frontmatter)?.[1]
  return name === undefined ? undefined : SHADES[name]
}

// Only a file that was read is cached: a failed read is tried again on the next call.
async function colourOf($: EngineInterface, type: string): Promise<string | undefined> {
  const fixed = BUILT_IN[type]
  if (fixed !== undefined || !FILE_AGENT.test(type)) return fixed
  let colour = fileColours.get(type)
  if (colour === undefined) {
    colour = readColour($, type)
    fileColours.set(type, colour)
    colour.catch(() => fileColours.delete(type))
  }
  return colour.catch(() => undefined)
}

// Counting must never fail the call it counts.
async function count($: EngineInterface, agentId: string, change: (c: AgentCounts) => AgentCounts): Promise<void> {
  try {
    await update($, counts, all => ({ ...all, [agentId]: change(all[agentId] ?? NONE) }))
  } catch {}
}

function bandAgent(a: AgentInfo, colour: string | undefined, now: number): BandAgent {
  const total = (a.usage ?? []).reduce(
    (n, u) => n + u.input_tokens + u.output_tokens + u.cache_read_input_tokens + u.cache_creation_input_tokens, 0)
  return {
    id: a.id,
    type: a.type,
    description: a.description,
    colour: colour ?? null,
    model: a.model ?? null,
    effort: a.effort === undefined ? null : String(a.effort),
    minutes: Math.max(0, Math.floor((now - a.startTime) / 60000)),
    context: a.tokenCount,
    window: a.contextWindowSize ?? null,
    total,
    label: (a.label.split('\n')[0] ?? '').trim(),
  }
}

export function shortModel(model: string): string {
  const m = /^claude-([a-z]+)-(\d+)-(\d+)/.exec(model)
  return m === null ? model : `${m[1]} ${m[2]}.${m[3]}`
}

export function tokens(n: number): string {
  if (n < 1000) return String(n)
  if (n < 1_000_000) return `${Math.round(n / 1000)}k`
  return `${(n / 1_000_000).toFixed(1)}M`
}

export function elapsed(minutes: number): string {
  if (minutes < 1) return '<1m'
  if (minutes < 60) return `${minutes}m`
  return `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, '0')}m`
}

function toolTotal(c: AgentCounts): number {
  return Object.values(c.tools).reduce((n, k) => n + k, 0)
}

export const register: Register = on => {
  on('turn.step', async function* ($, e, next) {
    if (e.agentId !== undefined) await count($, e.agentId, c => ({ ...c, steps: c.steps + 1 }))
    return yield* next(e)
  })

  on('classic.PreToolUse', async ($, e, next) => {
    const decision = await next(e)
    if (decision.deny !== undefined) refusedCalls.add(e.tool_use_id)
    return decision
  })

  on('tool.call', async ($, e, next) => {
    if (e.agentId === undefined) return next(e)
    const result = await next(e)
    const refused = result.deny !== undefined || refusedCalls.delete(e.tool_use_id)
    await count($, e.agentId, c => ({
      ...c,
      tools: { ...c.tools, [e.tool]: (c.tools[e.tool] ?? 0) + 1 },
      refused: c.refused + (refused ? 1 : 0),
    }))
    return result
  })

  on('session.start', async ($, e, next) => {
    $.clock.every(2000, async () => {
      const agents = (await $.agent.list()).filter(a => ACTIVE.has(a.status))
      const time = await $.clock.now()
      const now: BandAgent[] = await Promise.all(agents.map(async a => bandAgent(a, await colourOf($, a.type), time)))
      const was = await read($, running)
      if (JSON.stringify(was) !== JSON.stringify(now)) await update($, running, () => now)
      const live = new Set(now.map(a => a.id))
      const kept = await read($, counts)
      if (Object.keys(kept).some(id => !live.has(id))) {
        await update($, counts, all => Object.fromEntries(Object.entries(all).filter(([id]) => live.has(id))))
      }
    })
    return next(e)
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const agents = await read($, running)
    if (e.props.hasSurvey || agents.length === 0) return next(e)
    const { value: sandboxed = [] } = await $.state.get(offline)
    const open = await read($, expanded)
    const tally = await read($, counts)

    const { Box, Text, Button } = $.ui.resolve(e)
    const toggle = (id: string) => update($, expanded, ids => (ids.includes(id) ? ids.filter(x => x !== id) : [...ids, id]))
    return (
      <Box flexDirection="column">
        {agents.map(a => {
          const c = tally[a.id] ?? NONE
          const share = a.window === null ? '' : `/${tokens(a.window)}`
          const byTool = Object.entries(c.tools).sort((x, y) => y[1] - x[1]).map(([name, n]) => `${name} ${n}`).join(' · ')
          const percent = a.window === null || a.window === 0 ? '' : ` (${Math.round((100 * a.context) / a.window)}%)`
          return (
            <Box flexDirection="column">
              <Box flexDirection="row" gap={1}>
                <Text color={a.colour ?? undefined} dimColor={a.colour === null}>●</Text>
                <Button key={`view-${a.id}`} plain onPress={() => $.ui.view({ agentId: a.id })}>{a.description}</Button>
                <Text dimColor>{a.type}</Text>
                {a.model === null ? null : <Text dimColor>{[shortModel(a.model), a.effort].filter(Boolean).join(' · ')}</Text>}
                <Text dimColor>{elapsed(a.minutes)}</Text>
                <Text dimColor>{`${c.steps} steps · ${toolTotal(c)} tools`}</Text>
                <Text dimColor>{`ctx ${tokens(a.context)}${share}`}</Text>
                {sandboxed.includes(a.id) ? <Text>🚫</Text> : null}
                <Button key={`toggle-${a.id}`} plain onPress={() => toggle(a.id)}>{open.includes(a.id) ? '▾' : '▸'}</Button>
              </Box>
              {open.includes(a.id) ? (
                <Box flexDirection="column" paddingLeft={2}>
                  <Text dimColor>{`Tools   ${byTool || 'none yet'}${c.refused > 0 ? `   (${c.refused} refused)` : ''}`}</Text>
                  <Text dimColor>{`Tokens  ${tokens(a.total)} processed in total · ${tokens(a.context)} in context now${percent}`}</Text>
                  {a.label === '' || a.label === a.description ? null : <Text dimColor>{`Now     ${a.label}`}</Text>}
                </Box>
              ) : null}
            </Box>
          )
        })}
      </Box>
    )
  })

  on('ui.render', { component: 'AgentRow' }, async ($, e, next) => {
    const colour = await colourOf($, e.props.type)
    const { value: sandboxed = [] } = await $.state.get(offline)
    const isOffline = sandboxed.includes(e.props.id)
    if (colour === undefined && !isOffline) return next(e)

    const row = await next(e)
    const { Box, Text } = $.ui.resolve(e)
    return (
      <Box flexDirection="row" gap={1}>
        {colour === undefined ? null : <Text color={colour}>●</Text>}
        {row}
        {isOffline ? <Text>🚫</Text> : null}
      </Box>
    )
  })
}
