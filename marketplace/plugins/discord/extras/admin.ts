// claude-bot: operator slash commands.
//   /model haiku|sonnet  switch the bot's Claude model;
//   /clear               start a fresh conversation;
//   /community-manager   give or take back the community manager role (post on
//                        the bot's Instagram, change its profiles), no restart.
// /model and /clear restart Claude: the choice of model is saved to DATA_DIR/model, which
// entrypoint.sh reads at startup, then Claude (PID 1 of the container) gets
// SIGTERM and exits, and Docker restarts the container (restart:
// unless-stopped) with an empty context. Only operators (DISCORD_ALLOWED_USERS)
// may use them. Registered globally at startup, like the noted command.

import { ApplicationCommandOptionType, ApplicationCommandType, MessageFlags, type Interaction } from 'discord.js'
import { readFileSync, writeFileSync, mkdirSync } from 'fs'
import { join } from 'path'
import { type Ctx, type Module, CM_FILE, DATA_DIR, loadCommunityManagers, log, saveJson, snowflake, text } from './common.ts'

// Keep in sync with entrypoint.sh and availableModels in managed-settings.json.
const MODELS: Record<string, { id: string; label: string }> = {
  haiku: { id: 'claude-haiku-5-5', label: 'Haiku 5.5' },
  sonnet: { id: 'claude-sonnet-5-5', label: 'Sonnet 5.5' },
}
const DEFAULT_MODEL = 'sonnet'
const MODEL_FILE = join(DATA_DIR, 'model')

const COMMANDS = [
  {
    name: 'model',
    description: 'Change le modèle Claude du bot (redémarre la conversation)',
    type: ApplicationCommandType.ChatInput,
    options: [
      {
        name: 'modele',
        description: 'Modèle à utiliser',
        type: ApplicationCommandOptionType.String,
        required: true,
        choices: Object.entries(MODELS).map(([value, m]) => ({ name: m.label, value })),
      },
    ],
  },
  {
    name: 'clear',
    description: 'Vide la conversation du bot (redémarre Claude)',
    type: ApplicationCommandType.ChatInput,
  },
  {
    name: 'community-manager',
    description: 'Donne ou retire le rôle community manager (poster sur Instagram, modifier les profils du bot)',
    type: ApplicationCommandType.ChatInput,
    options: [
      {
        name: 'ajouter',
        description: 'Donner le rôle à une personne (Discord et/ou Instagram)',
        type: ApplicationCommandOptionType.Subcommand,
        options: [
          { name: 'discord', description: 'Son compte Discord', type: ApplicationCommandOptionType.User, required: false },
          { name: 'instagram', description: "Son nom d'utilisateur Instagram", type: ApplicationCommandOptionType.String, required: false },
        ],
      },
      {
        name: 'retirer',
        description: 'Retirer le rôle à une personne',
        type: ApplicationCommandOptionType.Subcommand,
        options: [
          { name: 'discord', description: 'Son compte Discord', type: ApplicationCommandOptionType.User, required: false },
          { name: 'instagram', description: "Son nom d'utilisateur Instagram", type: ApplicationCommandOptionType.String, required: false },
        ],
      },
      { name: 'liste', description: 'Voir qui a le rôle', type: ApplicationCommandOptionType.Subcommand },
    ],
  },
]

async function communityManagerCommand(i: import('discord.js').ChatInputCommandInteraction): Promise<void> {
  const sub = i.options.getSubcommand(true)
  const cm = loadCommunityManagers()
  const reply = (content: string) => i.reply({ content, flags: MessageFlags.Ephemeral, allowedMentions: { parse: [] } }).catch(() => {})
  if (sub === 'liste') {
    const d = cm.discord.map(id => `<@${id}>`).join(', ') || 'personne'
    const g = cm.instagram.map(u => `@${u}`).join(', ') || 'personne'
    await reply(`Community managers\nDiscord : ${d}\nInstagram : ${g}`)
    return
  }
  const user = i.options.getUser('discord')
  const raw = i.options.getString('instagram')
  const ig = raw ? cleanIg(raw) : null
  if (!user && !ig) {
    await reply('Donne un compte Discord et/ou un nom Instagram.')
    return
  }
  if (raw && !ig) {
    await reply(`« ${raw} » n'est pas un nom d'utilisateur Instagram.`)
    return
  }
  const done: string[] = []
  if (sub === 'ajouter') {
    if (user && !cm.discord.includes(user.id)) cm.discord.push(user.id)
    if (ig && !cm.instagram.includes(ig)) cm.instagram.push(ig)
  } else {
    if (user) cm.discord = cm.discord.filter(id => id !== user.id)
    if (ig) cm.instagram = cm.instagram.filter(u => u !== ig)
  }
  if (user) done.push(`<@${user.id}>`)
  if (ig) done.push(`@${ig} (Instagram)`)
  saveJson(CM_FILE, cm)
  log(`community managers: ${sub} ${done.join(', ')} by ${i.user.id}`)
  await reply(
    sub === 'ajouter'
      ? `${done.join(' et ')} peut maintenant poster sur le compte Instagram du bot et modifier ses profils 🗿`
      : `${done.join(' et ')} n'est plus community manager.`,
  )
}

function currentModel(): string {
  try {
    const id = readFileSync(MODEL_FILE, 'utf8').trim()
    const key = Object.keys(MODELS).find(k => MODELS[k]!.id === id)
    if (key) return key
  } catch {}
  return DEFAULT_MODEL
}

function restartClaude(): void {
  // Leave time for the interaction reply to reach Discord.
  setTimeout(() => {
    log('restarting Claude (SIGTERM to PID 1)')
    try {
      process.kill(1, 'SIGTERM')
    } catch (err) {
      log(`cannot restart Claude: ${err}`)
    }
  }, 1500)
}

function cleanIg(raw: string): string | null {
  const ig = raw.trim().toLowerCase().replace(/^@/, '').replace(/^https?:\/\/(www\.)?instagram\.com\//, '').replace(/\/.*$/, '')
  return /^[a-z0-9_.]{1,30}$/.test(ig) ? ig : null
}

export function adminModule(ctx: Ctx): Module {
  return {
    tools: [
      {
        name: 'community_managers',
        description:
          'Give (add) or take back (remove) the community manager role, or list who has it. A community manager may ask you to post on the bot\'s Instagram (posts, stories), delete or edit those posts, and change the bot\'s Instagram and Discord profiles; nothing else. ' +
          'Give discord_user_id (an ID or <@mention>) and/or instagram_username. add and remove: operators only (operator="true"), refused otherwise; list: anyone.',
        inputSchema: {
          type: 'object',
          properties: {
            action: { type: 'string', enum: ['add', 'remove', 'list'] },
            discord_user_id: { type: 'string' },
            instagram_username: { type: 'string' },
          },
          required: ['action'],
        },
      },
    ],
    async call(name, args) {
      if (name !== 'community_managers') return null
      const cm = loadCommunityManagers()
      const action = String(args.action ?? '')
      if (action === 'list') {
        const d = cm.discord.map(id => `<@${id}> (${id})`).join(', ') || 'nobody'
        const g = cm.instagram.map(u => `@${u}`).join(', ') || 'nobody'
        return text(`Community managers. Discord: ${d}. Instagram: ${g}.`)
      }
      if (action !== 'add' && action !== 'remove') throw new Error('action must be add, remove or list')
      const userId = args.discord_user_id ? snowflake(args.discord_user_id, 'discord_user_id') : null
      const ig = args.instagram_username ? cleanIg(String(args.instagram_username)) : null
      if (args.instagram_username && !ig) throw new Error('instagram_username is not an Instagram username')
      if (!userId && !ig) throw new Error('give discord_user_id and/or instagram_username')
      if (action === 'add') {
        if (userId && !cm.discord.includes(userId)) cm.discord.push(userId)
        if (ig && !cm.instagram.includes(ig)) cm.instagram.push(ig)
      } else {
        if (userId) cm.discord = cm.discord.filter(id => id !== userId)
        if (ig) cm.instagram = cm.instagram.filter(u => u !== ig)
      }
      saveJson(CM_FILE, cm)
      const who = [userId ? `<@${userId}>` : '', ig ? `@${ig} (Instagram)` : ''].filter(Boolean).join(' and ')
      log(`community managers: ${action} ${who} (tool)`)
      return text(action === 'add' ? `${who} is now a community manager` : `${who} is no longer a community manager`)
    },

    async ready() {
      const app = ctx.client.application
      if (!app) return
      try {
        const existing = await app.commands.fetch()
        for (const cmd of COMMANDS) {
          const old = existing.find(c => c.name === cmd.name && c.type === cmd.type)
          if (!old) {
            await app.commands.create(cmd as any)
            log(`registered the /${cmd.name} command`)
          } else if (!old.equals(cmd as any)) {
            await app.commands.edit(old.id, cmd as any)
            log(`updated the /${cmd.name} command`)
          }
        }
      } catch (err) {
        log(`cannot register the admin commands (${err}); re-invite the bot with the applications.commands scope`)
      }
    },

    async onInteraction(i: Interaction) {
      if (!i.isChatInputCommand() || !COMMANDS.some(c => c.name === i.commandName)) return false
      if (!ctx.isOperator(i.user.id)) {
        await i.reply({ content: 'Réservé aux opérateurs du bot 🗿', flags: MessageFlags.Ephemeral }).catch(() => {})
        return true
      }
      if (i.commandName === 'community-manager') {
        await communityManagerCommand(i)
        return true
      }
      const now = currentModel()
      if (i.commandName === 'model') {
        const want = i.options.getString('modele', true)
        const m = MODELS[want]
        if (!m) {
          await i.reply({ content: 'Modèle inconnu.', flags: MessageFlags.Ephemeral }).catch(() => {})
          return true
        }
        try {
          mkdirSync(DATA_DIR, { recursive: true, mode: 0o700 })
          writeFileSync(MODEL_FILE, `${m.id}\n`, { mode: 0o600 })
        } catch (err) {
          await i.reply({ content: `Impossible d'enregistrer le modèle : ${err}`, flags: MessageFlags.Ephemeral }).catch(() => {})
          return true
        }
        const text = want === now
          ? `Déjà sur ${m.label}. Je redémarre quand même, conversation vidée. Retour dans ~15 s 🗿`
          : `${MODELS[now]!.label} → ${m.label}. Je redémarre, conversation vidée. Retour dans ~15 s 🗿`
        await i.reply({ content: text }).catch(() => {})
      } else {
        await i.reply({ content: `Mémoire effacée, je redémarre (${MODELS[now]!.label}). Retour dans ~15 s 🗿` }).catch(() => {})
      }
      restartClaude()
      return true
    },
  }
}
