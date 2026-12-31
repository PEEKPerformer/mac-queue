// Which shell commands belong in the queue.
//
// The lists are only where a new Mac starts. lib/programs.py watches what the programs take there, and what it
// has learned counts more: it adds programs that nobody listed, and clears listed ones that turn out to be small.
//
// Looks at the program each part of a command line starts, so `grep whisper .`
// and `ssh home ffmpeg` pass. Anything it cannot read, it lets through.

/** Runs nowhere: refused, it shows that the mod is on. See `macq demo`. */
export const DEMO = 'macq-demo'
const ALWAYS = new Set([DEMO, 'xcodebuild', 'whisper', 'whisperx', 'whisper-cli', 'mlx_whisper', 'blender', 'Blender', 'cellpose'])
const WITH_WORD = new Set(['swift build', 'swift test', 'cargo build', 'cargo test', 'docker build', 'remotion render'])
/** Heavy only now and then: queued only while the Mac is short on memory. */
const SOMETIMES = new Set([
  'ffmpeg', 'pytest', 'HandBrakeCLI', 'openscad', 'jest', 'vitest', 'tsc', 'playwright test', 'npm test',
  'gradle', 'gradlew', 'mvn', 'bazel build', 'bazel test', 'ninja', 'go build', 'go test', 'cargo clippy', 'cargo check',
  'dotnet build', 'dotnet test', 'flutter build', 'next build', 'vite build', 'webpack', 'docker buildx', 'docker compose',
  'mlx_lm.generate', 'mlx_lm.lora', 'llama-cli', 'torchrun',
])
const QUICK = new Set(['-version', '--version', '-list', '-showsdks', '-showBuildSettings', '-showdestinations', '--show-bin-path', '-h', '-help', '--help'])
const WRAPPERS = new Set(['nohup', 'time', 'nice', 'env', 'command', 'exec', 'caffeinate', 'npx', 'uvx', 'bunx', 'sudo', 'timeout', 'gtimeout', 'xargs', 'then', 'do', 'else', '!', '{'])

/** The command line as lists of words, one per program started. */
export function parts(command: string): string[][] {
  const text = command
    .replace(/<<-?\s*(['"]?)(\w+)\1[\s\S]*?\n\s*\2\b/g, ' ')
    .replace(/\\\n/g, ' ')
  const all: string[][] = [[]]
  let word: string | null = null
  let quote = ''

  const endWord = () => {
    if (word !== null) all[all.length - 1]!.push(word)
    word = null
  }

  for (let i = 0; i < text.length; i += 1) {
    const c = text[i]!
    if (quote) {
      if (c === quote) quote = ''
      else if (c === '\\' && quote === '"') word += text[(i += 1)] ?? ''
      else word += c
    } else if (c === "'" || c === '"') {
      quote = c
      word ??= ''
    } else if (c === '\\') {
      word = (word ?? '') + (text[(i += 1)] ?? '')
    } else if (/[;&|()\n]/.test(c)) {
      endWord()
      all.push([])
    } else if (/\s/.test(c)) {
      endWord()
    } else {
      word = (word ?? '') + c
    }
  }
  endWord()

  return quote ? [] : all.filter(words => words.length > 0)
}

/** What lib/programs.py has made of a program on this Mac, by the names `names` gives. */
export type Learned = Record<string, { gb: number; cpu: number | null; is: 'huge' | 'heavy' | 'light' | 'server' | null }>

const VIDEO = /\.(mp4|mov|mkv|webm|avi|m4v|gif)$/i

/** Forms of the programs above that are over in seconds and take little memory. */
function isSmall(program: string, words: string[]): boolean {
  const args = words.slice(program.split(' ').length)
  const has = (...flags: string[]) => args.some(word => flags.includes(word.split('=')[0]!))
  const paths = args.filter(word => !word.startsWith('-') && !/^\d?>/.test(word))
  switch (program) {
    case 'ffmpeg':
      // Only encoding a video is work: not a still, not sound, not copying streams.
      return (
        !args.some(word => VIDEO.test(word) && word !== args[args.indexOf('-i') + 1]) ||
        has('-vn', '-frames:v', '-vframes') ||
        args.some((word, i) => /^-(c|codec)(:v)?$/.test(word) && args[i + 1] === 'copy')
      )
    case 'pytest':
      return has('-k', '--lf', '--last-failed', '--collect-only', '--co') || args.some(word => word.includes('::'))
    case 'jest':
    case 'vitest':
      return has('-t', '--testNamePattern', '--listTests') || paths.filter(word => word !== 'run').length === 1
    case 'playwright test':
      return has('-g', '--grep', '--list') || args.some(word => /:\d+$/.test(word))
    default:
      return false
  }
}

const base = (path: string) => path.slice(path.lastIndexOf('/') + 1)

/** Drops what stands before the program: FOO=1, nohup, npx, `uv run`, `python -m`. */
function program(words: string[]): string[] {
  let rest = words
  for (;;) {
    const first = base(rest[0] ?? '')
    if (/^\w+=/.test(rest[0] ?? '')) {
      rest = rest.slice(1)
    } else if (WRAPPERS.has(first)) {
      rest = rest.slice(1)
      while (rest[0]?.startsWith('-')) rest = rest.slice(first === 'nice' && rest[0] === '-n' ? 2 : 1)
      if (first.endsWith('timeout')) rest = rest.slice(1)
    } else if (/^(npm|pnpm|yarn)$/.test(first) && /^(exec|dlx)$/.test(rest[1] ?? '')) {
      rest = rest.slice(2)
      while (rest[0]?.startsWith('-')) rest = rest.slice(1)
    } else if (/^(pnpm|yarn)$/.test(first) && SOMETIMES.has(rest[1] ?? '')) {
      rest = rest.slice(1)
    } else if (/^(npm|pnpm|yarn)$/.test(first) && /^test/.test((rest[1] === 'run' ? rest[2] : rest[1]) ?? '')) {
      return ['npm', 'test', ...rest.slice(rest[1] === 'run' ? 3 : 2)]
    } else if (first === 'node' && SOMETIMES.has(base(rest.slice(1).find(word => !word.startsWith('-')) ?? ''))) {
      rest = rest.slice(1)
      while (rest[0]?.startsWith('-')) rest = rest.slice(1)
    } else if ((first === 'uv' || first === 'poetry') && rest[1] === 'run') {
      rest = rest.slice(2)
    } else if (/^python[\d.]*$/.test(first) && rest[1] === '-m') {
      rest = rest.slice(2)
    } else {
      return rest
    }
  }
}

export type Heavy = {
  program: string
  why: string
  /** The heavy part alone, without what stood before it: a FOO=secret in front is not kept. */
  part: string
  /** Always heavy, however quick it was the last times: a build that found nothing to do says nothing about the next. */
  isSure: boolean
}

export const isSkipped = (command: string) => command.includes('MACQ_SKIP=1')

/** Flags of the runners that take the next word. */
const VALUED = new Set(['-W', '-X', '-r', '--require', '--import', '--loader'])

/** Whether a project gave this name: `x.sh` or `npm run build` is something else in the next one, `jest` is not. */
const isOwn = (name: string) => /\.(py|sh|zsh|bash|[cm]?[jt]sx?|rb|pl|command)$/.test(name.split(' ')[0]!) || /^(npm run|make|just|rake) /.test(name)

/** The names a program may be known by, as lib/programs.py makes them: `render.py`, `npm run build`, `jest`. */
function names(words: string[]): string[] {
  let [first = '', ...rest] = words
  let name = base(first)
  if (name === 'npm' && rest[0] === 'run') return [`npm run ${rest[1] ?? ''}`]
  if (/^(python[\d.]*|node|ruby|perl|java|deno|bun|sh|bash|zsh)$/.test(name)) {
    if (['-c', '-e', '-', '-lc'].includes(rest[0] ?? '-')) return []
    const at = rest.findIndex((word, i) => !word.startsWith('-') && !VALUED.has(rest[i - 1] ?? ''))
    if (at < 0) return []
    name = base(rest[at]!)
    rest = rest.slice(at + 1)
  }

  return /^[a-z][a-z-]*$/.test(rest[0] ?? '') ? [`${name} ${rest[0]}`, name] : [name]
}

/** The first heavy program in the command, or null when there is none. */
export async function findHeavy(
  command: string,
  isShortOnMemory: () => Promise<boolean>,
  learned: Learned = {},
  cwd = '',
): Promise<Heavy | null> {
  let folder = base(cwd)
  for (const words of parts(command)) {
    if (words[0] === 'cd') folder = /^[-.~]*$/.test(base(words[1] ?? '')) ? '' : base(words[1]!)
    const rest = program(words)
    const name = base(rest[0] ?? '')
    if (rest.some(word => QUICK.has(word))) continue
    const part = rest.join(' ').slice(0, 200)
    const pair = `${name} ${rest[1]}`
    const sure = WITH_WORD.has(pair) ? pair : ALWAYS.has(name) ? name : null
    if (sure !== null) return { program: sure, why: `${sure} takes a lot of memory`, part, isSure: true }
    const listed = SOMETIMES.has(pair) ? pair : SOMETIMES.has(name) ? name : null
    const known_as = names(rest)
    const seen = [...known_as.map(one => `${folder}: ${one}`), ...known_as.filter(one => !isOwn(one))].find(one => learned[one]?.is)
    const known = seen === undefined ? undefined : learned[seen]
    if (known?.is === 'light' || known?.is === 'server') continue
    const maybe = listed ?? (known ? seen!.replace(/^.*?: /, '') : null)
    if (maybe === null || isSmall(maybe, rest)) continue
    const takes = known ? `${maybe} takes about ${known.gb} GB${(known.cpu ?? 0) >= 1 ? ` and ${known.cpu} CPUs` : ''} on this Mac` : ''
    if (known?.is === 'huge') return { program: maybe, why: takes, part, isSure: false }
    if (await isShortOnMemory()) {
      const why = `The Mac is short on memory, ${takes === '' ? '' : `and ${takes}, `}so ${maybe} should wait its turn`
      return { program: maybe, why, part, isSure: false }
    }
  }

  return null
}
