export type BandAgent = {
  id: string
  type: string
  description: string
  colour: string | null
  model: string | null
  effort: string | null
  minutes: number
  context: number
  window: number | null
  total: number
  label: string
}

export type AgentCounts = { steps: number; tools: Record<string, number>; refused: number }

declare module 'claude-code' {
  interface PluginState {
    'subagent-view': { running: BandAgent[]; expanded: string[]; counts: Record<string, AgentCounts> }
    'subagent-sandbox': { sandboxed: string[] }
  }
}
