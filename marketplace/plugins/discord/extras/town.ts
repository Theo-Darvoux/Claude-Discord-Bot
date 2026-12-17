// claude-bot: town_render / town_render_status, the GPU half of the
// "in-this-town" skill (Roblox-style story videos, /opt/town).
//
// Rendering needs the GPU (/dev/dri) and several GB of memory, and the Bash
// sandbox has neither, so the plugin runs /opt/town/render.py itself, outside
// the sandbox. render.py treats everything the sandbox wrote as hostile: it
// copies plain data files into a private folder, refuses plan strings that
// could become paths, rewrites story.py from the engine's stub and writes the
// results back without following links. This module adds: one render at a
// time, a clean environment (no tokens), a time limit, and a <channel> event
// when the render ends, so Claude does not have to poll.

import { spawn, type ChildProcess } from 'child_process'
import { existsSync } from 'fs'
import { type Ctx, type Module, text, reqStr, safeLine, log } from './common.ts'

const RENDER = '/opt/town/render.py'
const NAME_RE = /^[a-z0-9_]{1,40}$/
const LIMIT_MS = { stills: 30 * 60_000, final: 4 * 3600_000 }

type Job = {
  name: string
  mode: 'stills' | 'final'
  chat_id: string
  platform: 'discord' | 'instagram'
  message_id: string
  started: number
  progress: string
  proc: ChildProcess
}

export function townModule(ctx: Ctx): Module {
  let job: Job | null = null
  let last: string = 'no render yet'

  function finish(j: Job, result: { ok: boolean; files?: string[]; error?: string; log_tail?: string; seconds?: number }) {
    job = null
    const mins = Math.round((Date.now() - j.started) / 60_000)
    const where =
      j.platform === 'instagram'
        ? `the Instagram thread ${j.chat_id} (reply tool of the instagram plugin, files attached)`
        : `this Discord chat`
    let msg: string
    if (result.ok && j.mode === 'stills') {
      msg = `[town_render: stills of "${j.name}" are ready after ${mins} min. Continue the in-this-town skill at step 6: open every file below with Read, check each picture against staging.md's stills checklist, fix plan.json and re-render stills, or start the final render when every picture passes. Do not message the user about stills unless something is blocked.]\n${(result.files ?? []).join('\n')}`
    } else if (result.ok) {
      msg = `[town_render: the video "${j.name}" is done after ${mins} min. Step 8 of the in-this-town skill: send it in ${where} with the file attached, plus the title and one line on the story.]\n${(result.files ?? []).join('\n')}`
    } else {
      msg = `[town_render: the ${j.mode} render of "${j.name}" FAILED after ${mins} min: ${safeLine(result.error ?? 'unknown error', 300)}. See "If something fails" in the in-this-town skill. Last log lines:]\n${(result.log_tail ?? '').slice(-2500)}`
    }
    last = `${j.mode} ${j.name}: ${result.ok ? 'ok' : 'failed'} (${mins} min)`
    ctx.notify(msg, {
      chat_id: j.chat_id,
      message_id: j.message_id,
      user: 'town_render',
      user_id: '',
      ts: new Date().toISOString(),
      ...(j.platform === 'instagram' ? { platform: 'instagram' } : {}),
    })
  }

  return {
    tools: [
      {
        name: 'town_render',
        description:
          'Render an "In this town" video made with the in-this-town skill (files in /workspace/town/<name>/), on the GPU, outside the sandbox. mode "stills" = one picture per shot as contact sheets (5-10 min), "final" = the MP4 (about 1 min per 2 s of video). Answers at once; a message arrives in the chat when it is done. One render at a time. Only after `town.py lint <name>` says LINT OK.',
        inputSchema: {
          type: 'object',
          properties: {
            name: { type: 'string', description: 'The video folder name (a-z, 0-9, _).' },
            mode: { type: 'string', enum: ['stills', 'final'] },
            chat_id: { type: 'string', description: 'The conversation to come back to: a Discord channel ID, or an Instagram thread ID with platform "instagram".' },
            platform: { type: 'string', enum: ['discord', 'instagram'], description: 'Where the request came from (default discord).' },
            message_id: { type: 'string', description: 'Optional: the request message, to answer it.' },
          },
          required: ['name', 'mode', 'chat_id'],
        },
      },
      {
        name: 'town_render_status',
        description: 'What town_render is doing: the running render (name, mode, minutes, last progress line) or the last result.',
        inputSchema: { type: 'object', properties: {} },
      },
    ],

    async call(name, args) {
      if (name === 'town_render_status') {
        if (!job) return text(`idle; last: ${last}`)
        return text(`running: ${job.mode} of "${job.name}" for ${Math.round((Date.now() - job.started) / 60_000)} min; ${job.progress || 'starting'}`)
      }
      if (name !== 'town_render') return null
      const vname = reqStr(args.name, 'name', 40)
      if (!NAME_RE.test(vname)) throw new Error('name must be a-z, 0-9 and _ (max 40)')
      const mode = args.mode === 'final' ? 'final' : args.mode === 'stills' ? 'stills' : null
      if (!mode) throw new Error('mode must be "stills" or "final"')
      const platform = args.platform === 'instagram' ? 'instagram' : 'discord'
      const chat_id = reqStr(args.chat_id, 'chat_id', 64)
      if (!/^[0-9]{1,40}$/.test(chat_id)) throw new Error('chat_id must be the numeric ID of the conversation')
      if (platform === 'discord') await ctx.fetchAllowedChannel(chat_id)
      const message_id = typeof args.message_id === 'string' && /^[0-9]{1,40}$/.test(args.message_id) ? args.message_id : ''
      if (job) {
        return text(`busy: the ${job.mode} render of "${job.name}" is running (${Math.round((Date.now() - job.started) / 60_000)} min). Wait for its message, then call again.`)
      }
      if (!existsSync(RENDER)) throw new Error('the town engine is not installed in this image')

      const proc = spawn('python3', ['-I', RENDER, vname, mode], {
        cwd: '/',
        stdio: ['ignore', 'pipe', 'pipe'],
        // Only what the renderer needs: never the plugin's own environment (tokens).
        env: {
          PATH: '/usr/local/bin:/usr/bin:/bin',
          HOME: process.env.HOME ?? '/home/node',
          LANG: 'C.UTF-8',
          TZ: process.env.TZ ?? 'UTC',
        },
      })
      const j: Job = { name: vname, mode, chat_id, platform, message_id, started: Date.now(), progress: '', proc }
      job = j
      let out = ''
      let done = false
      proc.stdout!.setEncoding('utf8')
      proc.stdout!.on('data', (d: string) => {
        out = (out + d).slice(-20_000)
        const lines = out.trim().split('\n')
        const p = lines.reverse().find(l => l.startsWith('PROGRESS '))
        if (p) j.progress = p.slice(9, 200)
      })
      proc.stderr!.setEncoding('utf8')
      proc.stderr!.on('data', (d: string) => { out = (out + d).slice(-20_000) })
      const timer = setTimeout(() => {
        log(`town_render: ${vname} ${mode} over its time limit, stopping it`)
        proc.kill('SIGTERM')
        setTimeout(() => proc.kill('SIGKILL'), 10_000).unref()
      }, LIMIT_MS[mode])
      timer.unref()
      proc.on('close', code => {
        clearTimeout(timer)
        if (done) return
        done = true
        const lastLine = out.trim().split('\n').reverse().find(l => l.startsWith('{')) ?? ''
        let result: any
        try {
          result = JSON.parse(lastLine)
        } catch {
          result = { ok: false, error: `the renderer stopped (exit ${code})`, log_tail: out.slice(-2500) }
        }
        finish(j, result)
      })
      proc.on('error', err => {
        clearTimeout(timer)
        if (done) return
        done = true
        finish(j, { ok: false, error: String(err) })
      })
      const eta = mode === 'stills' ? '5-10 minutes' : 'about 1 minute per 2 seconds of video'
      return text(`started: ${mode} render of "${vname}" (${eta}). A message arrives in this chat when it ends; until then, do not call town_render again. Tell the user it is rendering if you have not yet.`)
    },
  }
}
