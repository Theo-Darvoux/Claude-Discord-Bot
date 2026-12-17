// claude-bot: advanced votes and scoreboards.
//
// Votes are handled entirely by the plugin: clicks update the ballot and the
// message at once, without a Claude turn (fast, no quota). Modes:
//   ranking   each voter clicks the options in order of preference (Borda)
//   score     each voter rates options (a click opens a form: 0..max_score)
//   approval  each voter ticks every option they accept
//   single    one choice per voter, changeable
// Scoreboards keep points per person and per server (or DM) across games.
// Both live in CLAUDE_BOT_DATA_DIR and survive restarts.

import { MessageFlags, type Interaction } from 'discord.js'
import { type Ctx, type Module, text, newId, reqStr, optSnowflake, discordTime, loadJson, saveJson, log, parseDuration } from './common.ts'

type Mode = 'ranking' | 'score' | 'approval' | 'single'
type Ballot = { name: string; ranking?: number[]; scores?: Record<string, number>; approvals?: number[]; choice?: number; at: number }
type Vote = {
  id: string
  chat_id: string
  message_id: string
  question: string
  options: { text: string; emoji?: string }[]
  mode: Mode
  max_score: number
  ends_at?: number
  closed: boolean
  hide_results: boolean
  anonymous: boolean
  notify: boolean
  created: number
  ballots: Record<string, Ballot>
}

type Board = Record<string, { name: string; points: number }>
type Boards = Record<string, Record<string, Board>> // scope (guild or DM chat) -> board -> user -> entry

const VOTES_FILE = 'votes.json'
const BOARDS_FILE = 'scoreboards.json'
const PREFIX = 'cbv:'
const MODAL_PREFIX = 'cbvm:'
const MAX_OPTIONS = 20
const KEEP_CLOSED_MS = 30 * 24 * 3600_000
const MEDALS = ['🥇', '🥈', '🥉']

const MODE_HELP: Record<Mode, string> = {
  ranking: 'Clique les options dans ton ordre de préférence (1er clic = ton favori, re-clic = retirer).',
  score: 'Clique une option pour lui mettre une note.',
  approval: 'Clique toutes les options qui te vont (re-clique pour retirer).',
  single: 'Un seul choix, modifiable.',
}

type Row = { label: string; value: number; detail: string }

function tally(v: Vote): Row[] {
  const n = v.options.length
  const ballots = Object.values(v.ballots)
  const rows = v.options.map((o, i): Row => {
    const label = `${o.emoji ? `${o.emoji} ` : ''}${o.text}`
    if (v.mode === 'ranking') {
      let pts = 0, firsts = 0
      for (const b of ballots) {
        const p = b.ranking?.indexOf(i) ?? -1
        if (p >= 0) pts += n - p
        if (p === 0) firsts++
      }
      return { label, value: pts, detail: `${pts} pts${firsts ? ` · ${firsts}× 1er` : ''}` }
    }
    if (v.mode === 'score') {
      const s = ballots.map(b => b.scores?.[i]).filter((x): x is number => typeof x === 'number')
      const avg = s.length ? s.reduce((a, b) => a + b, 0) / s.length : 0
      return { label, value: s.length ? avg : -1, detail: s.length ? `${avg.toFixed(1)}/${v.max_score} (${s.length} note${s.length > 1 ? 's' : ''})` : 'pas noté' }
    }
    const count = ballots.filter(b => (v.mode === 'approval' ? b.approvals?.includes(i) : b.choice === i)).length
    return { label, value: count, detail: `${count} vote${count > 1 ? 's' : ''}` }
  })
  return rows.sort((a, b) => b.value - a.value)
}

function render(v: Vote): string {
  const voters = Object.keys(v.ballots).length
  const out = [`📊 **${v.question}**`]
  if (!v.closed) out.push(`-# ${MODE_HELP[v.mode]}`)
  if (v.closed || !v.hide_results) {
    const rows = tally(v)
    out.push('')
    let rank = 0, prev: number | null = null
    rows.forEach((r, i) => {
      if (r.value !== prev) rank = i
      prev = r.value
      out.push(`${v.closed && r.value > 0 ? MEDALS[rank] ?? `${rank + 1}.` : `${rank + 1}.`} ${r.label} — ${r.detail}`)
    })
  }
  out.push('', `-# ${v.closed ? '🏁 Vote terminé' : 'Vote en cours'} · ${voters} votant${voters > 1 ? 's' : ''}${!v.closed && v.ends_at ? ` · fin ${discordTime(v.ends_at, 'R')}` : ''}${v.hide_results && !v.closed ? ' · résultats cachés jusqu\'à la fin' : ''}`)
  return out.join('\n').slice(0, 2000)
}

function emojiOf(e: string): { name: string; id?: string } {
  const custom = /^<a?:(\w+):(\d+)>$/.exec(e)
  return custom ? { name: custom[1]!, id: custom[2]! } : { name: e }
}

function components(v: Vote): unknown[] {
  if (v.closed) return []
  const buttons = v.options.map((o, i) => ({
    type: 2,
    style: 2,
    custom_id: `${PREFIX}${v.id}:o:${i}`,
    label: o.text.slice(0, 80),
    ...(o.emoji ? { emoji: emojiOf(o.emoji) } : {}),
  }))
  const rows: unknown[] = []
  for (let i = 0; i < buttons.length; i += 5) rows.push({ type: 1, components: buttons.slice(i, i + 5) })
  rows.push({
    type: 1,
    components: [
      { type: 2, style: 1, custom_id: `${PREFIX}${v.id}:me`, label: 'Mon vote', emoji: { name: '👁️' } },
      { type: 2, style: 4, custom_id: `${PREFIX}${v.id}:reset`, label: 'Effacer mon vote', emoji: { name: '🔄' } },
    ],
  })
  return rows
}

function myBallot(v: Vote, userId: string): string {
  const b = v.ballots[userId]
  const name = (i: number) => v.options[i]?.text ?? '?'
  if (!b) return 'Tu n\'as pas encore voté.'
  if (v.mode === 'ranking') return b.ranking?.length ? `Ton classement :\n${b.ranking.map((i, p) => `${p + 1}. ${name(i)}`).join('\n')}` : 'Classement vide.'
  if (v.mode === 'score') {
    const s = Object.entries(b.scores ?? {})
    return s.length ? `Tes notes :\n${s.map(([i, x]) => `- ${name(Number(i))} : ${x}/${v.max_score}`).join('\n')}` : 'Aucune note.'
  }
  if (v.mode === 'approval') return b.approvals?.length ? `Tu as coché : ${b.approvals.map(name).join(', ')}` : 'Rien de coché.'
  return b.choice !== undefined ? `Ton choix : ${name(b.choice)}` : 'Pas de choix.'
}

function results(v: Vote): string {
  const lines = [render(v).replace(/\n-# .*$/s, ''), '', `mode ${v.mode}, ${Object.keys(v.ballots).length} voter(s), ${v.closed ? 'closed' : 'open'}${v.ends_at ? `, ends ${new Date(v.ends_at).toISOString()}` : ''}`]
  if (!v.anonymous) {
    lines.push('Ballots:')
    for (const [uid, b] of Object.entries(v.ballots)) {
      lines.push(`- ${b.name} (user ${uid}): ${myBallot(v, uid).replace(/\n/g, ' ')}`)
    }
  }
  return lines.join('\n')
}

function boardText(board: Board, title: string): string {
  const rows = Object.entries(board).sort((a, b) => b[1].points - a[1].points)
  if (rows.length === 0) return `🏆 **${title}**\n(vide)`
  let rank = 0, prev: number | null = null
  return [`🏆 **${title}**`, ...rows.map(([uid, e], i) => {
    if (e.points !== prev) rank = i
    prev = e.points
    return `${MEDALS[rank] ?? `${rank + 1}.`} ${e.name} — ${e.points} pt${Math.abs(e.points) > 1 ? 's' : ''}  (user ${uid})`
  })].join('\n')
}

export function votesModule(ctx: Ctx): Module {
  const votes: Record<string, Vote> = loadJson(VOTES_FILE, {})
  const boards: Boards = loadJson(BOARDS_FILE, {})
  const saveVotes = () => saveJson(VOTES_FILE, votes)
  const saveBoards = () => saveJson(BOARDS_FILE, boards)

  function prune(): void {
    const now = Date.now()
    for (const [id, v] of Object.entries(votes)) if (v.closed && now - v.created > KEEP_CLOSED_MS) delete votes[id]
  }

  function getVote(id: unknown): Vote {
    const v = votes[String(id ?? '').trim()]
    if (!v) throw new Error(`no vote ${String(id)} (ids come from create_vote)`)
    return v
  }

  async function close(v: Vote, why: string): Promise<void> {
    if (v.closed) return
    v.closed = true
    saveVotes()
    try {
      const ch = await ctx.fetchAllowedChannel(v.chat_id)
      const msg = await ch.messages.fetch(v.message_id)
      await msg.edit({ content: render(v), components: [] })
    } catch (err) {
      log(`vote ${v.id}: cannot update the message: ${err}`)
    }
    if (v.notify) {
      ctx.notify(`[vote ${v.id} ${why}. Final results:]\n${results(v)}`, {
        chat_id: v.chat_id,
        message_id: v.message_id,
        user: 'vote',
        user_id: '',
        ts: new Date().toISOString(),
        vote_id: v.id,
      })
    }
  }

  async function handle(i: Interaction): Promise<boolean> {
    const isButton = i.isButton() && i.customId.startsWith(PREFIX)
    const isModal = i.isModalSubmit() && i.customId.startsWith(MODAL_PREFIX)
    if (!isButton && !isModal) return false
    const cid = (i as { customId: string }).customId
    const [voteId, kind, idxRaw] = cid.slice(isButton ? PREFIX.length : MODAL_PREFIX.length).split(':')
    const v = votes[voteId ?? '']
    const ephemeral = async (content: string) => {
      if (!i.isRepliable()) return
      const payload = { content, flags: MessageFlags.Ephemeral } as const
      await (i.replied || i.deferred ? i.followUp(payload) : i.reply(payload)).catch(() => {})
    }
    if (!(await ctx.userAllowedIn(i.user.id, i.channelId, i.guildId))) {
      await ephemeral("Tu n'as pas accès à ce bot.")
      return true
    }
    if (!v) {
      await ephemeral('Ce vote n\'existe plus.')
      return true
    }
    if (v.closed) {
      await ephemeral('Ce vote est terminé.')
      return true
    }
    const idx = Number(idxRaw)
    const opt = v.options[idx]

    if (isButton && kind === 'me') {
      await ephemeral(myBallot(v, i.user.id))
      return true
    }
    if (isButton && kind === 'o' && opt && v.mode === 'score' && i.isButton()) {
      // Must answer within 3 s: the form is shown here, before any fetch.
      const current = v.ballots[i.user.id]?.scores?.[idx]
      await i.showModal({
          title: `Note : ${opt.text}`.slice(0, 45),
          custom_id: `${MODAL_PREFIX}${v.id}:s:${idx}`,
          components: [{
            type: 1,
            components: [{
              type: 4, custom_id: 'score', style: 1, required: true, max_length: 6,
              label: `Note de 0 à ${v.max_score}`,
              ...(current !== undefined ? { value: String(current) } : { placeholder: String(Math.round(v.max_score / 2)) }),
            }],
          }],
        } as never)
      return true
    }

    let score = 0
    if (isModal && i.isModalSubmit()) {
      const raw = i.fields.getTextInputValue('score').trim().replace(',', '.')
      score = Number(raw)
      if (!raw || !Number.isFinite(score) || score < 0 || score > v.max_score) {
        await ephemeral(`Note invalide : donne un nombre entre 0 et ${v.max_score}.`)
        return true
      }
    }

    const member = i.guild ? await i.guild.members.fetch(i.user.id).catch(() => null) : null
    const name = member?.displayName ?? i.user.displayName
    const ballot = (v.ballots[i.user.id] ??= { name, at: Date.now() })
    ballot.name = name
    ballot.at = Date.now()

    if (isButton && kind === 'reset') {
      delete v.ballots[i.user.id]
    } else if (isButton && kind === 'o' && opt) {
      if (v.mode === 'ranking') {
        const r = (ballot.ranking ??= [])
        if (r.includes(idx)) ballot.ranking = r.filter(x => x !== idx)
        else r.push(idx)
      } else if (v.mode === 'approval') {
        const a = (ballot.approvals ??= [])
        ballot.approvals = a.includes(idx) ? a.filter(x => x !== idx) : [...a, idx]
      } else {
        ballot.choice = idx
      }
    } else if (isModal && kind === 's' && opt) {
      ;(ballot.scores ??= {})[idx] = Math.round(score * 10) / 10
    } else {
      if (!ballot.ranking && !ballot.scores && !ballot.approvals && ballot.choice === undefined) delete v.ballots[i.user.id]
      await ephemeral('Bouton inconnu.')
      return true
    }

    saveVotes()
    const update = { content: render(v), components: components(v) as never }
    if (i.isButton()) await i.update(update).catch(e => log(`vote update failed: ${e}`))
    else if (i.isModalSubmit() && i.isFromMessage()) await i.update(update).catch(e => log(`vote update failed: ${e}`))
    else {
      await i.deferReply({ flags: MessageFlags.Ephemeral }).catch(() => {})
      await (i.message ?? null)?.edit(update).catch(() => {})
    }
    await ephemeral(myBallot(v, i.user.id))
    return true
  }

  return {
    tools: [
      {
        name: 'create_vote',
        description:
          'Post an advanced vote that the plugin runs by itself (clicks never reach you, results update live in the message). Modes: ranking (each voter clicks options in order of preference, Borda count), score (each voter rates options from 0 to max_score through a small form; average per option), approval (tick every acceptable option), single (one choice, changeable). Use it for "rank these", "rate each outfit /10", tier lists, game juries. For a plain question, create_poll (native Discord poll) is fine. Returns vote_id: read it with get_vote, close it with end_vote.',
        inputSchema: {
          type: 'object',
          properties: {
            chat_id: { type: 'string' },
            question: { type: 'string', description: 'Max 300 characters.' },
            options: { type: 'array', items: {}, description: `2 to ${MAX_OPTIONS} options: strings or {"text": "Pizza", "emoji": "🍕"} (text max 80).` },
            mode: { type: 'string', enum: ['ranking', 'score', 'approval', 'single'] },
            max_score: { type: 'number', description: 'score mode: top of the scale, default 10 (max 100).' },
            duration: { type: 'string', description: 'Optional: closes by itself after this delay (10m, 2h, 1d; max 30d).' },
            hide_results: { type: 'boolean', description: 'Hide the tally until the end. Default false.' },
            anonymous: { type: 'boolean', description: 'Do not show you who voted what in get_vote. Default false.' },
            notify_when_done: { type: 'boolean', description: 'When it closes by itself, wake you with the final results (e.g. to announce the winner or continue a game). Default false.' },
          },
          required: ['chat_id', 'question', 'options', 'mode'],
        },
      },
      {
        name: 'get_vote',
        description: 'Current results of a vote from create_vote: tally, number of voters and (unless anonymous) each person\'s ballot.',
        inputSchema: { type: 'object', properties: { vote_id: { type: 'string' } }, required: ['vote_id'] },
      },
      {
        name: 'end_vote',
        description: 'Close a vote now: removes the buttons, shows the final ranking with medals, returns the results.',
        inputSchema: { type: 'object', properties: { vote_id: { type: 'string' } }, required: ['vote_id'] },
      },
      {
        name: 'scoreboard',
        description:
          'Persistent points per person for games and running jokes, per server (or per DM), in named boards ("quiz", "general"...). Survives restarts. Actions: add (add/subtract points: changes [{user_id, points}]), set (set exact totals: changes [{user_id, points}]), get (leaderboard of one board), list (board names), reset (clear one board). Returns the leaderboard; post it yourself if wanted.',
        inputSchema: {
          type: 'object',
          properties: {
            chat_id: { type: 'string', description: 'Chat the request comes from: decides the server.' },
            action: { type: 'string', enum: ['add', 'set', 'get', 'list', 'reset'] },
            board: { type: 'string', description: 'Board name, default "general".' },
            changes: { type: 'array', items: { type: 'object' }, description: '[{"user_id": "123", "points": 3, "name": "optional display name"}]' },
          },
          required: ['chat_id', 'action'],
        },
      },
    ],

    async call(name, args) {
      if (name === 'create_vote') {
        const chat_id = String(args.chat_id ?? '')
        const ch = await ctx.fetchAllowedChannel(chat_id)
        if (!('send' in ch)) throw new Error('channel is not sendable')
        const question = reqStr(args.question, 'question', 300)
        const mode = String(args.mode) as Mode
        if (!(mode in MODE_HELP)) throw new Error('mode must be ranking, score, approval or single')
        if (!Array.isArray(args.options) || args.options.length < 2 || args.options.length > MAX_OPTIONS) {
          throw new Error(`options needs 2 to ${MAX_OPTIONS} entries`)
        }
        const options = args.options.map((raw, i) => {
          const o = (typeof raw === 'string' ? { text: raw } : raw ?? {}) as Record<string, unknown>
          const emoji = typeof o.emoji === 'string' && o.emoji ? o.emoji : undefined
          return { text: reqStr(o.text, `options[${i}].text`, 80), ...(emoji ? { emoji } : {}) }
        })
        const max_score = Math.max(1, Math.min(Math.round(Number(args.max_score) || 10), 100))
        const dur = parseDuration(args.duration)
        if (dur !== undefined && dur > 30 * 24 * 3600_000) throw new Error('duration: 30 days max')
        prune()
        const v: Vote = {
          id: newId(), chat_id, message_id: '', question, options, mode, max_score,
          ends_at: dur ? Date.now() + dur : undefined, closed: false,
          hide_results: Boolean(args.hide_results), anonymous: Boolean(args.anonymous),
          notify: Boolean(args.notify_when_done), created: Date.now(), ballots: {},
        }
        const sent = await ch.send({ content: render(v), components: components(v) as never, allowedMentions: { parse: [] } })
        ctx.noteSent(sent.id)
        v.message_id = sent.id
        votes[v.id] = v
        saveVotes()
        return text(`vote ${v.id} posted (message ${sent.id})${v.ends_at ? `, closes ${discordTime(v.ends_at, 'R')}` : ', open until end_vote'}`)
      }
      if (name === 'get_vote') {
        const v = getVote(args.vote_id)
        await ctx.fetchAllowedChannel(v.chat_id)
        return text(results(v))
      }
      if (name === 'end_vote') {
        const v = getVote(args.vote_id)
        await ctx.fetchAllowedChannel(v.chat_id)
        const notify = v.notify
        v.notify = false // the caller is already here
        await close(v, 'closed')
        v.notify = notify
        return text(results(v))
      }
      if (name === 'scoreboard') {
        const ch = await ctx.fetchAllowedChannel(String(args.chat_id ?? ''))
        const scope = ch.guildId ?? ch.id
        const all = (boards[scope] ??= {})
        const boardName = String(args.board ?? 'general').trim().slice(0, 50) || 'general'
        const action = String(args.action)
        if (action === 'list') {
          const names = Object.keys(all)
          return text(names.length ? names.map(n => `- ${n} (${Object.keys(all[n]!).length} people)`).join('\n') : 'no boards yet')
        }
        if (action === 'reset') {
          delete all[boardName]
          saveBoards()
          return text(`board "${boardName}" cleared`)
        }
        if (action === 'get') return text(boardText(all[boardName] ?? {}, boardName))
        if (action !== 'add' && action !== 'set') throw new Error('action must be add, set, get, list or reset')
        if (!Array.isArray(args.changes) || args.changes.length === 0) throw new Error('changes is required for add and set')
        const board = (all[boardName] ??= {})
        for (const [n, raw] of args.changes.entries()) {
          const c = (raw ?? {}) as Record<string, unknown>
          const uid = optSnowflake(c.user_id, `changes[${n}].user_id`)
          if (!uid) throw new Error(`changes[${n}].user_id is required`)
          const pts = Number(c.points)
          if (!Number.isFinite(pts) || Math.abs(pts) > 1e9) throw new Error(`changes[${n}].points must be a number`)
          let display = typeof c.name === 'string' && c.name.trim() ? c.name.trim().slice(0, 64) : board[uid]?.name
          if (!display) {
            const member = ch.guild ? await ch.guild.members.fetch(uid).catch(() => null) : null
            display = member?.displayName ?? (await ctx.client.users.fetch(uid).catch(() => null))?.displayName ?? uid
          }
          const prev = board[uid]?.points ?? 0
          board[uid] = { name: display!, points: action === 'add' ? prev + pts : pts }
        }
        saveBoards()
        return text(boardText(board, boardName))
      }
      return null
    },

    onInteraction: handle,

    async tick() {
      const now = Date.now()
      for (const v of Object.values(votes)) {
        if (!v.closed && v.ends_at && v.ends_at <= now) await close(v, 'ended (time is up)')
      }
    },
  }
}
