// Where the public portal's services live, and the visitor's sign-in token.
// Pure configuration: no requests are made here (those go through src/store/).
export const API: string = (import.meta.env.VITE_PUBLIC_API || 'http://localhost:8040').replace(/\/$/, '')
export const ACCESS_API: string = (import.meta.env.VITE_ACCESS_API || '').replace(/\/$/, '')

// ---- "Ask the data" (assistant_api.py: GPT with free Llama / Qwen fallback)
export const CHAT_ENABLED: boolean = import.meta.env.VITE_ENABLE_CHAT === 'true'
// It sits beside the public API on the same server: .../geohub/public -> .../geohub/assistant
// (so npm run dev with the live VITE_PUBLIC_API also uses the live assistant). With a local
// public API it is assistant_api.py on port 8000. VITE_ASSISTANT_URL overrides both.
const guessAssistant = (): string => {
  const m = (import.meta.env.VITE_PUBLIC_API || '').match(/^(https?:\/\/.+?\/geohub)\/public/)
  return m ? `${m[1]}/assistant` : 'http://localhost:8000'
}
export const ASSISTANT: string = (import.meta.env.VITE_ASSISTANT_URL || guessAssistant()).replace(/\/$/, '')

// The visitor's sign-in token (Bearer), remembered in this browser.
const TOKEN_KEY = 'rsa-portal-token'
export const getToken = (): string | null => { try { return localStorage.getItem(TOKEN_KEY) } catch { return null } }
export const setToken = (t: string | null): void => { try { t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY) } catch {} }

export const enc = (fqn: string): string => encodeURIComponent(fqn)

// Every origin the portal may call. The request client refuses anything else.
export const SERVICE_ORIGINS: string[] = [API, ACCESS_API, ASSISTANT].filter(Boolean)
