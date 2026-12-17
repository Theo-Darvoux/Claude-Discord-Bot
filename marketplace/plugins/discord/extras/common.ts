// claude-bot: shared plumbing for the extra tools (extras/*.ts). server.ts
// builds one Ctx and hands it to each module, so the modules never import
// server.ts (which starts the bot as a side effect).

import type { Client, Interaction } from 'discord.js'
import { randomBytes } from 'crypto'
import { mkdirSync, readFileSync, renameSync, writeFileSync } from 'fs'
import { join } from 'path'

export type ToolResult = { content: { type: 'text'; text: string }[]; isError?: boolean }
export type ToolDef = { name: string; description: string; inputSchema: Record<string, unknown> }

export type Ctx = {
  client: Client
  /** Throws unless the bot may read and post there (same rule as reply). */
  fetchAllowedChannel(id: string): Promise<any>
  /** Same rule as a click on one of the bot's components. */
  userAllowedIn(userId: string, channelId: string | null, guildId: string | null): Promise<boolean>
  isOperator(userId: string): boolean
  /** Delivers a <channel> event to Claude (starts a turn). */
  notify(content: string, meta: Record<string, string>): void
  noteSent(id: string): void
}

export type Module = {
  tools: ToolDef[]
  /** Returns null when the tool is not this module's. */
  call(name: string, args: Record<string, unknown>): Promise<ToolResult | null>
  /** Returns true when the interaction was this module's. */
  onInteraction?(i: Interaction): Promise<boolean>
  /** Called every TICK_MS once the gateway is ready. */
  tick?(): Promise<void>
  /** Called once the gateway is ready. */
  ready?(): Promise<void>
}

export const text = (t: string): ToolResult => ({ content: [{ type: 'text', text: t }] })

export const newId = () => randomBytes(3).toString('hex')

export function log(msg: string): void {
  process.stderr.write(`discord channel: ${msg}\n`)
}

/** Accepts a raw ID or a mention (<@123>, <@!123>, <#123>). */
export function snowflake(v: unknown, field: string): string {
  const id = String(v ?? '').replace(/[<@!#&>\s]/g, '')
  if (!/^\d{5,25}$/.test(id)) throw new Error(`${field} must be a Discord ID`)
  return id
}

export function optSnowflake(v: unknown, field: string): string | undefined {
  return v === undefined || v === null || v === '' ? undefined : snowflake(v, field)
}

export function reqStr(v: unknown, field: string, max: number): string {
  if (typeof v !== 'string' || !v.trim()) throw new Error(`${field} is required`)
  if (v.length > max) throw new Error(`${field} is longer than ${max} characters`)
  return v
}

/** One line, bounded: for text that ends up inside meta attributes. */
export function safeLine(s: string, max = 200): string {
  return s.replace(/[\r\n]+/g, ' ').replace(/["<>]/g, "'").slice(0, max)
}

/** Discord's epoch-based ID for a time, for min_id / max_id filters. */
export function snowflakeAt(ms: number): string {
  return ((BigInt(Math.max(0, ms - 1420070400000))) << 22n).toString()
}

export function snowflakeTime(id: string): number {
  return Number(BigInt(id) >> 22n) + 1420070400000
}

/** "<t:...:f> (<t:...:R>)": Discord renders it in each reader's time zone. */
export const discordTime = (ms: number, style = 'f') => `<t:${Math.floor(ms / 1000)}:${style}>`

// ---------------------------------------------------------------------------
// Durations and dates
// ---------------------------------------------------------------------------

/** "90s", "10m", "10min", "1h30", "2h15m", "3d" / "3j", "1w", "45" (minutes). */
export function parseDuration(v: unknown): number | undefined {
  if (v === undefined || v === null || v === '') return undefined
  if (typeof v === 'number') return v > 0 ? v * 60_000 : undefined
  const s = String(v).toLowerCase().replace(/\s+/g, '').replace(',', '.')
  const m = /^(?:(\d+(?:\.\d+)?)w)?(?:(\d+(?:\.\d+)?)[dj])?(?:(\d+(?:\.\d+)?)h)?(?:(\d+(?:\.\d+)?)(?:min|mn|m|$))?(?:(\d+(?:\.\d+)?)s)?$/.exec(s)
  if (!m || !m.slice(1).some(Boolean)) throw new Error(`cannot read the duration "${v}" (examples: 90s, 10m, 1h30, 2d, 1w)`)
  const [w, d, h, min, sec] = m.slice(1).map(x => (x ? Number(x) : 0))
  const ms = ((((w * 7 + d) * 24 + h) * 60 + min) * 60 + sec) * 1000
  if (ms <= 0) throw new Error('duration must be positive')
  return ms
}

/** ISO date-time (with or without offset; no offset = TZ of the container),
 *  "YYYY-MM-DD HH:MM", or "HH:MM" (next occurrence). */
export function parseWhen(v: unknown): number | undefined {
  if (v === undefined || v === null || v === '') return undefined
  const s = String(v).trim()
  const hm = /^(\d{1,2})[:h](\d{2})$/.exec(s)
  if (hm) {
    const d = new Date()
    d.setHours(Number(hm[1]), Number(hm[2]), 0, 0)
    if (d.getTime() <= Date.now()) d.setDate(d.getDate() + 1)
    return d.getTime()
  }
  const t = new Date(s.replace(/^(\d{4}-\d{2}-\d{2}) /, '$1T')).getTime()
  if (Number.isNaN(t)) throw new Error(`cannot read the date "${s}" (use ISO 8601, e.g. 2026-05-01T18:30 or 18:30)`)
  return t
}

// ---------------------------------------------------------------------------
// Persistent state: small JSON files in CLAUDE_BOT_DATA_DIR (a Docker volume
// that survives restarts and is never wiped). Falls back to memory only.
// ---------------------------------------------------------------------------

export const DATA_DIR = process.env.CLAUDE_BOT_DATA_DIR || '/var/lib/claude-bot'
let dataDirBroken = false

export function loadJson<T>(name: string, fallback: T): T {
  try {
    return JSON.parse(readFileSync(join(DATA_DIR, name), 'utf8')) as T
  } catch (err) {
    if ((err as NodeJS.ErrnoException).code !== 'ENOENT') {
      log(`${name} unreadable (${err}), starting empty`)
      try { renameSync(join(DATA_DIR, name), join(DATA_DIR, `${name}.corrupt-${Date.now()}`)) } catch {}
    }
    return fallback
  }
}

export function saveJson(name: string, data: unknown): void {
  if (dataDirBroken) return
  try {
    mkdirSync(DATA_DIR, { recursive: true, mode: 0o700 })
    const file = join(DATA_DIR, name)
    writeFileSync(`${file}.tmp`, JSON.stringify(data))
    renameSync(`${file}.tmp`, file)
  } catch (err) {
    dataDirBroken = true
    log(`cannot write ${DATA_DIR} (${err}): reminders, votes and scores are kept in memory only`)
  }
}

// ---------------------------------------------------------------------------
// Community managers: people an operator lets post on the bot's Instagram
// and change its profiles (/community-manager, extras/admin.ts). Discord user
// IDs and Instagram usernames, in DATA_DIR/community-managers.json, which the
// Instagram worker reads too. Read on every message: changes apply at once.
// ---------------------------------------------------------------------------

export type CommunityManagers = { discord: string[]; instagram: string[] }
export const CM_FILE = 'community-managers.json'

export function loadCommunityManagers(): CommunityManagers {
  const cm = loadJson<Partial<CommunityManagers>>(CM_FILE, {})
  return {
    discord: Array.isArray(cm.discord) ? cm.discord.map(String) : [],
    instagram: Array.isArray(cm.instagram) ? cm.instagram.map(u => String(u).toLowerCase().replace(/^@/, '')) : [],
  }
}

export function isCommunityManager(discordUserId: string): boolean {
  return loadCommunityManagers().discord.includes(discordUserId)
}
