export type SubagentSandboxAgents = string[]

declare module 'claude-code' {
  interface PluginState {
    'subagent-sandbox': { sandboxed: SubagentSandboxAgents; ordinary: SubagentSandboxAgents }
  }
}
