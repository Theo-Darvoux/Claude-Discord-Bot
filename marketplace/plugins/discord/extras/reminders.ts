// claude-bot: reminders and timers. Stored in CLAUDE_BOT_DATA_DIR, so they
// survive restarts; one missed while the bot was down fires as soon as it is
// back, marked late. A plain reminder is posted by the plugin itself (no
// Claude turn, no quota). With wake: true, Claude gets a <channel> event at
// the due time instead and does the task ("in 1 h, give me the weather").

import { type Ctx, type Module, text, newId, reqStr, optSnowflake, parseDuration, parseWhen, discordTime, loadJson, saveJson, log, safeLine } from './common.ts'

type Reminder = {
  id: string
  chat_id: string
  text: string
  due: number
  created: number
  creator_id?: string
  /** Who gets pinged. */
  user_ids: string[]
  reply_to?: string
  every?: number
  wake?: boolean
}

const FILE = 'reminders.json'
const MAX_PENDING = 300
const MAX_AHEAD = 400 * 24 * 3600_000
const MIN_EVERY = 5 * 60_000
const LATE_MS = 2 * 60_000

export function remindersModule(ctx: Ctx): Module {
  let reminders: Reminder[] = loadJson<Reminder[]>(FILE, [])
  const save = () => saveJson(FILE, reminders)
  let firing = false

  const describe = (r: Reminder) =>
    `- ${r.id}: ${discordTime(r.due)} (${new Date(r.due).toISOString()}) in chat ${r.chat_id}` +
    `${r.every ? `, repeats every ${Math.round(r.every / 60_000)} min` : ''}${r.wake ? ', wakes you' : ''}` +
    `${r.user_ids.length ? `, pings ${r.user_ids.map(u => `<@${u}>`).join(' ')}` : ''}: ${safeLine(r.text, 300)}`

  async function fire(r: Reminder, now: number): Promise<void> {
    const late = now - r.due > LATE_MS
    const ch = await ctx.fetchAllowedChannel(r.chat_id)
    if (r.wake) {
      ctx.notify(
        `[reminder ${r.id} is due${late ? ` (late: it was due ${new Date(r.due).toISOString()}, the bot was offline)` : ''}; set ${new Date(r.created).toISOString()}${r.creator_id ? ` by user ${r.creator_id}` : ''}. Do this now and post the result in this chat:] ${r.text}`,
        {
          chat_id: r.chat_id,
          message_id: r.reply_to ?? '',
          user: 'reminder',
          user_id: r.creator_id ?? '',
          ts: new Date(now).toISOString(),
          reminder_id: r.id,
          ...(r.creator_id && ctx.isOperator(r.creator_id) ? { operator: 'true' } : {}),
        },
      )
      return
    }
    const pings = r.user_ids.map(u => `<@${u}>`).join(' ')
    const sent = await ch.send({
      content: `⏰ ${pings ? `${pings} ` : ''}${r.text}${late ? `\n-# en retard : prévu ${discordTime(r.due)}` : ''}`.slice(0, 2000),
      allowedMentions: { users: r.user_ids, parse: [] },
      ...(r.reply_to ? { reply: { messageReference: r.reply_to, failIfNotExists: false } } : {}),
    })
    ctx.noteSent(sent.id)
  }

  return {
    tools: [
      {
        name: 'set_reminder',
        description:
          'Schedule a reminder or timer. At the due time the plugin posts "⏰ <pings> text" in chat_id by itself (no turn for you), or, with wake: true, sends you a <channel> event with the text as an instruction so you do the task then (fetch the weather, check a score, announce the end of a game round...). Give either in (a duration) or at (a date-time). Survives restarts. Returns the id and the due time as a Discord timestamp: put <t:UNIX:R> in your reply, Discord shows it as a live countdown in each reader\'s time zone.',
        inputSchema: {
          type: 'object',
          properties: {
            chat_id: { type: 'string', description: 'Where to post it (usually the chat_id of the request).' },
            text: { type: 'string', description: 'The reminder text (max 1500), or, with wake, the task to do.' },
            in: { type: 'string', description: 'Delay: 90s, 10m, 1h30, 2d, 1w...' },
            at: { type: 'string', description: 'Date-time: ISO 8601 (2026-05-01T18:30, no offset = Europe/Paris time), or HH:MM for the next occurrence.' },
            user_ids: { type: 'array', items: { type: 'string' }, description: 'People to ping (IDs). Usually the user_id of whoever asked.' },
            reply_to: { type: 'string', description: 'Optional message ID to reply to when it fires.' },
            every: { type: 'string', description: 'Repeat interval (min 5m), e.g. 1d for daily. Omit for a one-off.' },
            wake: { type: 'boolean', description: 'true: wake you to do the task instead of posting the text.' },
          },
          required: ['chat_id', 'text'],
        },
      },
      {
        name: 'list_reminders',
        description: 'List pending reminders, soonest first, optionally only those of one chat.',
        inputSchema: { type: 'object', properties: { chat_id: { type: 'string' } } },
      },
      {
        name: 'cancel_reminder',
        description: 'Cancel a pending reminder by its id (from set_reminder or list_reminders).',
        inputSchema: { type: 'object', properties: { id: { type: 'string' } }, required: ['id'] },
      },
    ],

    async call(name, args) {
      if (name === 'set_reminder') {
        const chat_id = String(args.chat_id ?? '')
        await ctx.fetchAllowedChannel(chat_id)
        const body = reqStr(args.text, 'text', 1500)
        const now = Date.now()
        const delay = parseDuration(args.in)
        const at = parseWhen(args.at)
        if ((delay === undefined) === (at === undefined)) throw new Error('give exactly one of in and at')
        const due = at ?? now + delay!
        if (due < now - 60_000) throw new Error(`${new Date(due).toISOString()} is in the past (now: ${new Date(now).toISOString()})`)
        if (due - now > MAX_AHEAD) throw new Error('more than 400 days ahead')
        const every = parseDuration(args.every)
        if (every !== undefined && every < MIN_EVERY) throw new Error('every must be at least 5 minutes')
        if (reminders.length >= MAX_PENDING) throw new Error(`already ${MAX_PENDING} pending reminders; cancel some first`)
        const user_ids = Array.isArray(args.user_ids)
          ? [...new Set(args.user_ids.map((u, i) => optSnowflake(u, `user_ids[${i}]`)).filter((u): u is string => !!u))].slice(0, 10)
          : []
        const reply_to = optSnowflake(args.reply_to, 'reply_to')
        const r: Reminder = {
          id: newId(), chat_id, text: body, due: Math.max(due, now + 1000), created: now,
          creator_id: user_ids[0], user_ids, reply_to, every, wake: Boolean(args.wake),
        }
        reminders.push(r)
        save()
        return text(`reminder ${r.id} set for ${discordTime(r.due)} = ${discordTime(r.due, 'R')} (${new Date(r.due).toISOString()}; now ${new Date(now).toISOString()})${r.every ? `, then every ${Math.round(r.every / 60_000)} min` : ''}`)
      }
      if (name === 'list_reminders') {
        const chat = args.chat_id ? String(args.chat_id) : ''
        const list = reminders.filter(r => !chat || r.chat_id === chat).sort((a, b) => a.due - b.due)
        return text(list.length ? `now ${new Date().toISOString()}\n${list.slice(0, 50).map(describe).join('\n')}` : 'no pending reminders')
      }
      if (name === 'cancel_reminder') {
        const id = String(args.id ?? '').trim()
        const r = reminders.find(x => x.id === id)
        if (!r) throw new Error(`no pending reminder ${id}`)
        await ctx.fetchAllowedChannel(r.chat_id)
        reminders = reminders.filter(x => x !== r)
        save()
        return text(`cancelled ${describe(r)}`)
      }
      return null
    },

    async tick() {
      if (firing) return
      firing = true
      try {
        const now = Date.now()
        const due = reminders.filter(r => r.due <= now)
        if (due.length === 0) return
        for (const r of due) {
          try {
            await fire(r, now)
          } catch (err) {
            log(`reminder ${r.id} failed: ${err}`)
          }
          if (r.every) {
            while (r.due <= now) r.due += r.every
          } else {
            reminders = reminders.filter(x => x !== r)
          }
        }
        save()
      } finally {
        firing = false
      }
    },
  }
}
