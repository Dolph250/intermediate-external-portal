import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

// VITE_BASE: '/' locally; '/rsa-data-portal/' when published to GitHub Pages
// under https://dolph250.github.io/rsa-data-portal/.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  return {
    plugins: [react()],
    base: env.VITE_BASE || '/',
    server: { port: 5180 },
  }
})
