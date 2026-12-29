import { atom, read, update } from 'claude-code'
import type { AgentInfo, EngineInterface, Register } from 'claude-code'

const MARK = /^\s*sandbox:/i

// Agent ids. The sandboxed ones come back when the conversation is resumed. The ordinary ones do
// not: a saved conversation can be edited, so it may put an agent in the sandbox, never let one out.
const sandboxed = atom({ plugin: 'subagent-sandbox', key: 'sandboxed' } as const, [] as string[])
const ordinary = atom({ plugin: 'subagent-sandbox', key: 'ordinary' } as const, [] as string[])

type Place = 'sandboxed' | 'ordinary' | 'unknown'

async function record($: EngineInterface, agentId: string, place: Place): Promise<void> {
  const add = (ids: string[]) => (ids.includes(agentId) ? ids : [...ids, agentId])
  if (place === 'sandboxed') await update($, sandboxed, add, { lasts: 'transcript' })
  if (place === 'ordinary') await update($, ordinary, add)
}

// An agent is sandboxed when its own launch description, or an ancestor's, starts with the mark. It
// is ordinary when every ancestor up to the main chat is known and none has the mark. The agent
// list names no workflow agent and drops agents that ended, so those are known only by the record.
async function placeOf($: EngineInterface, agentId: string | undefined): Promise<Place> {
  if (agentId === undefined) return 'ordinary' // the main chat
  const inside = await read($, sandboxed)
  if (inside.includes(agentId)) return 'sandboxed'
  const outside = await read($, ordinary)
  const byId = new Map<string, AgentInfo>((await $.agent.list()).map(a => [a.id, a]))
  for (let id: string | undefined = agentId; id !== undefined; id = byId.get(id)?.parentId) {
    if (inside.includes(id) || MARK.test(byId.get(id)?.description ?? '')) {
      await record($, agentId, 'sandboxed')
      return 'sandboxed'
    }
    if (!byId.has(id)) return outside.includes(id) ? 'ordinary' : 'unknown'
  }
  return 'ordinary'
}

function unknown(outcome: string): string {
  return `subagent-sandbox: it is not known whether this agent belongs in the sandbox, so the ${outcome}. The mod did not see it, or the agent that started it, start. Try once more. If that is refused too, the main chat has to start a new agent. Its description must start with "sandbox:" if it belongs in the sandbox.`
}

function quote(text: string): string {
  return `'${text.replace(/'/g, `'\\''`)}'`
}

// The script is found in this plugin's own folder, wherever it is installed. /bin/bash by its full
// path, because the agent may be able to put a program named bash on the PATH.
export function wrap(pluginRoot: string, command: string): string {
  return `/bin/bash ${quote(`${pluginRoot}/hooks/sandbox.sh`)} ${quote(command)}`
}

const TEAMMATE = 'subagent-sandbox: an agent for the sandbox cannot start as a teammate. A teammate can be a separate Claude Code, where nothing marks it for the sandbox, so its commands would run outside. Start it again without a name, as an ordinary agent in its own worktree.'
const REMOTE = 'subagent-sandbox: an agent for the sandbox cannot run in the cloud (isolation: remote), because its commands would run outside the sandbox. Start it again on this computer, with isolation: worktree.'
const REMOTE_STARTED = 'subagent-sandbox: this agent is NOT in the sandbox. Its own file sends it to the cloud (isolation: remote), which the mod cannot see before it starts. Stop it now and tell the user. To sandbox it, set isolation: worktree in its file.'

export const register: Register = on => {
  on('agent.spawn', async ($, e, next) => {
    if (e.isTeammate) {
      const place = MARK.test(e.description) ? 'sandboxed' : await placeOf($, e.resume?.agentId ?? e.parentAgentId)
      if (place === 'sandboxed') return { deny: TEAMMATE }
      // A resumed teammate goes on: if it runs here its commands are refused, and one for the
      // sandbox was never started.
      if (place === 'unknown' && e.resume === undefined) return { deny: unknown('teammate did not start') }
    }
    const started = await next(e)
    if (started.deny !== undefined || started.agentId === undefined) return started
    // The launch of a resumed agent does not name its parent. The agent list does.
    const origin = e.resume === undefined ? e.parentAgentId : started.agentId
    await record($, started.agentId, MARK.test(e.description) ? 'sandboxed' : await placeOf($, origin))
    return started
  }).catch(($, e, next) =>
    next.called || !e.isTeammate ? next(e) : { deny: 'subagent-sandbox: the sandbox check failed, so the teammate did not start.' },
  )

  // The launch itself, because agent.spawn does not say where an agent will run.
  on('tool.call', { tool: 'Agent' }, async ($, e, next) => {
    const place = MARK.test(e.description) ? 'sandboxed' : await placeOf($, e.agentId)
    if (e.isolation === 'remote' && place === 'sandboxed') return { deny: REMOTE }
    if (e.isolation === 'remote' && place === 'unknown') return { deny: unknown('agent did not start') }
    const answer = await next(e)
    if (place === 'ordinary' || answer.deny !== undefined || answer.isError) return answer
    if (!('status' in answer.result) || answer.result.status !== 'remote_launched') return answer
    return { ...answer, context: [...(answer.context ?? []), REMOTE_STARTED] }
  }).catch(($, e, next) =>
    next.called || e.isolation !== 'remote' ? next(e) : { deny: 'subagent-sandbox: the sandbox check failed, so the agent did not start.' },
  )

  on('tool.call', { tool: 'Bash' }, async ($, e, next) => {
    const place = await placeOf($, e.agentId)
    if (place === 'ordinary') return next(e)
    if (place === 'unknown') return { deny: unknown('command did not run') }
    // Set when the session can also run commands on another attached machine.
    if ('_host' in e && e._host !== undefined) {
      return { deny: 'subagent-sandbox: a sandboxed agent cannot run commands on another machine.' }
    }
    return next({ ...e, command: wrap($.plugin.root, e.command) })
  }).catch(($, e, next) =>
    next.called ? next(e) : { deny: 'subagent-sandbox: the sandbox check failed, so the command did not run.' },
  )

  on('tool.call', { tool: 'Monitor' }, async ($, e, next) => {
    const place = await placeOf($, e.agentId)
    if (place === 'ordinary') return next(e)
    if (place === 'unknown') return { deny: unknown('watch did not start') }
    if (e.command === undefined) return { deny: 'subagent-sandbox: a sandboxed agent cannot open a socket watch.' }
    return next({ ...e, command: wrap($.plugin.root, e.command) })
  }).catch(($, e, next) =>
    next.called ? next(e) : { deny: 'subagent-sandbox: the sandbox check failed, so the watch did not start.' },
  )

  // The sandbox runs bash on Linux, so there is no way to run this tool's commands inside it.
  on('tool.call', { tool: /^PowerShell$/ }, async ($, e, next) => {
    const place = await placeOf($, e.agentId)
    if (place === 'ordinary') return next(e)
    if (place === 'unknown') return { deny: unknown('command did not run') }
    return { deny: 'subagent-sandbox: a sandboxed agent cannot use PowerShell.' }
  }).catch(($, e, next) =>
    next.called ? next(e) : { deny: 'subagent-sandbox: the sandbox check failed, so the command did not run.' },
  )

  // A skill can hold commands that run while it loads. They are no tool call, so there is nothing to
  // rewrite, and they would run outside.
  on('classic.PreSkillShellCommand', async ($, e, next) => {
    const place = await placeOf($, e.agent_id)
    if (place === 'ordinary') return next(e)
    if (place === 'unknown') return { block: unknown('command did not run') }
    return { block: 'subagent-sandbox: commands that a skill runs while it loads are refused for a sandboxed agent.' }
  }).catch(($, e, next) =>
    next.called ? next(e) : { block: 'subagent-sandbox: the sandbox check failed, so the command did not run.' },
  )
}
