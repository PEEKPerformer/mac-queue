export type Job = {
  /** null for a job another tool sent straight to bin/heavy */
  id: number | null
  name: string
  state: 'RUNNING' | 'PENDING' | 'COMPLETED' | 'FAILED' | 'CANCELLED' | 'SKIPPED' | 'TIMEOUT' | 'KILLED'
  detail: string
  time: string
}

export type Queue = {
  isPaused: boolean
  cpu: { used: number; of: number }
  memory: { used: number; of: number }
  freeGb: number
  pressure: string
  jobs: Job[]
}

export type Log = { id: number; text: string }

declare module 'claude-code' {
  interface PluginState {
    'mac-queue': { queue: Shaped<Queue | null>; asking: number | null; log: Log | null }
  }
}
