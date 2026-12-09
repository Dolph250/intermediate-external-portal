import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import net from 'node:net'
import { spawn } from 'node:child_process'
import type { Plugin } from 'vite'

// VITE_BASE: '/' locally; '/rsa-data-portal/' when published to GitHub Pages
// under https://dolph250.github.io/rsa-data-portal/.
//
// "npm run dev": when the public API is running on this PC (server/run_public_api.bat, port 8040)
// the page uses it; otherwise the live server from .env. Set USE_LIVE_API=1 to always use the
// live server. Builds (npm run build / deploy) always use .env.
const LOCAL_API = 'http://localhost:8040'

const portOpen = (port: number) => new Promise<boolean>((resolve) => {
  const s = net.connect({ host: '127.0.0.1', port })
  const done = (ok: boolean) => { s.destroy(); resolve(ok) }
  s.setTimeout(400, () => done(false))
  s.once('connect', () => done(true))
  s.once('error', () => done(false))
})

// While "npm run dev" runs, the catalogue is read again every METADATA_REFRESH_SECONDS (default 60;
// 0 = off), so a change in the GeoHub catalogue - a column's Unit, a custom property, a dataset set to
// Public - reaches public/catalogue-metadata.json by itself; open pages pick it up within 30 s.
function catalogueRefresh(seconds: number): Plugin {
  return {
    name: 'rsa-catalogue-refresh',
    apply: 'serve',
    configureServer(server) {
      if (!seconds) return
      let running = false
      const run = () => {
        if (running) return
        running = true
        const p = spawn(process.execPath, ['scripts/export-metadata.mjs', '--optional', '--quiet'],
          { cwd: process.cwd(), stdio: ['ignore', 'pipe', 'pipe'] })
        p.stdout.on('data', (b) => { const t = String(b).trim(); if (t) server.config.logger.info(t, { timestamp: true }) })
        p.stderr.on('data', (b) => { const t = String(b).trim(); if (t) server.config.logger.warn(t, { timestamp: true }) })
        p.on('close', () => { running = false })
      }
      const timer = setInterval(run, seconds * 1000)
      server.httpServer?.once('close', () => clearInterval(timer))
      server.config.logger.info(`  [metadata] catalogue re-read every ${seconds} s while this runs`)
    },
  }
}

export default defineConfig(async ({ mode, command }) => {
  const env = loadEnv(mode, process.cwd(), '')
  if (command === 'serve' && !process.env.VITE_PUBLIC_API && process.env.USE_LIVE_API !== '1'
      && !/localhost|127\.0\.0\.1/.test(env.VITE_PUBLIC_API || '')) {
    if (await portOpen(8040)) {
      process.env.VITE_PUBLIC_API = LOCAL_API          // overrides .env for this dev server only
      console.log(`  [api] public API found on this PC: using ${LOCAL_API}`)
    } else {
      console.log(`  [api] no public API on port 8040: using ${env.VITE_PUBLIC_API} (start server\\run_public_api.bat for local testing)`)
    }
  }
  return {
    plugins: [react(), tailwindcss(), catalogueRefresh(Number(env.METADATA_REFRESH_SECONDS ?? process.env.METADATA_REFRESH_SECONDS ?? 60))],
    base: env.VITE_BASE || '/',
    server: { port: 5180 },
  }
})
