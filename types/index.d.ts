export type Job = {
  /** null for a job another tool sent straight to bin/heavy */
  id: number | null
  name: string
  state: 'RUNNING' | 'PENDING' | 'COMPLETED' | 'FAILED' | 'CANCELLED' | 'SKIPPED' | 'TIMEOUT' | 'KILLED'
  detail: string
  time: string
  /** What earlier runs say: "about 25s left", "starts in about 1m, takes about 40s", or nothing */
  when: string
  /** 0 to 100, or more when the user put it first */
  priority: number
  why: string
  sender: { session?: string | null; from?: string }
  moved: Move | null
}

export type Move = {
  was: number
  why: string
  at: number
  by: { user: boolean; session: string | null; from: string }
}

export type Queue = {
  isPaused: boolean
  /** Open notes from sessions about the queue itself, read with `macq notes` */
  notes: number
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
