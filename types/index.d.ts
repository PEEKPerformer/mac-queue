export type Job = {
  /** null for a job another tool sent straight to bin/heavy */
  id: number | null
  name: string
  state: 'RUNNING' | 'PENDING' | 'COMPLETED' | 'FAILED' | 'CANCELLED' | 'SKIPPED' | 'TIMEOUT' | 'KILLED'
  detail: string
  time: string
  /** What earlier runs say: "about 25s left", "starts in about 1m, takes about 40s", or nothing */
  when: string
  /** The machine it runs on, null for this Mac */
  on: string | null
  tonight: boolean
  /** 0 to 100, or more when the user put it first */
  priority: number
  why: string
  sender: { session?: string | null; from?: string; name?: string | null }
  moved: Move | null
}

/** What the user has on a SLURM cluster besides the jobs sent from here, arrays as one line */
export type Cluster = {
  name: string
  at: string
  error: string | null
  jobs: { id: string; name: string; state: string; reason: string; left: string; n: number }[]
}

export type Move = {
  was: number
  why: string
  at: number
  by: { user: boolean; session: string | null; from: string; name?: string | null }
}

export type Queue = {
  isPaused: boolean
  /** Seconds it took to ask */
  took: number
  /** Open notes from sessions about the queue itself, read with `macq notes` */
  notes: number
  /** Whether the Mac stays awake: "stays on, also with the lid closed (Amphetamine)" */
  mac: string
  /** Names of other machines that take jobs */
  machines: string[]
  clusters: Cluster[]
  /** Jobs of the night shift that ended since the user last looked */
  night: { passed: number; failed: string[] }
  /** What there is to say about a metered connection, or nothing */
  net: string
  /** Programs that ended sessions left running and nobody decided about */
  left: { n: number; gb: number }
  /** What sessions posted for each other that still holds */
  board: { n: number; until: string; text: string; from: string }[]
  cpu: { used: number; of: number }
  memory: { used: number; of: number }
  freeGb: number
  pressure: string
  jobs: Job[]
}

export type Post = {
  n: number
  at: string
  until: string
  text: string
  by: { user: boolean; session: string | null; from: string; name?: string | null }
  isProject: boolean
}

/** The posts Claude has read in this conversation; a new session id starts over. */
export type Told = { session: string; posts: number[]; mac?: string; net?: string; disk?: string; near?: string[] }

export type Log = { id: number; text: string }

declare module 'claude-code' {
  interface PluginState {
    'mac-queue': { queue: Shaped<Queue | null>; asking: number | null; told: Told | null; log: Log | null }
  }
}
