/// <reference types="vite/client" />

// Settings read from web/.env (never put keys or passwords there: they end up in the bundle).
interface ImportMetaEnv {
  readonly VITE_PUBLIC_API?: string
  readonly VITE_ACCESS_API?: string
  readonly VITE_ASSISTANT_URL?: string
  readonly VITE_ENABLE_CHAT?: string
}

// The YouTube IFrame API (sign-in page background video) sets these on window.
interface Window {
  YT?: any
  onYouTubeIframeAPIReady?: () => void
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
