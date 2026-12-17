// claude-bot: search_messages, a search over a whole server's history.
//
// Uses Discord's guild message search (GET /guilds/{id}/messages/search),
// the same index as the search bar: every channel, back to the first
// message, nothing stored here. Results from channels the bot may not use
// (not in access.json) are dropped. If Discord refuses the endpoint to this
// bot, it falls back to scanning recent history channel by channel.

import { DiscordAPIError, type Message } from 'discord.js'
import { type Ctx, type Module, text, snowflake, optSnowflake, snowflakeAt, parseWhen, log } from './common.ts'

type ApiMessage = {
  id: string
  channel_id: string
  content: string
  timestamp: string
  author: { id: string; username: string; global_name?: string | null; bot?: boolean }
  attachments?: { filename: string }[]
  embeds?: { title?: string; description?: string }[]
  message_reference?: { message_id?: string }
  hit?: boolean
}
type SearchResult = { total_results?: number; messages?: (ApiMessage | ApiMessage[])[]; code?: number; retry_after?: number; documents_indexed?: number }

const HAS = ['link', 'embed', 'file', 'image', 'video', 'sound', 'sticker', 'poll', 'snapshot'] as const
const FALLBACK_BUDGET = 40 // pages of 100 messages
let nativeUnavailable = false

function line(m: { id: string; channel_id: string; ts: string; author: string; text: string; extra: string[] }, chName: string): string {
  const body = m.text.replace(/[\r\n]+/g, ' ⏎ ').slice(0, 600)
  return `[${m.ts}] #${chName} (chat ${m.channel_id}) ${m.author}: ${body}  (id: ${[m.id, ...m.extra].join(', ')})`
}

function fromApi(m: ApiMessage) {
  const extra: string[] = []
  if (m.message_reference?.message_id) extra.push(`reply to ${m.message_reference.message_id}`)
  if (m.attachments?.length) extra.push(`+${m.attachments.length}att`)
  const parts = [m.content]
  for (const e of (m.embeds ?? []).slice(0, 2)) {
    const t = [e.title, e.description].filter(Boolean).join(' — ')
    if (t) parts.push(`[embed: ${t.slice(0, 200)}]`)
  }
  return {
    id: m.id, channel_id: m.channel_id, ts: m.timestamp,
    author: `${m.author.global_name ?? m.author.username} (@${m.author.username}, user ${m.author.id}${m.author.bot ? ', bot' : ''})`,
    text: parts.filter(Boolean).join(' '), extra,
  }
}

function fromMessage(m: Message) {
  const extra: string[] = []
  if (m.reference?.messageId) extra.push(`reply to ${m.reference.messageId}`)
  if (m.attachments.size) extra.push(`+${m.attachments.size}att`)
  return {
    id: m.id, channel_id: m.channelId, ts: m.createdAt.toISOString(),
    author: `${m.member?.displayName ?? m.author.displayName} (@${m.author.username}, user ${m.author.id})`,
    text: m.content, extra,
  }
}

export function historyModule(ctx: Ctx): Module {
  /** Channel name if the bot may use it, else null. */
  async function usable(channelId: string, cache: Map<string, string | null>): Promise<string | null> {
    if (cache.has(channelId)) return cache.get(channelId)!
    let name: string | null = null
    try {
      const ch = await ctx.fetchAllowedChannel(channelId)
      name = ch.name ?? channelId
    } catch {}
    cache.set(channelId, name)
    return name
  }

  async function native(guildId: string, args: Record<string, unknown>, limit: number, offset: number): Promise<string> {
    const q = new URLSearchParams()
    if (args.query) q.set('content', String(args.query).slice(0, 1024))
    const author = optSnowflake(args.author_id, 'author_id')
    if (author) q.append('author_id', author)
    const mention = optSnowflake(args.mentions, 'mentions')
    if (mention) q.append('mentions', mention)
    const channel = optSnowflake(args.channel_id, 'channel_id')
    if (channel) q.append('channel_id', channel)
    if (args.has) {
      const has = String(args.has)
      if (!(HAS as readonly string[]).includes(has)) throw new Error(`has must be one of ${HAS.join(', ')}`)
      q.append('has', has)
    }
    const after = parseWhen(args.after)
    const before = parseWhen(args.before)
    if (after) q.set('min_id', snowflakeAt(after))
    if (before) q.set('max_id', snowflakeAt(before))
    const sort = String(args.sort ?? 'newest')
    if (sort === 'relevance') q.set('sort_by', 'relevance')
    else {
      q.set('sort_by', 'timestamp')
      q.set('sort_order', sort === 'oldest' ? 'asc' : 'desc')
    }
    q.set('limit', String(limit))
    if (offset) q.set('offset', String(offset))

    const res = (await ctx.client.rest.get(`/guilds/${guildId}/messages/search`, { query: q })) as SearchResult
    if (!res.messages) {
      return `Discord is still indexing this server${res.documents_indexed ? ` (${res.documents_indexed} messages so far)` : ''}; try again in ${Math.ceil(res.retry_after ?? 10)} s.`
    }
    const cache = new Map<string, string | null>()
    const out: string[] = []
    let hidden = 0
    for (const entry of res.messages) {
      const m = Array.isArray(entry) ? entry.find(x => x.hit) ?? entry[0] : entry
      if (!m) continue
      const name = await usable(m.channel_id, cache)
      if (name === null) {
        hidden++
        continue
      }
      out.push(line(fromApi(m), name))
    }
    const total = res.total_results ?? out.length
    const head = `${total} result(s) in total, showing ${offset + 1}-${offset + res.messages.length}${hidden ? ` (${hidden} hidden: channels the bot may not use)` : ''}.` +
      (total > offset + res.messages.length ? ` More: call again with offset ${offset + res.messages.length}.` : '')
    return `${head}\n${out.join('\n') || '(nothing visible)'}`
  }

  async function scan(guildId: string, args: Record<string, unknown>, limit: number): Promise<string> {
    const guild = ctx.client.guilds.cache.get(guildId)
    if (!guild) throw new Error(`the bot is not in server ${guildId}`)
    const query = String(args.query ?? '').toLowerCase()
    const author = optSnowflake(args.author_id, 'author_id')
    const after = parseWhen(args.after)
    const before = parseWhen(args.before)
    const only = optSnowflake(args.channel_id, 'channel_id')
    const channels: any[] = []
    for (const c of guild.channels.cache.values()) {
      if (only && c.id !== only) continue
      if (!('messages' in c)) continue
      try { channels.push(await ctx.fetchAllowedChannel(c.id)) } catch {}
    }
    const found: ReturnType<typeof fromMessage>[] = []
    const names = new Map<string, string>()
    let budget = FALLBACK_BUDGET
    let scanned = 0
    const cursors = new Map<string, string | undefined>(channels.map(c => [c.id, before ? snowflakeAt(before) : undefined]))
    // Round-robin over channels, newest first, until enough hits or budget.
    while (budget > 0 && found.length < limit && cursors.size > 0) {
      for (const ch of channels) {
        if (!cursors.has(ch.id) || budget <= 0) continue
        budget--
        const page = await ch.messages.fetch({ limit: 100, ...(cursors.get(ch.id) ? { before: cursors.get(ch.id) } : {}) }).catch(() => null)
        const msgs: Message[] = page ? [...page.values()] : []
        scanned += msgs.length
        if (msgs.length < 100) cursors.delete(ch.id)
        else cursors.set(ch.id, msgs[msgs.length - 1]!.id)
        for (const m of msgs) {
          if (after && m.createdTimestamp < after) { cursors.delete(ch.id); break }
          if (author && m.author.id !== author) continue
          if (query && !m.content.toLowerCase().includes(query)) continue
          names.set(m.channelId, ch.name)
          found.push(fromMessage(m))
        }
      }
    }
    found.sort((a, b) => (a.ts < b.ts ? 1 : -1))
    return `Discord's search is not available to this bot: scanned the ${scanned} most recent messages of ${channels.length} channel(s) instead (substring match). ${found.length} hit(s)${cursors.size ? '; older messages were not scanned, narrow with channel_id / before' : ''}.\n` +
      (found.slice(0, limit).map(m => line(m, names.get(m.channel_id) ?? '?')).join('\n') || '(nothing)')
  }

  return {
    tools: [{
      name: 'search_messages',
      description:
        "Search a server's whole message history, like Discord's search bar: every usable channel, back to the very first message. Use it whenever someone refers to something said before (\"tu te rappelles\", \"ce qu'il a dit sur X\", \"le lien de l'autre jour\", \"qui a parlé de Y\") instead of asking them. Filters combine: query (words in the message), author_id, mentions, channel_id, has, after/before. Returns up to 25 messages with chat and message IDs; open the context around one with fetch_messages(channel, around: id).",
      inputSchema: {
        type: 'object',
        properties: {
          guild_id: { type: 'string', description: 'Server to search (guild_id of the message).' },
          query: { type: 'string', description: 'Words to find. Optional if other filters are set.' },
          author_id: { type: 'string', description: 'Only messages by this user (ID or <@mention>).' },
          mentions: { type: 'string', description: 'Only messages mentioning this user.' },
          channel_id: { type: 'string', description: 'Only this channel.' },
          has: { type: 'string', enum: [...HAS], description: 'Only messages that contain this.' },
          after: { type: 'string', description: 'ISO date: only messages after it.' },
          before: { type: 'string', description: 'ISO date: only messages before it.' },
          sort: { type: 'string', enum: ['newest', 'oldest', 'relevance'], description: 'Default newest.' },
          limit: { type: 'number', description: '1 to 25, default 25.' },
          offset: { type: 'number', description: 'Skip this many results (paging).' },
        },
        required: ['guild_id'],
      },
    }],

    async call(name, args) {
      if (name !== 'search_messages') return null
      const guildId = snowflake(args.guild_id, 'guild_id')
      if (!ctx.client.guilds.cache.has(guildId)) throw new Error(`the bot is not in server ${guildId}`)
      const limit = Math.max(1, Math.min(Number(args.limit) || 25, 25))
      const offset = Math.max(0, Math.min(Number(args.offset) || 0, 9975))
      if (!nativeUnavailable) {
        try {
          return text(await native(guildId, args, limit, offset))
        } catch (err) {
          if (!(err instanceof DiscordAPIError)) throw err
          const botsRefused = Number(err.code) === 20001 || err.status === 404
          if (!botsRefused && err.status !== 403) throw err
          // 20001 "Bots cannot use this endpoint": never try again this run.
          // 403 Missing Access / Permissions: scan this time only.
          if (botsRefused) nativeUnavailable = true
          log(`search_messages: native search refused (${err.status} ${err.code} ${err.message}), scanning instead`)
        }
      }
      return text(await scan(guildId, args, limit))
    },
  }
}
