// Which shell commands belong in the queue.
//
// Looks at the program each part of a command line starts, so `grep whisper .`
// and `ssh home ffmpeg` pass. Anything it cannot read, it lets through.

const ALWAYS = new Set(['xcodebuild', 'whisper', 'whisperx', 'whisper-cli', 'mlx_whisper', 'blender', 'Blender', 'cellpose'])
const WITH_WORD = new Set(['swift build', 'swift test', 'cargo build', 'cargo test', 'docker build', 'remotion render'])
/** Heavy only now and then: queued only while the Mac is short on memory. */
const SOMETIMES = new Set(['ffmpeg', 'pytest', 'magick', 'HandBrakeCLI', 'openscad'])
const QUICK = new Set(['-version', '--version', '-list', '-showsdks', '-showBuildSettings', '-showdestinations', '--show-bin-path', '-h', '-help', '--help'])
const WRAPPERS = new Set(['nohup', 'time', 'nice', 'env', 'command', 'exec', 'caffeinate', 'npx', 'uvx', 'bunx', 'sudo', 'then', 'do', 'else', '!', '{'])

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
}

export const isSkipped = (command: string) => command.includes('MACQ_SKIP=1')

/** The first heavy program in the command, or null when there is none. */
export async function findHeavy(command: string, isShortOnMemory: () => Promise<boolean>): Promise<Heavy | null> {
  for (const words of parts(command)) {
    const rest = program(words)
    const name = base(rest[0] ?? '')
    if (rest.some(word => QUICK.has(word))) continue
    const part = rest.join(' ').slice(0, 200)
    if (WITH_WORD.has(`${name} ${rest[1]}`)) {
      return { program: `${name} ${rest[1]}`, why: `${name} ${rest[1]} takes a lot of memory`, part }
    }
    if (ALWAYS.has(name)) return { program: name, why: `${name} takes a lot of memory`, part }
    if (SOMETIMES.has(name) && (await isShortOnMemory())) {
      return { program: name, why: `The Mac is short on memory, so ${name} should wait its turn`, part }
    }
  }

  return null
}
