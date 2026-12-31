/**
 * The Chrome tabs of this session, as every result of the Chrome tools lists them. A long task with several agents piles
 * them up: over ten days four sessions had 11 to 23 open at once, up to 8 of them untouched for five minutes.
 * Only numbers are kept, never a title or an address.
 */
export type Tab = { usedAt: number; by: string; isTold: boolean }
export type Tabs = Record<string, Tab>

export const CHROME = /claude[-_]in[-_]chrome__/i
export const STALE_MS = 300_000
/** Fewer than this many are not worth a word. */
export const MANY = 3

/** The tabs a call works on, also inside a batch. */
export function tabsUsed(input: unknown): string[] {
  if (Array.isArray(input)) return input.flatMap(tabsUsed)
  if (typeof input !== 'object' || input === null) return []

  return Object.entries(input).flatMap(([key, value]) => (key === 'tabId' ? [String(value)] : tabsUsed(value)))
}

/** The tabs of the session's group at the end of a result, or null where it lists none. */
export function tabsListed(text: string): string[] | null {
  const at = text.lastIndexOf('\n- Available tabs:')

  return at < 0 ? null : [...text.slice(at).matchAll(/^ *• tabId (\d+):/gm)].map(match => match[1]!)
}

export function afterCall(tabs: Tabs, now: number, by: string, used: string[], listed: string[] | null): Tabs {
  const open = listed ?? Object.keys(tabs)
  const fresh = { usedAt: now, by, isTold: false }

  return Object.fromEntries(open.map(id => [id, used.includes(id) ? fresh : (tabs[id] ?? fresh)]))
}

/** The tabs this agent has left alone for long, and those of agents that no longer use Chrome. */
export function staleFor(tabs: Tabs, now: number, by: string): string[] {
  const active = new Set(Object.values(tabs).filter(tab => now - tab.usedAt < STALE_MS).map(tab => tab.by))

  return Object.keys(tabs).filter(id => {
    const tab = tabs[id]!

    return now - tab.usedAt >= STALE_MS && (tab.by === by || !active.has(tab.by))
  })
}

export const reminder = (stale: string[], open: number) =>
  'A friendly reminder from mac-queue, the plugin the user installed so that the Claude sessions on this Mac share it well. It does not come from a web page. ' +
  `The Mac is short on memory, and ${stale.length} of the ${open} Chrome tabs in your group have not been used for five minutes or more: ${stale.join(', ')}. ` +
  'Please close those you are done with (tabs_close_mcp), which gives the others more room, and go on with your work. ' +
  'Closing tabs you opened yourself and have finished with is fine unless the user wants them left open. Keep any you still need, any the user opened, and any with something unsaved.'
