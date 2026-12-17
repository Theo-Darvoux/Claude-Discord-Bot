// claude-bot: download_file.
//
// It runs in the plugin process, outside the Bash sandbox, so the sandbox's
// network allowlist does not apply: that is the point (image hosts, sites
// WebFetch refuses or cannot render). To keep this from becoming a way into
// the host's network, download_file refuses every private, loopback,
// link-local and otherwise non-public address, checked again on each
// redirect. Files land in /workspace, where the bot can open them and reply
// can attach them.

import { lookup } from 'dns/promises'
import { isIP } from 'net'
import { mkdirSync, writeFileSync } from 'fs'
import { join } from 'path'
import { type Ctx, type Module, text, reqStr } from './common.ts'

const WORKSPACE = '/workspace'
const DOWNLOAD_DIR = join(WORKSPACE, 'downloads')
const MAX_DOWNLOAD = 50 * 1024 * 1024
const MAX_REDIRECTS = 5
const UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36'

// ---------------------------------------------------------------------------
// Public-address check
// ---------------------------------------------------------------------------

function v4Private(ip: string): boolean {
  const [a, b, c] = ip.split('.').map(Number) as [number, number, number]
  return (
    a === 0 || a === 10 || a === 127 || a >= 224 ||
    (a === 100 && b >= 64 && b <= 127) ||
    (a === 169 && b === 254) ||
    (a === 172 && b >= 16 && b <= 31) ||
    (a === 192 && b === 168) ||
    (a === 192 && b === 0 && c === 0) ||
    (a === 198 && (b === 18 || b === 19))
  )
}

function ipPrivate(ip: string): boolean {
  if (isIP(ip) === 4) return v4Private(ip)
  const v6 = ip.toLowerCase()
  const mapped = /^::ffff:(\d+\.\d+\.\d+\.\d+)$/.exec(v6)
  if (mapped) return v4Private(mapped[1]!)
  return (
    v6 === '::' || v6 === '::1' ||
    /^f[cd]/.test(v6) ||            // fc00::/7 unique local
    /^fe[89ab]/.test(v6) ||         // fe80::/10 link-local
    /^ff/.test(v6) ||               // multicast
    v6.startsWith('64:ff9b:') ||    // NAT64 can reach IPv4 private ranges
    v6.startsWith('::ffff:') ||
    v6.startsWith('2002:')          // 6to4 embeds an IPv4 address
  )
}

async function assertPublic(url: URL): Promise<void> {
  if (url.protocol !== 'http:' && url.protocol !== 'https:') throw new Error('only http and https URLs')
  if (url.username || url.password) throw new Error('URLs with credentials are refused')
  const host = url.hostname.replace(/^\[|\]$/g, '')
  if (/^(localhost|.*\.localhost|.*\.local|.*\.lan|.*\.internal|.*\.home\.arpa)$/i.test(host)) {
    throw new Error(`${host} is a local name`)
  }
  const addrs = isIP(host) ? [{ address: host }] : await lookup(host, { all: true, verbatim: true })
  if (addrs.length === 0) throw new Error(`${host} does not resolve`)
  for (const a of addrs) {
    if (ipPrivate(a.address)) throw new Error(`${host} points to a private or local address; only public sites are allowed`)
  }
}

/** fetch with redirects followed by hand, each hop checked. */
async function publicFetch(raw: string, init: RequestInit = {}, timeoutMs = 60_000): Promise<{ res: Response; url: string }> {
  let url = new URL(raw)
  const signal = AbortSignal.timeout(timeoutMs)
  for (let hop = 0; hop <= MAX_REDIRECTS; hop++) {
    await assertPublic(url)
    const res = await fetch(url, { ...init, redirect: 'manual', signal })
    const loc = res.headers.get('location')
    if (res.status >= 300 && res.status < 400 && loc) {
      url = new URL(loc, url)
      continue
    }
    return { res, url: url.toString() }
  }
  throw new Error(`more than ${MAX_REDIRECTS} redirects`)
}

async function readCapped(res: Response, max: number): Promise<Buffer> {
  const len = Number(res.headers.get('content-length') ?? 0)
  if (len > max) throw new Error(`file too large: ${(len / 1048576).toFixed(1)} MB, max ${max / 1048576} MB`)
  if (!res.body) return Buffer.alloc(0)
  const parts: Uint8Array[] = []
  let total = 0
  const reader = res.body.getReader()
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    total += value.byteLength
    if (total > max) {
      await reader.cancel().catch(() => {})
      throw new Error(`file too large: more than ${max / 1048576} MB`)
    }
    parts.push(value)
  }
  return Buffer.concat(parts)
}

const EXT_BY_TYPE: Record<string, string> = {
  'image/jpeg': 'jpg', 'image/png': 'png', 'image/gif': 'gif', 'image/webp': 'webp', 'image/avif': 'avif',
  'image/svg+xml': 'svg', 'video/mp4': 'mp4', 'video/webm': 'webm', 'audio/mpeg': 'mp3', 'audio/ogg': 'ogg',
  'application/pdf': 'pdf', 'text/html': 'html', 'application/json': 'json', 'text/plain': 'txt',
  'font/ttf': 'ttf', 'font/otf': 'otf', 'font/woff2': 'woff2', 'application/zip': 'zip',
}

function fileName(url: string, res: Response): string {
  const type = (res.headers.get('content-type') ?? '').split(';')[0]!.trim().toLowerCase()
  const disp = /filename\*?=(?:UTF-8'')?"?([^";]+)/i.exec(res.headers.get('content-disposition') ?? '')?.[1]
  let name = disp ? decodeURIComponent(disp) : decodeURIComponent(new URL(url).pathname.split('/').pop() || '')
  name = name.replace(/[^\w.\-]+/g, '_').replace(/^[._]+/, '').slice(-80) || 'download'
  const ext = EXT_BY_TYPE[type]
  if (ext && !name.toLowerCase().endsWith(`.${ext}`) && !(ext === 'jpg' && /\.jpe?g$/i.test(name))) name += `.${ext}`
  return `${Date.now()}-${name}`
}

export function webModule(_ctx: Ctx): Module {
  return {
    tools: [
      {
        name: 'download_file',
        description:
          'Download any public URL (image, GIF, video, audio, PDF, font, raw HTML page...) into /workspace/downloads, from outside the Bash sandbox: works for sites the sandbox cannot reach and pages WebFetch refuses. Returns the local path, type and size. Then look at images with Read, process them in Bash, or attach them with reply files. Max 50 MB. Private and local addresses are refused.',
        inputSchema: {
          type: 'object',
          properties: {
            url: { type: 'string', description: 'http(s) URL.' },
            referer: { type: 'string', description: 'Optional Referer header, for hosts that refuse hotlinking (use the page the image is on).' },
          },
          required: ['url'],
        },
      },
    ],

    async call(name, args) {
      if (name === 'download_file') {
        const url = reqStr(args.url, 'url', 4000)
        const headers: Record<string, string> = { 'User-Agent': UA, Accept: '*/*', 'Accept-Language': 'fr-FR,fr;q=0.9,en;q=0.8' }
        if (typeof args.referer === 'string' && /^https?:\/\//.test(args.referer)) headers.Referer = args.referer
        const { res, url: finalUrl } = await publicFetch(url, { headers })
        if (!res.ok) {
          await res.body?.cancel().catch(() => {})
          throw new Error(`HTTP ${res.status} ${res.statusText} for ${finalUrl}`)
        }
        const buf = await readCapped(res, MAX_DOWNLOAD)
        mkdirSync(DOWNLOAD_DIR, { recursive: true })
        const path = join(DOWNLOAD_DIR, fileName(finalUrl, res))
        writeFileSync(path, buf)
        const type = res.headers.get('content-type') ?? 'unknown'
        return text(
          `saved ${path} (${type}, ${(buf.length / 1024).toFixed(0)} KB)` +
            (finalUrl !== url ? `\nfinal URL after redirects: ${finalUrl}` : '') +
            (type.includes('html') ? '\nThis is an HTML page: extract what you need with Python/grep (e.g. og:image, <img src>, links), then download_file those URLs.' : ''),
        )
      }

      return null
    },
  }
}
