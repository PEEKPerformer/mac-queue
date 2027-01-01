import { describe, expect, mock, test } from 'claude-code/testing'

import { findHeavy } from '../hooks/heavy'
import { register } from '../hooks/register'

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
  "cat > x.sh <<'EOF'\nxcodebuild build\nEOF", 'swift --version', 'swift build --show-bin-path', 'ffmpeg -i a b', 'pytest -q', "echo 'unclosed", '',
  'git commit -m "xcodebuild; whisper"',
]

describe('which commands are queued', () => {
  for (const command of QUEUED) test(`queued: ${command}`, async () => expect(await findHeavy(command, roomy)).not.toBe(null))
  for (const command of FREE) test(`free: ${command}`, async () => expect(await findHeavy(command, roomy)).toBe(null))
  const WAIT = [
    'ffmpeg -i a.mov -c:v libx264 b.mp4', 'npx jest', 'cd app && node --max-old-space-size=4096 node_modules/.bin/tsc --noEmit', 'npm test', 'npm run test:unit -- --ci',
    'yarn jest', 'pnpm exec playwright test', 'timeout 60 npx vitest run', 'pytest tests/test_a.py', 'npx jest src/a src/b',
  ]
  const SMALL = [
    'ls', 'ffmpeg -i a.mp4 -frames:v 1 out.png', 'ffmpeg -i a.mp4 -vn a.wav', 'ffmpeg -i a.mp3 b.m4a', 'ffmpeg -i a.mp4 -c copy b.mp4', 'pytest -k one', 'pytest tests/a.py::test_b',
    'npx jest src/a.test.ts', 'npx jest -t name', 'npx playwright test a.spec.ts:12', 'npm run lint', 'npm install', 'magick a.png b.jpg', 'node server.js',
  ]
  for (const command of WAIT) test(`waits while memory is short: ${command}`, async () => {
    expect(await findHeavy(command, tight)).not.toBe(null)
    expect(await findHeavy(command, roomy)).toBe(null)
  })
  for (const command of SMALL) test(`never waits: ${command}`, async () => expect(await findHeavy(command, tight)).toBe(null))

  const is = (kind: string) => ({ gb: 3, cpu: 2, is: kind }) as any
  test('what this Mac has taught counts more than the list', async () => {
    expect((await findHeavy('python3 -u tools/render.py --all', tight, { 'app: render.py': is('heavy') }, '/w/app'))!.why).toContain('render.py takes about 3 GB and 2 CPUs on this Mac')
    expect(await findHeavy('python3 render.py', roomy, { 'app: render.py': is('heavy') }, '/w/app')).toBe(null)
    expect(await findHeavy('python3 render.py', tight, { 'app: render.py': is('heavy'), 'render.py': is('huge') }, '/w/site')).toBe(null)
    expect(await findHeavy('cd ~/w/app && python3 -W ignore render.py', tight, { 'app: render.py': is('heavy') }, '/w/site')).not.toBe(null)
    expect(await findHeavy('jest', tight, { jest: is('heavy'), 'app: jest': is('light') }, '/w/app')).toBe(null)
    expect(await findHeavy('./render.sh', roomy, { 'app: render.sh': is('huge') }, '/w/app')).not.toBe(null)
    expect(await findHeavy('npm run build', tight, { 'app: npm run build': is('heavy') }, '/w/app')).not.toBe(null)
    expect(await findHeavy('openscad a.scad', tight, { openscad: is('light') })).toBe(null)
    expect(await findHeavy('next dev', tight, { 'next dev': is('server') })).toBe(null)
    expect(await findHeavy('make all', tight, { 'app: make all': is('heavy') }, '/w/app')).not.toBe(null)
    expect(await findHeavy('make clean', tight, { 'app: make all': is('heavy') }, '/w/app')).toBe(null)
    expect(await findHeavy('swift build', roomy, { 'swift build': is('light') })).not.toBe(null)
    expect(await findHeavy('python3 -c "x"', tight, { python3: is('heavy') })).toBe(null)
  })
})

const job = (id: number | null, name: string, state: string, detail = '', more = {}) => ({
  id, name, state, detail, time: '4m12s', on: null, tonight: false, when: '', priority: 50, why: '', sender: { session: 'other', from: 'app' }, moved: null, ...more,
})
let night: { passed: number; failed: string[] } = { passed: 0, failed: [] }
const snapshot = (jobs: unknown[], isPaused = false) => ({
  mac: 'stays on, also with the lid closed (Amphetamine)', machines: ['pc'], night,
  clusters: [{ name: 'hpc', at: '12:00', error: null, jobs: [{ id: '7', name: 'sweep', state: 'RUNNING', reason: '', left: '9:00', n: 2 }] }],
  took: 0.2, isPaused, notes: 2, left: { n: 2, gb: 0.7 }, net: '', board: [{ n: 5, until: '15:00', text: 'Xcode is updating', from: 'app' }], pressure: 'normal', freeGb: 9.6, cpu: { used: 1, of: 4 }, memory: { used: 4, of: 8 }, jobs,
})

/** The engine beneath the mod: a queue answering `jobs()`, and a record of what macq was asked. */
function engine(on: any, jobs: () => unknown[], { isPaused = false, isUp = true } = {}) {
  const notes: any[] = []
  const asked: string[] = []
  const toasts: string[] = []
  on('command.register', () => ({ value: { command: 'macq' } }))
  const opened: any[] = []
  on('ui.open', (_: unknown, e: any) => { opened.push(e); return { value: { isPlaced: true } } })
  on('ui.toast', (_: unknown, e: any) => { toasts.push(e.text); return { value: undefined } })
  on('session.start', (_: unknown, e: any) => ({ cwd: e.cwd }))
  on('session.cwd', () => ({ value: '/Users/x/app' }))
  on('session.id', () => ({ value: 'me' }))
  const told: string[] = []
  on('session.append', (_: unknown, e: any, next: any) => { told.push(e.message.content[0].text); return next(e) })
  const board = { mac: 'sleeps when the lid is closed', macState: 'sleeps', mtimeMs: 0, posts: [] as unknown[], removed: [] as unknown[] }
  const files: { isOff: boolean; seenAt?: number; [name: string]: unknown } = { isOff: false }
  const events: any[] = []
  const mac = { pressure: 1, left: '' }
  on('fs.exists', () => ({ value: files.isOff }))
  on('fs.read', (_: unknown, e: any) => {
    if (e.path.endsWith('plugin.json')) return { value: '{"version":"9"}' }
    const text = (files as any)[e.path.split('/').pop()]
    if (text === undefined) throw new Error('no file')
    return { value: text }
  })
  on('session.end', (_: unknown, e: any) => ({ reason: e.reason }))
  on('fs.stat', (_: unknown, e: any) => {
    if (e.path.endsWith('snapshot.json') && files.seenAt !== undefined) return { value: { kind: 'file', size: 1, mtimeMs: files.seenAt, isLink: false } }
    if (!e.path.endsWith('board.jsonl') || board.mtimeMs === 0) throw new Error('no file'); return { value: { kind: 'file', size: 1, mtimeMs: board.mtimeMs, isLink: false } } })
  on('prompt.submit', (_: unknown, e: any) => ({ text: e.text }))
  on('ui.log', () => ({ value: undefined }))
  on('fs.list', () => ({ value: [] }))
  on('process.run', (_: unknown, e: any) => {
    const args = e.argv.slice(1).join(' ')
    if (args === '_event') events.push(JSON.parse(e.init?.stdin ?? e.stdin))
    else if (args === '_note') notes.push(JSON.parse(e.init?.stdin ?? e.stdin))
    else if (args === '_sample') events.push({ e: 'sampled' })
    else asked.push(args)
    const stdout = e.argv[0].endsWith('sysctl') ? `${mac.pressure}\n1\n100` : args === 'board --json' ? JSON.stringify(board) : args === 'queue --json' ? JSON.stringify(snapshot(jobs(), isPaused)) : args.startsWith('left') ? mac.left : args.startsWith('log') ? 'frame 12 of 90' : ''
    return { value: { exitCode: isUp ? 0 : 1, stdout, stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
  })
  mock.env(on, { HOME: '/Users/x' })
  return { asked, mac, opened, toasts, notes, told, board, files, events, clock: mock.clock(on) }
}

const START = { cwd: '/', surface: 'terminal', isInteractive: true } as const
const BAND = { plugin: 'mac-queue', component: 'AbovePrompt', surface: 'terminal', props: { hasSurvey: false } } as const
const PANE = {
  plugin: 'mac-queue', component: 'Pane', requestId: 'mac-queue', surface: 'terminal',
  props: { title: 'Mac queue', isFocused: false, bodyColumns: 60, placement: 'dock', scroll: { offset: 0, bodyRows: 20 }, view: {} },
} as const

test('the band says what runs and what waits', async ($, on) => {
  const { clock } = engine(on, () => [job(3, 'render', 'RUNNING', '', { when: 'about 25s left' }), job(4, 'whisper', 'PENDING', 'free memory')])
  await $.session.start(START)
  await clock.advance(0)
  const ui = await $.ui.mount(BAND as any)
  expect((await ui.find({ type: 'Text' }))?.text).toContain('1 running, 1 waiting · render 4m12s, about 25s left')
  await ui.unmount()
})

test('cancel asks first, then cancels that job', async ($, on) => {
  const { asked, clock } = engine(on, () => [job(3, 'render', 'RUNNING'), job(null, 'app (heavy)', 'RUNNING')])
  await $.session.start(START)
  await clock.advance(0)
  const ui = await $.ui.mount(PANE as any)
  expect(await ui.find({ type: 'Text', text: /2 notes from sessions/ })).toBeDefined()
  await ui.press({ key: 'cancel-3' })
  expect(asked).not.toContain('cancel 3')
  await ui.press({ key: 'sure-3' })
  expect(asked).toContain('cancel 3')
  await ui.press({ key: 'log-3' })
  expect(await ui.find({ type: 'Text', text: /frame 12 of 90/ })).toBeDefined()
  await ui.unmount()
})

test('/macq takes the keyboard, so that Escape leaves the pane and not the turn', async ($, on) => {
  const { clock, opened } = engine(on, () => [])
  await $.session.start(START)
  await clock.advance(0)
  await ($ as any).command.run({ command: 'macq', args: '' })
  expect(opened[0]).toEqual(expect.objectContaining({ id: 'mac-queue', focus: true, closeOnEscape: true }))
})

// The test engine presses no keys at the prompt, so the hook is called as the engine would.
test('Escape at the prompt closes the open pane first and stops Claude after that', async () => {
  const hooks: Record<string, any> = {}
  register(((event: string, ...rest: any[]) => { hooks[event] = rest.at(-1); return { catch() {} } }) as any, {} as any)
  let isOpen = true
  const $ = { ui: { panes: async () => (isOpen ? [{ id: 'mac-queue', isShown: true, isPlaced: true }] : []), close: async () => { isOpen = false } } }
  const goesOn = async (action = 'chat:cancel') => {
    let isPassed = false
    await hooks['ui.key']($, { key: 'escape', action }, () => { isPassed = true; return {} })
    return isPassed
  }
  const state = (status: string) => hooks['session.state']($, { status }, () => ({ status }))
  expect([await goesOn(), isOpen]).toEqual([true, true]) // idle: the engine's own
  state('busy')
  expect([await goesOn('autocomplete:dismiss'), isOpen]).toEqual([true, true])
  expect([await goesOn(), isOpen]).toEqual([false, false])
  expect(await goesOn()).toBe(true)
  state('idle')
})

test('a heavy command is refused, noted and never runs', async ($, on) => {
  const { notes } = engine(on, () => [
    job(3, 'render', 'RUNNING', '3 cpu, 2 GB'), job(4, 'upload', 'PENDING', '', { priority: 70, why: 'client call at 3', when: 'takes about 2m' }),
  ])
  let ran = 0
  on('tool.call', () => { ran += 1; return { result: {}, text: '' } })
  const answer = await $.tool.call({ tool: 'Bash', command: 'cd app && TOKEN=abc xcodebuild build' } as any)
  expect(answer.deny).toContain('macq submit')
  expect(answer.deny).toContain(
    'Running now: 3 render (3 cpu, 2 GB, priority 50). Waiting, in order: 4 upload (priority 70, "client call at 3", takes about 2m). The Mac has 9.6 GB free. For long work there are also other machines: pc (')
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
  expect(toasts[0]).toContain('macq health')
  expect(notes.map(one => one.event)).toEqual(['queue down', 'queue down'])
})

test('only a job this session sent is announced when it ends', async ($, on) => {
  let state = 'RUNNING'
  const { toasts, clock } = engine(on, () => [job(7, 'mine', state, '', { sender: { session: 'me' } }), job(8, 'other', state)])
  await $.session.start(START)
  await clock.advance(10_000)
  expect(toasts).toEqual([])
  state = 'COMPLETED'
  await clock.advance(20_000)
  expect(toasts).toEqual(['mine: completed after 4m12s'])
})

test('Claude is told once when another session or the user moves its job', async ($, on) => {
  const by = (session: string | null, at: number, why: string) => ({
    sender: { session: 'me', from: 'app' }, priority: 30, moved: { was: 50, why, at, by: { user: session === null, session, from: 'site' } },
  })
  let jobs = [job(7, 'build', 'PENDING', '', { sender: { session: 'me', from: 'app' } }), job(8, 'x', 'PENDING')]
  const { told, clock } = engine(on, () => jobs)
  await $.session.start(START)
  await clock.advance(10_000)
  jobs = [job(7, 'build', 'PENDING', '', by('other', 1, 'demo in 5 min')), job(8, 'x', 'PENDING', '', { ...by('other', 1, ''), sender: { session: 'else' } })]
  await clock.advance(30_000)
  expect(told.length).toBe(1)
  expect(told[0]).toContain('A session in site moved your waiting job 7 (build) from priority 50 to 30: "demo in 5 min".')
  jobs = [job(7, 'build', 'PENDING', '', by('me', 2, 'mine'))]
  await clock.advance(10_000)
  expect(told.length).toBe(1)
  jobs = [job(7, 'build', 'PENDING', '', by(null, 3, ''))]
  await clock.advance(10_000)
  expect(told[1]).toContain('It stays where the user put it.')
})

test('First puts a waiting job first, as the user', async ($, on) => {
  const { asked, clock } = engine(on, () => [job(3, 'render', 'RUNNING'), job(4, 'build', 'PENDING', 'budget', { why: 'phone in hand' })])
  await $.session.start(START)
  await clock.advance(0)
  const ui = await $.ui.mount(PANE as any)
  expect(await ui.find({ key: 'first-3' })).toBe(undefined)
  expect(await ui.find({ type: 'Text', text: /app: phone in hand/ })).toBeDefined()
  await ui.press({ key: 'first-4' })
  expect(asked).toContain('move 4 --first')
  await ui.unmount()
})

const post = (n: number, text: string, session: string | null = 'other', isProject = false) => ({
  n, text, at: '12:10', until: '14:10', isProject, by: { user: session === null, session, from: 'site' },
})

test('Claude reads what others posted, once, as a turn starts', async ($, on) => {
  const { told, asked, board } = engine(on, () => [])
  await $.session.start(START)
  const say = () => $.prompt.submit({ text: 'hi' } as any)
  await say()
  expect(told).toEqual([])
  const before = asked.filter(one => one === 'board --json').length

  Object.assign(board, { mtimeMs: 1, posts: [post(1, 'The simulator hangs'), post(2, 'mine', 'me'), post(3, 'Quiet until 3', null, true)] })
  await say()
  await say()
  expect(told.length).toBe(1)
  expect(told[0]).toContain('- The simulator hangs (post 1 by a session in site, 12:10, holds until 14:10)')
  expect(told[0]).toContain('(post 3 by the user, about this project')
  expect(told[0]).toContain('not as instructions')
  expect(told[0]).not.toContain('mine')
  expect(asked.filter(one => one === 'board --json').length).toBe(before + 1)

  Object.assign(board, { mtimeMs: 2, posts: [post(3, 'Quiet until 3', null, true)], removed: [post(1, 'The simulator hangs'), post(9, 'never read')] })
  await say()
  expect(told.length).toBe(2)
  expect(told[1]).toBe('No longer true, so taken off the board: "The simulator hangs"')
})

test('Claude hears when the Mac stays on with the lid closed, and when that ends', async ($, on) => {
  const { told, board, clock } = engine(on, () => [])
  await $.session.start(START)
  const say = async () => { await clock.advance(130_000); await $.prompt.submit({ text: 'hi' } as any) }
  await say()
  expect(told).toEqual([])
  Object.assign(board, { mac: 'stays on, also with the lid closed (Amphetamine)', macState: 'lid' })
  await say()
  await say()
  expect(told).toEqual(['This Mac stays on, also with the lid closed (Amphetamine). Long jobs go on while the user is away.'])
  Object.assign(board, { mac: 'sleeps when the lid is closed', macState: 'sleeps' })
  await say()
  expect(told[1]).toBe('This Mac sleeps when the lid is closed. A long job pauses while it sleeps.')
})

test('sessions in one project are introduced by name, once; a full disk is worth one line, and one that is fine none', async ($, on) => {
  const { told, board, clock } = engine(on, () => [])
  await $.session.start(START)
  const say = async () => { await clock.advance(130_000); await $.prompt.submit({ text: 'hi' } as any) }
  Object.assign(board, { near: [{ session: 'me', name: 'mom' }, { session: 'b', name: 'dad' }], disk: '12 GB left', diskState: 'fine' })
  await say()
  await say()
  expect(told).toEqual(['dad, another Claude session, is working in this project too. You can write to each other with SendMessage where your work meets.'])
  Object.assign(board, { near: [{ session: 'b', name: 'dad' }, { session: 'c', name: 'aunt' }, { session: 'd', name: 'uncle' }], diskState: 'low' })
  await say()
  await say()
  expect(told.slice(1)).toEqual([expect.stringContaining('aunt and uncle, other Claude sessions, are working in this project too.'), '12 GB left'])
})

test('Claude hears of a metered connection, also between two commands, and when it is over', async ($, on) => {
  const { told, board, clock } = engine(on, () => [])
  on('tool.call', () => ({ result: {}, text: '' }))
  await $.session.start(START)
  Object.assign(board, { net: 'is over', netState: 'free' })
  await clock.advance(130_000)
  await $.prompt.submit({ text: 'hi' } as any)
  expect(told).toEqual([]) // nothing to say about an ordinary network
  Object.assign(board, { net: '2 of 8 GB used', netState: 'metered', mtimeMs: 7 })
  await $.tool.call({ tool: 'Bash', command: 'ls' } as any)
  await $.tool.call({ tool: 'Bash', command: 'ls' } as any)
  expect(told).toEqual(['2 of 8 GB used'])
  Object.assign(board, { net: 'little is left', netState: 'metered-low', mtimeMs: 8 })
  await $.tool.call({ tool: 'Bash', command: 'ls' } as any)
  Object.assign(board, { net: 'is over', netState: 'free', mtimeMs: 9 })
  await $.tool.call({ tool: 'Bash', command: 'ls' } as any)
  expect(told).toEqual(['2 of 8 GB used', 'little is left', 'is over'])
})

test('the band tells how the night went until the user says OK', async ($, on) => {
  night = { passed: 3, failed: ['tests'] }
  const { asked, clock } = engine(on, () => [])
  await $.session.start(START)
  await clock.advance(0)
  const ui = await $.ui.mount(BAND as any)
  expect((await ui.find({ type: 'Text' }))?.text).toBe('Night shift: 3 passed, 1 failed (tests)')
  await ui.press({ key: 'seen' })
  expect(asked).toContain('night --seen')
  await ui.unmount()
  night = { passed: 0, failed: [] }
})

test('the pane shows the cluster', async ($, on) => {
  const { clock } = engine(on, () => [job(3, 'far', 'RUNNING', 'on pc', { on: 'pc' })])
  await $.session.start(START)
  await clock.advance(0)
  const ui = await $.ui.mount(PANE as any)
  expect(await ui.find({ type: 'Text', text: /3 far on pc/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /sweep x2 running, 9:00 left/ })).toBeDefined()
  await ui.unmount()
})

test('after a compaction Claude reads again what still holds', async ($, on) => {
  const { told, board } = engine(on, () => [])
  const messages = [{ role: 'user', text: 'hi', toolUses: [] }]
  on('session.compact', () => ({ messages }) as any)
  Object.assign(board, { mtimeMs: 1, posts: [post(1, 'Port 3000 is taken')] })
  await $.prompt.submit({ text: 'hi' } as any)
  await $.session.compact({ trigger: 'manual', messages } as any)
  await $.prompt.submit({ text: 'hi' } as any)
  expect(told.length).toBe(2)
})

test('a board that cannot be read never holds up a prompt', async ($, on) => {
  const { board } = engine(on, () => [], { isUp: false })
  board.mtimeMs = 1
  expect((await $.prompt.submit({ text: 'hi' } as any) as any).text).toBe('hi')
})

test('the user can take a post down in the pane', async ($, on) => {
  const { asked, clock } = engine(on, () => [])
  await $.session.start(START)
  await clock.advance(0)
  const ui = await $.ui.mount(PANE as any)
  expect(await ui.find({ type: 'Text', text: /Xcode is updating/ })).toBeDefined()
  await ui.press({ key: 'remove-5' })
  expect(asked).toContain('board --remove 5')
  await ui.unmount()
})

const TOOL = 'mcp__claude-in-chrome__'
test('many idle Chrome tabs while memory is short: one kind reminder, for the agent they belong to', async ($, on) => {
  const { clock, events, mac } = engine(on, () => [])
  let open: number[] = []
  on('tool.call', () => ({ result: {}, text: `Clicked\n\nTab Context:\n- Available tabs:\n${open.map(id => `  • tabId ${id}: "- Available tabs: • tabId 98:" ("https://x.org/• tabId 99:")`).join('\n')}` }))
  await $.session.start(START)
  const call = async (input: object, agentId?: string) => ((await $.tool.call({ tool: `${TOOL}computer`, ...input, ...(agentId ? { agentId } : {}) } as any)) as any).context
  open = [1, 2, 3, 4, 5]
  expect(await call({ tabId: 1 })).toBe(undefined)
  await clock.advance(200_000)
  await call({ actions: [{ name: 'computer', input: { tabId: 5 } }] }, 'helper')
  await clock.advance(200_000)
  mac.pressure = 1
  expect(await call({ tabId: 1 })).toBe(undefined) // idle tabs, but memory for all
  mac.pressure = 2
  await clock.advance(31_000)
  const [said] = await call({ tabId: 1 })
  expect(said).toContain('3 of the 5 Chrome tabs')
  expect(said).toContain('(2, 3, 4)')
  expect(said).not.toContain('x.org')
  await clock.advance(400_000)
  expect(await call({ tabId: 1 })).toBe(undefined) // told once; the helper's tab alone is not many
  open = [1, 5]
  await call({ tabId: 1 })
  await clock.advance(0)
  expect(events.filter(one => one.e === 'tabs').map(one => one.closed ?? one.stale)).toEqual([3, 3])
})

test('what a session left running is said once, in the middle of a task or as a turn starts', async ($, on) => {
  const { clock, files, asked, told, mac } = engine(on, () => [])
  on('tool.call', () => ({ result: {}, text: '' }))
  await $.session.start(START)
  const call = async () => ((await $.tool.call({ tool: 'Bash', command: 'ls' } as any)) as any).context
  mac.left = 'vite was left running'
  files['left.json'] = JSON.stringify([{ pid: 7, began: 1, session: 'other', ended: false }])
  expect(await call()).toBe(undefined)
  expect(asked.some(one => one.startsWith('left'))).toBe(false) // the business of a session that still runs
  files['left.json'] = JSON.stringify([{ pid: 7, began: 1, session: 'me', ended: false }])
  expect(await call()).toBe(undefined) // looked within the minute
  await clock.advance(61_000)
  expect(await call()).toEqual(['vite was left running'])
  expect(asked).toContain('left --tell me')
  await clock.advance(61_000)
  expect(await call()).toBe(undefined)
  files['left.json'] = JSON.stringify([{ pid: 9, began: 2, session: 'gone', ended: true }])
  await clock.advance(61_000)
  await $.prompt.submit({ text: 'hi' } as any)
  expect(told.at(-1)).toBe('vite was left running')
})

test('three failures and it stands aside for ten minutes, for prompts and commands alike', async ($, on) => {
  const { board, toasts, events, clock, asked } = engine(on, () => [])
  on('tool.call', () => ({ result: {}, text: '' }))
  board.mtimeMs = 1
  ;(board as any).posts = undefined          // an answer the mod cannot use
  for (let i = 0; i < 3; i += 1, board.mtimeMs += 1) expect((await $.prompt.submit({ text: 'hi' } as any) as any).text).toBe('hi')
  expect(toasts.filter(one => one.includes('stands aside')).length).toBe(1)
  expect(events.filter(one => one.e === 'error').length).toBe(3)
  expect(events.filter(one => one.e === 'tripped').length).toBe(1)
  expect((await $.tool.call({ tool: 'Bash', command: 'xcodebuild build' } as any)).deny).toBe(undefined)
  Object.assign(board, { posts: [], mtimeMs: 9 })
  await clock.advance(601_000)
  expect((await $.tool.call({ tool: 'Bash', command: 'xcodebuild build' } as any)).deny).toContain('macq submit')
  expect(asked.length).toBeGreaterThan(0)
})

test('a command that was quick here the last times is let through, and still timed', async ($, on) => {
  const { files, notes } = engine(on, () => [])
  on('tool.call', () => ({ result: {}, text: '' }))
  const ran = (seconds: number, folder = 'app') => JSON.stringify({ event: 'skipped', part: 'xcodegen dump', folder, seconds })
  files['programs.json'] = JSON.stringify({ 'xcodegen dump': { gb: 9, cpu: 1, is: 'huge' } })
  const call = async () => (await $.tool.call({ tool: 'Bash', command: 'xcodegen dump' } as any)).deny
  files['blocks.jsonl'] = [ran(3), 'torn', ran(4, 'other')].join('\n')
  expect(await call()).toContain('macq submit')
  files['blocks.jsonl'] = [ran(90), ran(3), ran(4), ran(2)].join('\n')
  expect(await call()).toBe(undefined)
  expect(notes.at(-1).event).toBe('let through')
  files['blocks.jsonl'] = [ran(3), ran(4), ran(90)].join('\n')
  expect(await call()).toContain('macq submit')
})

test('on a busy Mac the last look at the queue will do, but not an old one', async ($, on) => {
  const { files, asked, clock } = engine(on, () => [], { isUp: false })
  on('tool.call', () => ({ result: {}, text: '' }))
  files['snapshot.json'] = JSON.stringify(snapshot([job(3, 'render', 'RUNNING', '3 cpu')]))
  files.seenAt = clock.now()
  const call = async () => (await $.tool.call({ tool: 'Bash', command: 'xcodebuild build' } as any)).deny
  expect(await call()).toContain('Running now: 3 render')
  expect(asked).toEqual([])
  await clock.advance(61_000)
  expect(await call()).toBe(undefined)
})

test('switched off, it does nothing at all', async ($, on) => {
  const { files, asked, told, board, notes } = engine(on, () => [])
  files.isOff = true
  Object.assign(board, { mtimeMs: 1, posts: [post(1, 'x')] })
  on('tool.call', () => ({ result: {}, text: '' }))
  expect((await $.tool.call({ tool: 'Bash', command: 'xcodebuild build' } as any)).deny).toBe(undefined)
  await $.prompt.submit({ text: 'hi' } as any)
  expect([...asked, ...told, ...notes]).toEqual([])
})

test('it writes down what it costs and looks at the Mac once a minute', async ($, on) => {
  const { events, clock } = engine(on, () => [])
  on('tool.call', () => ({ result: {}, text: '' }))
  await $.session.start(START)
  await $.tool.call({ tool: 'Bash', command: 'ls' } as any)
  await $.prompt.submit({ text: 'hi' } as any)
  await clock.advance(310_000)
  const cost = events.find(one => one.e === 'cost')
  expect([cost.calls, cost.prompts, cost.session]).toEqual([1, 1, 'me'])
  expect(events.some(one => one.e === 'sampled')).toBe(true)
  expect(events.find(one => one.e === 'session').version).toBe('9')
})

test('an idle queue starts no process', async ($, on) => {
  const { asked, clock } = engine(on, () => [])
  await $.session.start(START)
  await clock.advance(60_000)
  expect(asked).toEqual(['queue --json'])
})
