// claude-bot: get_bot_profile and edit_bot_profile, the bot's own Discord
// profile: username, avatar, banner, "About me" (the application's
// description), status and activity, and its nickname in one server.
//
// Only on the request of an operator or a community manager: the
// guard-account.py hook (PreToolUse) refuses edit_bot_profile otherwise.
// guard-reply.sh limits avatar and banner to /workspace, /tmp and the inboxes,
// as for the files of reply: the plugin reads them outside the sandbox.
//
// Discord forgets the status and activity when the bot reconnects, so they are
// saved in the data dir (botdata volume) and set again once the gateway is ready.

import { ActivityType, type PresenceData, type PresenceStatusData } from 'discord.js'
import { statSync } from 'fs'
import { type Ctx, type Module, type ToolResult, loadJson, log, saveJson, snowflake, text } from './common.ts'

const PRESENCE_FILE = 'presence.json'
const MAX_IMAGE_BYTES = 10 * 1024 * 1024
const STATUSES = ['online', 'idle', 'dnd', 'invisible']
const ACTIVITIES: Record<string, ActivityType> = {
  playing: ActivityType.Playing,
  listening: ActivityType.Listening,
  watching: ActivityType.Watching,
  competing: ActivityType.Competing,
  custom: ActivityType.Custom,
}

type SavedPresence = { status?: string; activity_type?: string; activity?: string }

function loadPresence(): SavedPresence {
  return loadJson<SavedPresence>(PRESENCE_FILE, {})
}

function presenceData(p: SavedPresence): PresenceData {
  const type = ACTIVITIES[p.activity_type ?? 'custom'] ?? ActivityType.Custom
  const activities = p.activity
    ? [type === ActivityType.Custom ? { name: 'Custom Status', state: p.activity, type } : { name: p.activity, type }]
    : []
  return { status: (p.status ?? 'online') as PresenceStatusData, activities }
}

function image(v: unknown, field: string): string | null {
  const s = String(v)
  if (s === '' || s === 'none') return null // remove it
  if (!s.startsWith('/')) throw new Error(`${field} must be an absolute file path, or "none" to remove it`)
  if (!/\.(png|jpe?g|gif|webp)$/i.test(s)) throw new Error(`${field} must be a .png, .jpg, .gif or .webp image`)
  const size = statSync(s).size
  if (size > MAX_IMAGE_BYTES) throw new Error(`${field} is larger than 10 MB`)
  return s
}

export function profileModule(ctx: Ctx): Module {
  const describe = async (): Promise<string> => {
    const u = ctx.client.user
    if (!u) throw new Error('not connected to Discord yet')
    const fresh = await u.fetch(true).catch(() => u)
    const app = await ctx.client.application?.fetch().catch(() => null)
    const p = loadPresence()
    return [
      `username: ${fresh.username} (id ${fresh.id})`,
      `avatar: ${fresh.displayAvatarURL({ size: 512 })}`,
      `banner: ${fresh.bannerURL({ size: 1024 }) ?? '(none)'}`,
      `about me: ${app?.description || '(empty)'}`,
      `status: ${p.status ?? 'online'}`,
      `activity: ${p.activity ? `${p.activity_type ?? 'custom'}: ${p.activity}` : '(none)'}`,
    ].join('\n')
  }

  return {
    tools: [
      {
        name: 'get_bot_profile',
        description: "The bot's own Discord profile: username, avatar, banner, About me, status and activity.",
        inputSchema: { type: 'object', properties: {} },
      },
      {
        name: 'edit_bot_profile',
        description:
          "Change the bot's own Discord profile. Give only the fields to change. " +
          'username: 2-32 characters, Discord allows 2 changes per hour. ' +
          'avatar / banner: absolute path to an image in /workspace, /tmp or the inbox (.png .jpg .gif .webp, 10 MB max), or "none" to remove it. ' +
          'about_me: the profile\'s About me (400 characters max, Markdown). ' +
          'status: online, idle, dnd or invisible. activity: the text under the name ("" removes it), with activity_type playing, listening, watching, competing or custom (default custom: the text as is). ' +
          'guild_id + nickname: the bot\'s nickname in that server ("" removes it). ' +
          'Operators and community managers only (operator="true" or community_manager="true"): refused otherwise.',
        inputSchema: {
          type: 'object',
          properties: {
            username: { type: 'string' },
            avatar: { type: 'string' },
            banner: { type: 'string' },
            about_me: { type: 'string' },
            status: { type: 'string', enum: STATUSES },
            activity: { type: 'string' },
            activity_type: { type: 'string', enum: Object.keys(ACTIVITIES) },
            guild_id: { type: 'string' },
            nickname: { type: 'string' },
          },
        },
      },
    ],

    async ready() {
      const p = loadPresence()
      if (p.status || p.activity) {
        const data = presenceData(p)
        ctx.client.options.presence = data // kept on reconnects
        ctx.client.user?.setPresence(data)
      }
    },

    async call(name, args): Promise<ToolResult | null> {
      if (name === 'get_bot_profile') return text(await describe())
      if (name !== 'edit_bot_profile') return null
      const u = ctx.client.user
      if (!u) throw new Error('not connected to Discord yet')
      const done: string[] = []

      if (args.username !== undefined) {
        const name = String(args.username).trim()
        if (name.length < 2 || name.length > 32) throw new Error('username must be 2-32 characters')
        await u.setUsername(name)
        done.push(`username: ${name}`)
      }
      if (args.avatar !== undefined) {
        const f = image(args.avatar, 'avatar')
        await u.setAvatar(f)
        done.push(f ? 'avatar changed' : 'avatar removed')
      }
      if (args.banner !== undefined) {
        const f = image(args.banner, 'banner')
        await u.setBanner(f)
        done.push(f ? 'banner changed' : 'banner removed')
      }
      if (args.about_me !== undefined) {
        const about = String(args.about_me)
        if (about.length > 400) throw new Error('about_me is longer than 400 characters')
        if (!ctx.client.application) throw new Error('application not loaded yet')
        await ctx.client.application.edit({ description: about })
        done.push('About me updated')
      }
      if (args.status !== undefined || args.activity !== undefined || args.activity_type !== undefined) {
        const p = loadPresence()
        if (args.status !== undefined) {
          const s = String(args.status)
          if (!STATUSES.includes(s)) throw new Error(`status must be one of ${STATUSES.join(', ')}`)
          p.status = s
        }
        if (args.activity_type !== undefined) {
          const t = String(args.activity_type)
          if (!(t in ACTIVITIES)) throw new Error(`activity_type must be one of ${Object.keys(ACTIVITIES).join(', ')}`)
          p.activity_type = t
        }
        if (args.activity !== undefined) {
          const a = String(args.activity)
          if (a.length > 128) throw new Error('activity is longer than 128 characters')
          p.activity = a || undefined
        }
        const data = presenceData(p)
        ctx.client.options.presence = data
        u.setPresence(data)
        saveJson(PRESENCE_FILE, p)
        done.push(`status: ${p.status ?? 'online'}, activity: ${p.activity ? `${p.activity_type ?? 'custom'}: ${p.activity}` : 'none'}`)
      }
      if (args.nickname !== undefined) {
        const guildId = snowflake(args.guild_id, 'guild_id')
        const nick = String(args.nickname)
        if (nick.length > 32) throw new Error('nickname is longer than 32 characters')
        const guild = await ctx.client.guilds.fetch(guildId).catch(() => {
          throw new Error(`the bot is not in server ${guildId}`)
        })
        await guild.members.me?.setNickname(nick || null)
        done.push(`nickname in ${guild.name}: ${nick || '(removed)'}`)
      }
      if (!done.length) throw new Error('give at least one field to change')
      log(`bot profile edited: ${done.join('; ')}`)
      return text('done: ' + done.join('; '))
    },
  }
}
