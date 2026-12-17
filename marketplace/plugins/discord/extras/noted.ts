// claude-bot: the "Ton avis est noté" button. A message context-menu command
// (right-click or long-press a message > Apps > Ton avis est noté): the bot
// answers that message with "Ton avis est noté. 🗿", on its own, without a
// Claude turn. Only people who may talk to the bot in that channel can use
// it. Registered globally at startup (needs the applications.commands scope,
// included in the bot scope of current invites).

import { ApplicationCommandType, MessageFlags, type Interaction } from 'discord.js'
import { type Ctx, type Module, log } from './common.ts'

export const NOTED_COMMAND = 'Ton avis est noté'
export const NOTED_TEXT = 'Ton avis est noté. 🗿'

export function notedModule(ctx: Ctx): Module {
  return {
    tools: [],
    async call() {
      return null
    },

    async ready() {
      const app = ctx.client.application
      if (!app) return
      try {
        const existing = await app.commands.fetch()
        if (!existing.some(c => c.name === NOTED_COMMAND && c.type === ApplicationCommandType.Message)) {
          await app.commands.create({ name: NOTED_COMMAND, type: ApplicationCommandType.Message })
          log(`registered the "${NOTED_COMMAND}" message command`)
        }
      } catch (err) {
        log(`cannot register the "${NOTED_COMMAND}" command (${err}); re-invite the bot with the applications.commands scope`)
      }
    },

    async onInteraction(i: Interaction) {
      if (!i.isMessageContextMenuCommand() || i.commandName !== NOTED_COMMAND) return false
      if (!(await ctx.userAllowedIn(i.user.id, i.channelId, i.guildId))) {
        await i.reply({ content: "Tu n'as pas accès à ce bot.", flags: MessageFlags.Ephemeral }).catch(() => {})
        return true
      }
      // Answer as a plain reply from the bot to the target message, so it
      // reads like the bot spoke on its own; the (empty) command response
      // is ephemeral and removed at once.
      await i.deferReply({ flags: MessageFlags.Ephemeral }).catch(() => {})
      try {
        const ch = i.channel ?? (await ctx.client.channels.fetch(i.channelId))
        if (!ch || !('send' in ch)) throw new Error('channel is not sendable')
        const sent = await ch.send({
          content: NOTED_TEXT,
          reply: { messageReference: i.targetId, failIfNotExists: false },
          allowedMentions: { repliedUser: true, parse: [] },
        })
        ctx.noteSent(sent.id)
        await i.deleteReply().catch(() => {})
      } catch (err) {
        // DMs with someone else, or no Send Messages permission: answer the
        // command itself instead.
        await i.editReply({ content: NOTED_TEXT }).catch(() => {})
        log(`noted: ${err}`)
      }
      return true
    },
  }
}
