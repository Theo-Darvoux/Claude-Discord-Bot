// claude-bot: send_dm, a private message to one person, with optional files.
// guard-reply.sh (PreToolUse hook) limits files to /workspace, /tmp and the
// inbox, as for reply: the plugin reads them outside the sandbox. Discord only
// lets a bot DM someone who shares a server with it and accepts DMs from
// server members. Rate-limited in memory, per recipient and overall, so a
// prompt cannot turn the bot into a DM spammer. Answers from the recipient
// reach Claude only if they are in DISCORD_ALLOWED_USERS (the DM gate in
// server.ts is unchanged); the tool result says so.

import { statSync } from 'fs'
import { type Ctx, type Module, type ToolResult, log, reqStr, snowflake, text } from './common.ts'

const PER_USER_MAX = 5
const GLOBAL_MAX = 20
const WINDOW_MS = 60 * 60_000
const MAX_FILES = 10
const MAX_FILE_BYTES = 25 * 1024 * 1024

const sent: { userId: string; at: number }[] = []

function checkRate(userId: string): void {
  const now = Date.now()
  while (sent.length && now - sent[0]!.at > WINDOW_MS) sent.shift()
  if (sent.length >= GLOBAL_MAX) throw new Error(`rate limit: ${GLOBAL_MAX} DMs per hour in total`)
  if (sent.filter(s => s.userId === userId).length >= PER_USER_MAX) {
    throw new Error(`rate limit: ${PER_USER_MAX} DMs per hour to the same person`)
  }
}

export function dmModule(ctx: Ctx): Module {
  return {
    tools: [
      {
        name: 'send_dm',
        description:
          'Send a private message (DM) to one person. Pass user_id (an ID or a <@mention>; find people with get_user), text (2000 characters max) and/or files (absolute paths in /workspace or /tmp, or downloaded attachments; max 10, 25 MB each). ' +
          `Limited to ${PER_USER_MAX} DMs per person and ${GLOBAL_MAX} in total per hour. ` +
          'Discord refuses it when the person shares no server with the bot or blocks DMs from server members. ' +
          'Their answers reach you only if they are a bot operator.',
        inputSchema: {
          type: 'object',
          properties: {
            user_id: { type: 'string' },
            text: { type: 'string' },
            files: {
              type: 'array',
              items: { type: 'string' },
              description: 'Absolute file paths to attach (images, videos, etc.).',
            },
          },
          required: ['user_id'],
        },
      },
    ],

    async call(name, args): Promise<ToolResult | null> {
      if (name !== 'send_dm') return null
      const userId = snowflake(args.user_id, 'user_id')
      const files = Array.isArray(args.files) ? args.files.map(f => String(f)) : []
      if (files.length > MAX_FILES) throw new Error(`Discord allows max ${MAX_FILES} attachments per message`)
      for (const f of files) {
        if (!f.startsWith('/')) throw new Error(`file path must be absolute: ${f}`)
        const size = statSync(f).size
        if (size > MAX_FILE_BYTES) throw new Error(`file too large: ${f} (${(size / 1048576).toFixed(1)} MB, max 25 MB)`)
      }
      const body = files.length && (args.text === undefined || args.text === '') ? '' : reqStr(args.text, 'text', 2000)
      if (userId === ctx.client.user?.id) throw new Error('cannot DM yourself')
      const user = await ctx.client.users.fetch(userId).catch(() => {
        throw new Error(`no Discord user ${userId}`)
      })
      if (user.bot) throw new Error('cannot DM a bot')
      checkRate(userId)
      let msg
      try {
        msg = await user.send({ ...(body ? { content: body } : {}), ...(files.length ? { files } : {}), allowedMentions: { parse: [] } })
      } catch (err) {
        const code = (err as { code?: number }).code
        if (code === 50007) throw new Error(`${user.username} does not accept DMs from the bot (no shared server, or DMs closed)`)
        throw err
      }
      sent.push({ userId, at: Date.now() })
      ctx.noteSent(msg.id)
      log(`DM sent to ${userId}`)
      const canAnswer = ctx.isOperator(userId)
        ? 'Their answers in that DM reach you.'
        : 'They are not an operator: their answers in that DM will not reach you.'
      return text(`sent to ${user.username} (dm channel: ${msg.channelId}, id: ${msg.id}). ${canAnswer}`)
    },
  }
}
