export type Status = 'done' | 'active' | 'open'

export type Task = {
  id: string
  label: string
  status: Status
  repo: string
  waits: string[]
  isOperator: boolean
}

export type Phase = {
  id: string
  label: string
  status: Status
  repos: string[]
  tasks: Task[]
}

export type Subplan = { id: string; label: string; phases: Phase[] }

export type Plan = { subplans: Subplan[] }

export type PaneState = {
  view: 'spec' | 'plan'
  isAwaitingSecondG: boolean
}

export type Picture = { png: string; columns: number; rows: number }

export type Ticket = { spec: string; plan: Plan; signature: string }

declare module 'claude-code' {
  interface PluginState {
    'ticket-tree': {
      pane: Shaped<PaneState>
      drawing: Picture
      isPictureHidden: boolean
      ticket: Ticket
    }
  }
}
