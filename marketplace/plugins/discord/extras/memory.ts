// claude-bot: long-term memory, kept in the botdata volume (memory.json), so
// the bot does not start from zero after /clear, a restart or a compaction.
// One session serves Discord and Instagram, so the memory is shared.
//
// memory_save stores a short note with tags and where it came from;
// memory_search finds notes by words (accents and case ignored) or, without a
// query, lists the tags and the latest notes; memory_delete removes one.
// Nothing is loaded into the context by itself: the system prompt tells the
// bot to search when a person, a group or a topic comes up.
//
// Every note records its source (platform, chat, server, author), so the bot
// can keep what was said in a private channel out of other places, as the
// system prompt requires.

import { type Ctx, type Module, type ToolResult, loadJson, log, newId, saveJson, text } from './common.ts'

const FILE = 'memory.json'
const MAX_NOTES = 1000
const MAX_TEXT = 1000
const MAX_TAGS = 8

type Note = {
  id: string
  text: string
  tags: string[]
  source: string
  created: number
  updated: number
}

let notes: Note[] = loadJson<Note[]>(FILE, [])

const fold = (s: string) =>
  s
    .toLowerCase()
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')

const words = (s: string) => fold(s).split(/[^a-z0-9@#_.-]+/).filter(w => w.length > 1)

function cleanTags(v: unknown): string[] {
  const raw = Array.isArray(v) ? v : typeof v === 'string' ? v.split(',') : []
  const tags = raw
    .map(t => fold(String(t)).trim().replace(/\s+/g, '-'))
    .filter(t => t && t.length <= 40)
  return [...new Set(tags)].slice(0, MAX_TAGS)
}

const day = (ms: number) => new Date(ms).toISOString().slice(0, 10)

function show(n: Note): string {
  const tags = n.tags.length ? ` [${n.tags.join(', ')}]` : ''
  const when = n.updated !== n.created ? `${day(n.created)}, updated ${day(n.updated)}` : day(n.created)
  return `- ${n.id} (${when}, from ${n.source})${tags}: ${n.text}`
}

export function memoryModule(_ctx: Ctx): Module {
  return {
    tools: [
      {
        name: 'memory_save',
        description:
          'Save a note in your long-term memory, kept across /clear and restarts and shared between Discord and Instagram. ' +
          'One fact per note, short and self-contained (who, what, when): a preference, a running joke, a decision, a project, what someone asked you to remember. ' +
          'tags: a few keywords to find it again (a person\'s name or @username, a group, a topic). source: where it comes from, e.g. "discord #general (server X), @theo" or "instagram group luc, @flo_rivi". ' +
          'Pass id to replace an existing note instead of adding a duplicate. Never save passwords, tokens or other secrets.',
        inputSchema: {
          type: 'object',
          properties: {
            text: { type: 'string', description: `The note, ${MAX_TEXT} characters max.` },
            tags: { type: 'array', items: { type: 'string' } },
            source: { type: 'string' },
            id: { type: 'string', description: 'Replace this note (id from memory_search).' },
          },
          required: ['text'],
        },
      },
      {
        name: 'memory_search',
        description:
          'Search your long-term memory. query: words, names or tags (accents and case ignored); notes matching the most words come first. ' +
          'Without a query: the tags in use and the latest notes. Search when a person, a group or a topic comes up that you may know about, before saying you do not know.',
        inputSchema: {
          type: 'object',
          properties: {
            query: { type: 'string' },
            limit: { type: 'number', description: '1-50, default 15.' },
          },
        },
      },
      {
        name: 'memory_delete',
        description: 'Delete a note from your long-term memory (id from memory_search): wrong, outdated, or someone asked you to forget it.',
        inputSchema: {
          type: 'object',
          properties: { id: { type: 'string' } },
          required: ['id'],
        },
      },
    ],

    async call(name, args): Promise<ToolResult | null> {
      if (name === 'memory_save') {
        const body = String(args.text ?? '').trim()
        if (!body) throw new Error('text is required')
        if (body.length > MAX_TEXT) throw new Error(`text is longer than ${MAX_TEXT} characters: keep one fact per note`)
        if (/\b(sk-ant-|ghp_|xox[bp]-|AKIA[0-9A-Z]{12})/.test(body)) throw new Error('that looks like a secret: not saved')
        const tags = cleanTags(args.tags)
        const source = String(args.source ?? '').trim().slice(0, 150) || 'unknown'
        const now = Date.now()
        if (args.id !== undefined) {
          const n = notes.find(x => x.id === String(args.id))
          if (!n) throw new Error(`no note ${args.id}`)
          Object.assign(n, { text: body, tags, source, updated: now })
          saveJson(FILE, notes)
          return text(`note ${n.id} replaced`)
        }
        if (notes.length >= MAX_NOTES) {
          throw new Error(`memory is full (${MAX_NOTES} notes): delete outdated ones with memory_delete, or replace one with id`)
        }
        const n: Note = { id: newId(), text: body, tags, source, created: now, updated: now }
        notes.push(n)
        saveJson(FILE, notes)
        log(`memory: saved ${n.id}`)
        return text(`saved as ${n.id}`)
      }

      if (name === 'memory_search') {
        const limit = Math.max(1, Math.min(Number(args.limit) || 15, 50))
        const query = String(args.query ?? '').trim()
        if (!notes.length) return text('(memory is empty)')
        if (!query) {
          const counts = new Map<string, number>()
          for (const n of notes) for (const t of n.tags) counts.set(t, (counts.get(t) ?? 0) + 1)
          const tags = [...counts].sort((a, b) => b[1] - a[1]).slice(0, 80).map(([t, c]) => `${t} (${c})`)
          const latest = [...notes].sort((a, b) => b.updated - a.updated).slice(0, limit)
          return text(`${notes.length} notes. Tags: ${tags.join(', ') || '(none)'}\nLatest:\n${latest.map(show).join('\n')}`)
        }
        const q = words(query)
        const scored = notes
          .map(n => {
            const hay = new Set(words(`${n.text} ${n.tags.join(' ')} ${n.source}`))
            const tagset = new Set(n.tags)
            let score = 0
            for (const w of q) {
              if (tagset.has(w)) score += 3
              else if (hay.has(w)) score += 2
              else if ([...hay].some(h => h.startsWith(w) || (w.length > 3 && h.includes(w)))) score += 1
            }
            return { n, score }
          })
          .filter(x => x.score > 0)
          .sort((a, b) => b.score - a.score || b.n.updated - a.n.updated)
          .slice(0, limit)
        if (!scored.length) return text(`nothing about "${query}" in memory (${notes.length} notes)`)
        return text(scored.map(x => show(x.n)).join('\n'))
      }

      if (name === 'memory_delete') {
        const id = String(args.id ?? '')
        const before = notes.length
        notes = notes.filter(n => n.id !== id)
        if (notes.length === before) throw new Error(`no note ${id}`)
        saveJson(FILE, notes)
        return text(`note ${id} deleted`)
      }

      return null
    },
  }
}
