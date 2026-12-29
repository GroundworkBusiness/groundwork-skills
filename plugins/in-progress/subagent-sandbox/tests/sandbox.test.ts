import { expect, test } from 'claude-code/testing'

import { wrap } from '../hooks/register'

// What a sandboxed command becomes: the script in the plugin's own folder, given the command.
const INSIDE = /^\/bin\/bash '(\/[^']*)\/hooks\/sandbox\.sh' ('[^]*')$/

function inner(command: string | undefined): string | undefined {
  return INSIDE.exec(command ?? '')?.[2]
}

function agent(id: string, description: string, parentId?: string) {
  return { id, type: 'reviewer', description, status: 'running', kind: 'local_agent', parentId } as any
}

const UNKNOWN = /^subagent-sandbox: it is not known whether this agent belongs in the sandbox, so the .* Try once more\. .* start a new agent/

// written collects what is recorded as sandboxed, kept how the record is asked to last.
function engine(on: any, agents: unknown[] | 'fails', ran: string[], written: unknown[] = [], kept: unknown[] = []) {
  on('session.root', () => ({ value: '/project' }))
  on('agent.list', () => {
    if (agents === 'fails') throw new Error('list failed')
    return { value: agents }
  })
  on('agent.spawn', ($: any, e: any) => ({ model: 'm', agentId: e.resume?.agentId ?? `spawned-${e.description.length}` }))
  on('state.set', ($: any, e: any, next: any) => {
    if (e.key === 'sandboxed') {
      written.push(e.value)
      kept.push(e.lasts)
    }
    return next(e)
  })
  on('tool.call', ($: any, e: any) => {
    ran.push(e.command)
    return { result: { stdout: '', stderr: '', interrupted: false } }
  })
}

function spawn($: any, description: string, parentAgentId?: string) {
  return $.agent.spawn({ prompt: 'p', description, subagentType: 'reviewer', parentAgentId } as any)
}

function workflowAgent($: any, description: string) {
  return $.agent.spawn({ prompt: 'p', description, subagentType: 'workflow-subagent', workflow: { runId: 'wf_1', agentIndex: 1 } } as any)
}

function resume($: any, description: string, agentId: string) {
  return $.agent.spawn({ prompt: 'p', description, subagentType: 'reviewer', resume: { agentId } } as any)
}

function bash($: any, command: string, agentId?: string) {
  return $.tool.call({ tool: 'Bash', command, agentId } as any)
}

test('the main session runs its command as it is', async ($, on) => {
  const ran: string[] = []
  engine(on, [], ran)
  await $.tool.call({ tool: 'Bash', command: 'make test' })
  expect(ran).toEqual(['make test'])
})

test('an agent launched with a sandbox: description is recorded at launch', async ($, on) => {
  const ran: string[] = []
  const written: unknown[] = []
  engine(on, [], ran, written)
  const started = await spawn($, 'sandbox: review page')
  expect(started.agentId).toBe('spawned-20')
  expect(written).toEqual([['spawned-20']])
  await bash($, "echo 'it''s'", 'spawned-20')
  expect(ran.map(inner)).toEqual([`'echo '\\''it'\\'''\\''s'\\'''`])
})

test('an agent launched without the mark is not recorded and runs as it is', async ($, on) => {
  const ran: string[] = []
  const written: unknown[] = []
  engine(on, [agent('spawned-14', 'review sandbox')], ran, written)
  await spawn($, 'review sandbox')
  await bash($, 'ls', 'spawned-14')
  expect(written).toEqual([])
  expect(ran).toEqual(['ls'])
})

test('the mark counts in any case and after spaces, but only at the start', async ($, on) => {
  const ran: string[] = []
  engine(on, [agent('a1', '  Sandbox: check'), agent('a2', 'check, not sandbox: here')], ran)
  await bash($, 'ls', 'a1')
  await bash($, 'ls', 'a2')
  expect(ran.map(inner)).toEqual(["'ls'", undefined])
  expect(ran[1]).toBe('ls')
})

test('an agent started by a sandboxed agent is sandboxed too', async ($, on) => {
  const ran: string[] = []
  const written: unknown[] = []
  engine(on, [agent('a1', 'sandbox: review')], ran, written)
  await spawn($, 'look closer', 'a1')
  expect(written).toEqual([['a1'], ['a1', 'spawned-11']])
  await bash($, 'ls', 'spawned-11')
  expect(ran.map(inner)).toEqual(["'ls'"])
})

test('a command that comes before the launch is recorded is still sandboxed from the agent list', async ($, on) => {
  const ran: string[] = []
  const written: unknown[] = []
  engine(on, [agent('a1', 'sandbox: review'), agent('a3', 'child', 'a1')], ran, written)
  await bash($, 'ls', 'a3')
  expect(ran.map(inner)).toEqual(["'ls'"])
  expect(written).toEqual([['a3']])
})

test('an agent whose sandboxed parent has left the agent list is still sandboxed', async ($, on) => {
  const ran: string[] = []
  engine(on, [agent('a3', 'child', 'spawned-14')], ran)
  await spawn($, 'sandbox: build')
  await bash($, 'ls', 'a3')
  expect(ran.map(inner)).toEqual(["'ls'"])
})

test('a failed agent list refuses the command rather than run it outside the sandbox', async ($, on) => {
  const ran: string[] = []
  engine(on, 'fails', ran)
  const answer = await bash($, 'ls', 'a1')
  expect(answer.deny).toBe('subagent-sandbox: the sandbox check failed, so the command did not run.')
  expect(ran).toEqual([])
})

test('a sandboxed agent cannot open a socket watch', async ($, on) => {
  const ran: string[] = []
  engine(on, [agent('a1', 'sandbox: watch')], ran)
  const answer = await $.tool.call({ tool: 'Monitor', description: 'w', timeout_ms: 1000, ws: { url: 'wss://example.com' }, agentId: 'a1' } as any)
  expect(answer.deny).toBe('subagent-sandbox: a sandboxed agent cannot open a socket watch.')
})

test('the command of a watch runs inside', async ($, on) => {
  const ran: string[] = []
  engine(on, [agent('a1', 'sandbox: watch')], ran)
  await $.tool.call({ tool: 'Monitor', command: 'tail -f log', description: 'w', timeout_ms: 1000, agentId: 'a1' } as any)
  expect(ran.map(inner)).toEqual(["'tail -f log'"])
})

test('no command is let out, git push included', async ($, on) => {
  const ran: string[] = []
  engine(on, [agent('a1', 'sandbox: build')], ran)
  const commands = ['git push -u origin claude/export', 'git push origin claude/export', 'git push', 'curl https://example.com']
  for (const command of commands) await bash($, command, 'a1')
  expect(ran.map(inner)).toEqual(commands.map(c => `'${c}'`))
})

test('the script is found in the plugin folder, not in the project', async ($, on) => {
  const ran: string[] = []
  engine(on, [agent('a1', 'sandbox: build')], ran)
  await bash($, 'ls', 'a1')
  const folder = INSIDE.exec(ran[0] ?? '')?.[1] ?? ''
  expect(folder).not.toBe('')
  expect(folder.startsWith('/project')).toBe(false)
})

test('a plugin folder and a command with quotes, spaces, $ and a newline stay whole', () => {
  expect(wrap("/my plugins/it's", `echo "$HOME"\n'x'`)).toBe(
    `/bin/bash '/my plugins/it'\\''s/hooks/sandbox.sh' 'echo "$HOME"\n'\\''x'\\'''`)
})

test('a sandboxed agent cannot run a command on another machine or in PowerShell', async ($, on) => {
  const ran: string[] = []
  engine(on, [agent('a1', 'sandbox: build'), agent('a2', 'build')], ran)
  const away = await $.tool.call({ tool: 'Bash', command: 'ls', _host: 'laptop', agentId: 'a1' } as any)
  expect(away.deny).toBe('subagent-sandbox: a sandboxed agent cannot run commands on another machine.')
  const shell = await $.tool.call({ tool: 'PowerShell', command: 'dir', agentId: 'a1' } as any)
  expect(shell.deny).toBe('subagent-sandbox: a sandboxed agent cannot use PowerShell.')
  expect(ran).toEqual([])
  await $.tool.call({ tool: 'PowerShell', command: 'dir', agentId: 'a2' } as any)
  expect(ran).toEqual(['dir'])
})

test('a command that a skill runs while it loads is blocked for a sandboxed agent alone', async ($, on) => {
  on('classic.PreSkillShellCommand', () => ({}))
  engine(on, [agent('a1', 'sandbox: build'), agent('a2', 'build')], [])
  const load = (agent_id?: string) => $.classic.PreSkillShellCommand({
    tool_name: 'Bash', tool_input: { command: 'git log' }, tool_use_id: 't', command_name: 'notes', invoked_by: 'claude', agent_id,
  })
  expect((await load('a1')).block).toBe('subagent-sandbox: commands that a skill runs while it loads are refused for a sandboxed agent.')
  expect((await load('a2')).block).toBeUndefined()
  expect((await load()).block).toBeUndefined()
})

test('a workflow agent, which the agent list never names, is placed by its launch', async ($, on) => {
  const ran: string[] = []
  engine(on, [], ran)
  const plain = await workflowAgent($, 'count the files')
  const marked = await workflowAgent($, 'sandbox: count')
  await bash($, 'ls', plain.agentId)
  await bash($, 'ls', marked.agentId)
  expect(ran[0]).toBe('ls')
  expect(inner(ran[1])).toBe("'ls'")
})

test('an agent the mod has not seen start is refused, and told why and how to go on', async ($, on) => {
  const ran: string[] = []
  on('classic.PreSkillShellCommand', () => ({}))
  engine(on, [agent('a3', 'child', 'gone')], ran)
  for (const id of ['stranger', 'a3']) {
    expect((await bash($, 'ls', id)).deny).toMatch(UNKNOWN)
    expect((await $.tool.call({ tool: 'Monitor', command: 'ls', description: 'w', timeout_ms: 1000, agentId: id } as any)).deny).toMatch(UNKNOWN)
    expect((await $.tool.call({ tool: 'PowerShell', command: 'dir', agentId: id } as any)).deny).toMatch(UNKNOWN)
    const load = await $.classic.PreSkillShellCommand({
      tool_name: 'Bash', tool_input: { command: 'git log' }, tool_use_id: 't', command_name: 'notes', invoked_by: 'claude', agent_id: id,
    })
    expect(load.block).toMatch(UNKNOWN)
  }
  expect(ran).toEqual([])
})

test('a child of an agent that is not known is not known either', async ($, on) => {
  const ran: string[] = []
  engine(on, [], ran)
  const child = await spawn($, 'look closer', 'stranger')
  expect((await bash($, 'ls', child.agentId)).deny).toMatch(UNKNOWN)
  expect(ran).toEqual([])
})

test('an ordinary agent keeps running as it is after its parent has left the agent list', async ($, on) => {
  const ran: string[] = []
  engine(on, [agent('spawned-6', 'child!', 'spawned-5')], ran)
  await spawn($, 'build')
  await spawn($, 'child!', 'spawned-5')
  await bash($, 'ls', 'spawned-6')
  expect(ran).toEqual(['ls'])
})

test('the record of sandboxed agents is kept with the conversation, for a resume', async ($, on) => {
  const kept: unknown[] = []
  engine(on, [agent('a1', 'sandbox: review')], [], [], kept)
  await spawn($, 'sandbox: build')
  await bash($, 'ls', 'a1')
  expect(kept).toEqual(['transcript', 'transcript'])
})

test('a resumed agent is not taken for an ordinary one because its launch names no parent', async ($, on) => {
  const ran: string[] = []
  const agents = [agent('a3', 'child', 'gone'), agent('a4', 'sandbox: two'), agent('a5', 'plain')]
  engine(on, agents, ran)
  for (const { id, description } of agents) await resume($, description, id)
  expect((await bash($, 'ls', 'a3')).deny).toMatch(UNKNOWN)
  await bash($, 'ls', 'a4')
  await bash($, 'ls', 'a5')
  expect(ran.map(inner)).toEqual(["'ls'", undefined])
  expect(ran[1]).toBe('ls')
})

test('every guard refuses when the agent list fails', async ($, on) => {
  const ran: string[] = []
  on('classic.PreSkillShellCommand', () => ({}))
  engine(on, 'fails', ran)
  const watch = await $.tool.call({ tool: 'Monitor', command: 'ls', description: 'w', timeout_ms: 1000, agentId: 'a1' } as any)
  expect(watch.deny).toBe('subagent-sandbox: the sandbox check failed, so the watch did not start.')
  const shell = await $.tool.call({ tool: 'PowerShell', command: 'dir', agentId: 'a1' } as any)
  expect(shell.deny).toBe('subagent-sandbox: the sandbox check failed, so the command did not run.')
  const load = await $.classic.PreSkillShellCommand({
    tool_name: 'Bash', tool_input: { command: 'git log' }, tool_use_id: 't', command_name: 'notes', invoked_by: 'claude', agent_id: 'a1',
  })
  expect(load.block).toBe('subagent-sandbox: the sandbox check failed, so the command did not run.')
  expect(ran).toEqual([])
})

test('an agent whose launch cannot be recorded still starts, once, and is refused rather than run outside', async ($, on) => {
  const ran: string[] = []
  let started = 0
  on('session.root', () => ({ value: '/project' }))
  let failing = true
  on('agent.list', () => {
    if (failing) throw new Error('list failed')
    return { value: [] }
  })
  on('tool.call', ($: any, e: any) => {
    ran.push(e.command)
    return { result: { stdout: '', stderr: '', interrupted: false } }
  })
  on('agent.spawn', () => {
    started += 1
    return { model: 'm', agentId: 'a9' }
  })
  const answer = await spawn($, 'build', 'a1')
  expect(answer.agentId).toBe('a9')
  expect(started).toBe(1)
  failing = false
  expect((await bash($, 'ls', 'a9')).deny).toMatch(UNKNOWN)
  expect(ran).toEqual([])
})

// Launches an agent through the Agent tool, and keeps what the launch answered and whether it ran.
function launches(on: any, agents: unknown[] | 'fails', result: unknown = { status: 'async_launched', agentId: 'a7' }) {
  const ran: string[] = []
  on('session.root', () => ({ value: '/project' }))
  on('agent.list', () => {
    if (agents === 'fails') throw new Error('list failed')
    return { value: agents }
  })
  on('tool.call', ($: any, e: any) => {
    ran.push(e.description)
    return { result, context: ['from another mod'] }
  })
  return ran
}

function launch($: any, description: string, more: object = {}) {
  return $.tool.call({ tool: 'Agent', description, prompt: 'p', ...more } as any)
}

test('an agent for the sandbox cannot start in the cloud, and is told what to do instead', async ($, on) => {
  const ran = launches(on, [agent('a1', 'sandbox: review'), agent('a2', 'review')])
  for (const more of [{ isolation: 'remote' }, { isolation: 'remote', agentId: 'a2' }]) {
    expect((await launch($, ' Sandbox: check', more)).deny).toMatch(/^subagent-sandbox: .*cloud.* Start it again .*isolation: worktree/)
  }
  expect((await launch($, 'look closer', { isolation: 'remote', agentId: 'a1' })).deny).toMatch(/cloud/)
  expect((await launch($, 'look closer', { isolation: 'remote', agentId: 'stranger' })).deny).toMatch(UNKNOWN)
  expect(ran).toEqual([])
})

test('every other launch goes on as it is', async ($, on) => {
  const ran = launches(on, [agent('a1', 'sandbox: review'), agent('a2', 'review')])
  for (const [description, more] of [
    ['check', { isolation: 'remote' }], ['check', { isolation: 'remote', agentId: 'a2' }], ['sandbox: check', { isolation: 'worktree' }],
    ['sandbox: check', {}], ['look closer', { agentId: 'a1' }], ['look closer', { agentId: 'stranger' }],
  ] as const) {
    const answer = await launch($, description, more)
    expect(answer.deny).toBeUndefined()
    expect(answer.context).toEqual(['from another mod'])
  }
  expect(ran.length).toBe(6)
})

test('an agent whose own file sent it to the cloud comes back with a warning, when it was for the sandbox', async ($, on) => {
  launches(on, [agent('a1', 'sandbox: review')], { status: 'remote_launched', taskId: 't', sessionUrl: 'u', description: 'd', prompt: 'p', outputFile: 'o' })
  for (const [description, more] of [['sandbox: check', {}], ['look closer', { agentId: 'a1' }]] as const) {
    const answer = await launch($, description, more)
    expect(answer.result.status).toBe('remote_launched')
    expect(answer.context[0]).toBe('from another mod')
    expect(answer.context[1]).toMatch(/^subagent-sandbox: this agent is NOT in the sandbox\. .*Stop it now/)
  }
  expect((await launch($, 'check')).context).toEqual(['from another mod'])
})

test('a launch in the cloud is refused when the agent list fails, and any other goes on', async ($, on) => {
  const ran = launches(on, 'fails')
  expect((await launch($, 'look', { isolation: 'remote', agentId: 'a1' })).deny).toBe('subagent-sandbox: the sandbox check failed, so the agent did not start.')
  expect(ran).toEqual([])
  expect((await launch($, 'look', { agentId: 'a1' })).deny).toBeUndefined()
  expect(ran).toEqual(['look'])
})

function teammate($: any, description: string, more: object = {}) {
  return $.agent.spawn({ prompt: 'p', description, subagentType: 'reviewer', name: 'scout', isTeammate: true, ...more } as any)
}

test('an agent for the sandbox cannot start as a teammate, and is told what to do instead', async ($, on) => {
  const written: unknown[] = []
  engine(on, [agent('a1', 'sandbox: review')], [], written)
  for (const refused of [await teammate($, 'sandbox: check'), await teammate($, 'look closer', { parentAgentId: 'a1' }),
    await teammate($, 'sandbox: check', { resume: { agentId: 'a4' } }), await teammate($, 'look', { resume: { agentId: 'a1' } })]) {
    expect(refused.deny).toMatch(/^subagent-sandbox: .*teammate.* Start it again without a name/)
    expect(refused.agentId).toBeUndefined()
  }
  expect((await teammate($, 'look closer', { parentAgentId: 'stranger' })).deny).toMatch(UNKNOWN)
  expect(written.flat().filter(id => id !== 'a1')).toEqual([])
})

test('an ordinary teammate starts, and one that was not seen before is refused at its commands', async ($, on) => {
  const ran: string[] = []
  engine(on, [agent('a2', 'review')], ran)
  expect((await teammate($, 'check')).agentId).toBe('spawned-5')
  expect((await teammate($, 'check', { parentAgentId: 'a2' })).deny).toBeUndefined()
  expect((await teammate($, 'check', { resume: { agentId: 'stranger' } })).agentId).toBe('stranger')
  expect((await bash($, 'ls', 'stranger')).deny).toMatch(UNKNOWN)
  await bash($, 'ls', 'spawned-5')
  expect(ran).toEqual(['ls'])
})

test('a teammate whose place cannot be checked does not start', async ($, on) => {
  engine(on, 'fails', [])
  expect((await teammate($, 'check', { parentAgentId: 'a1' })).deny).toBe('subagent-sandbox: the sandbox check failed, so the teammate did not start.')
})
