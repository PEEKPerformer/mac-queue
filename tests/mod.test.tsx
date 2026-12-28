import { describe, expect, mock, test } from 'claude-code/testing'

import { findHeavy } from '../hooks/heavy'

const roomy = async () => false
const tight = async () => true

const QUEUED = [
  'xcodebuild -scheme App build', 'cd ios && xcodebuild test | tail -5', 'FOO=1 nohup whisper a.wav &',
  'npx remotion render Main out.mp4', 'python3 -m whisperx a.wav', 'uv run whisper a.wav', 'swift build -c release',
  '/Applications/Blender.app/Contents/MacOS/Blender -b x.blend -a', 'for f in *; do whisper $f; done',
  'nice -n 10 xcodebuild build', 'echo hi\nxcodebuild build', '(cd app; xcodebuild build)',
]
const FREE = [
  'grep -r whisper .', "ssh home 'whisper a.wav'", 'xcodebuild -version', 'echo xcodebuild', 'git log', 'whisper --help',
  "macq submit -p build -- 'xcodebuild build'", 'tools/heavy run -p build -- xcodebuild build',
  "cat > x.sh <<'EOF'\nxcodebuild build\nEOF", 'swift --version', 'ffmpeg -i a b', 'pytest -q', "echo 'unclosed", '',
  'git commit -m "xcodebuild; whisper"',
]

describe('which commands are queued', () => {
  for (const command of QUEUED) test(`queued: ${command}`, async () => expect(await findHeavy(command, roomy)).not.toBe(null))
  for (const command of FREE) test(`free: ${command}`, async () => expect(await findHeavy(command, roomy)).toBe(null))
  test('ffmpeg waits while memory is short, ls does not', async () => {
    expect(await findHeavy('ffmpeg -i a b', tight)).not.toBe(null)
    expect(await findHeavy('ls', tight)).toBe(null)
  })
})

const job = (id: number | null, name: string, state: string, detail = '') => ({ id, name, state, detail, time: '4m12s' })
const snapshot = (jobs: unknown[], isPaused = false) => ({
  isPaused, pressure: 'normal', freeGb: 9.6, cpu: { used: 1, of: 4 }, memory: { used: 4, of: 8 }, jobs,
})

/** The engine beneath the mod: a queue answering `jobs()`, and a record of what macq was asked. */
function engine(on: any, jobs: () => unknown[], { isPaused = false, isUp = true } = {}) {
  const notes: any[] = []
  const asked: string[] = []
  const toasts: string[] = []
  on('command.register', () => ({ value: { command: 'macq' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.toast', (_: unknown, e: any) => { toasts.push(e.text); return { value: undefined } })
  on('session.start', (_: unknown, e: any) => ({ cwd: e.cwd }))
  on('fs.list', () => ({ value: [] }))
  on('process.run', (_: unknown, e: any) => {
    const args = e.argv.slice(1).join(' ')
    if (args === '_note') notes.push(JSON.parse(e.init?.stdin ?? e.stdin))
    else asked.push(args)
    const stdout = args === 'queue --json' ? JSON.stringify(snapshot(jobs(), isPaused)) : args.startsWith('log') ? 'frame 12 of 90' : ''
    return { value: { exitCode: isUp ? 0 : 1, stdout, stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
  })
  mock.env(on, { HOME: '/Users/x' })
  return { asked, toasts, notes, clock: mock.clock(on) }
}

const START = { cwd: '/', surface: 'terminal', isInteractive: true } as const
const BAND = { plugin: 'mac-queue', component: 'AbovePrompt', surface: 'terminal', props: { hasSurvey: false } } as const
const PANE = {
  plugin: 'mac-queue', component: 'Pane', requestId: 'mac-queue', surface: 'terminal',
  props: { title: 'Mac queue', isFocused: false, bodyColumns: 60, placement: 'dock', scroll: { offset: 0, bodyRows: 20 }, view: {} },
} as const

test('the band says what runs and what waits', async ($, on) => {
  const { clock } = engine(on, () => [job(3, 'render', 'RUNNING'), job(4, 'whisper', 'PENDING', 'free memory')])
  await $.session.start(START)
  await clock.advance(0)
  const ui = await $.ui.mount(BAND as any)
  expect((await ui.find({ type: 'Text' }))?.text).toContain('1 running, 1 waiting · render 4m12s')
  await ui.unmount()
})

test('cancel asks first, then cancels that job', async ($, on) => {
  const { asked, clock } = engine(on, () => [job(3, 'render', 'RUNNING'), job(null, 'app (heavy)', 'RUNNING')])
  await $.session.start(START)
  await clock.advance(0)
  const ui = await $.ui.mount(PANE as any)
  await ui.press({ key: 'cancel-3' })
  expect(asked).not.toContain('cancel 3')
  await ui.press({ key: 'sure-3' })
  expect(asked).toContain('cancel 3')
  await ui.press({ key: 'log-3' })
  expect(await ui.find({ type: 'Text', text: /frame 12 of 90/ })).toBeDefined()
  await ui.unmount()
})

test('a heavy command is refused, noted and never runs', async ($, on) => {
  const { notes } = engine(on, () => [job(3, 'render', 'RUNNING', '3 cpu, 2 GB'), job(4, 'upload', 'PENDING')])
  let ran = 0
  on('tool.call', () => { ran += 1; return { result: {}, text: '' } })
  const answer = await $.tool.call({ tool: 'Bash', command: 'cd app && TOKEN=abc xcodebuild build' } as any)
  expect(answer.deny).toContain('macq submit')
  expect(answer.deny).toContain('Running now: render (3 cpu, 2 GB), and 1 waiting. The Mac has 9.6 GB free.')
  expect(ran).toBe(0)
  expect(notes).toEqual([{ event: 'blocked', program: 'xcodebuild', part: 'xcodebuild build' }])
  await $.tool.call({ tool: 'Bash', command: 'ls' } as any)
  expect(ran).toBe(1)
  expect(notes.length).toBe(1)
})

test('a skipped command runs, and its time is noted', async ($, on) => {
  const { notes, clock } = engine(on, () => [])
  on('tool.call', async () => { await clock.advance(3000); return { result: {}, text: '' } })
  const answer = await $.tool.call({ tool: 'Bash', command: 'MACQ_SKIP=1 swift build' } as any)
  expect(answer.deny).toBe(undefined)
  expect(notes).toEqual([{ event: 'skipped', program: 'swift build', part: 'swift build', seconds: 3 }])
  await $.tool.call({ tool: 'Bash', command: 'MACQ_SKIP=1 ls' } as any)
  expect(notes.length).toBe(1)
})

test('with the queue down nothing is refused, and it says so once', async ($, on) => {
  const { notes, toasts } = engine(on, () => [], { isUp: false })
  let ran = 0
  on('tool.call', () => { ran += 1; return { result: {}, text: '' } })
  for (const command of ['xcodebuild build', 'whisper a.wav']) {
    expect((await $.tool.call({ tool: 'Bash', command } as any)).deny).toBe(undefined)
  }
  expect(ran).toBe(2)
  expect(toasts.length).toBe(1)
  expect(toasts[0]).toContain('brew services start pueue')
  expect(notes.map(one => one.event)).toEqual(['queue down', 'queue down'])
})

test('only a job this session sent is announced when it ends', async ($, on) => {
  let state = 'RUNNING'
  const { toasts, clock } = engine(on, () => [job(7, 'mine', state), job(8, 'other', state)])
  on('tool.call', () => ({ result: {}, text: 'job 7 submitted: mine (1 cpu, 1 GB, limit 12h00m)' }))
  await $.session.start(START)
  await $.tool.call({ tool: 'Bash', command: "macq submit -n mine -- 'sleep 9'" } as any)
  await clock.advance(10_000)
  expect(toasts).toEqual([])
  state = 'COMPLETED'
  await clock.advance(10_000)
  expect(toasts).toEqual(['mine: completed after 4m12s'])
})

test('an idle queue starts no process', async ($, on) => {
  const { asked, clock } = engine(on, () => [])
  await $.session.start(START)
  await clock.advance(60_000)
  expect(asked).toEqual(['queue --json'])
})
