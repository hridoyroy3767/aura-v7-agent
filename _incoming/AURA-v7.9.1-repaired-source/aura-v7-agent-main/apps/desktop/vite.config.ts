import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { liveVoiceDev } from './live-vite-plugin'

// Dev-only: Vite forwards /ipc and /session-token to the loopback dev runtime
// (runtime/myagent/api/devserver.py --http-port 5199). In a production build these paths do
// not exist and the app uses the Tauri host instead.
const DEV_RUNTIME = process.env.AURA_DEV_RUNTIME ?? 'http://127.0.0.1:5199'

export default defineConfig({
  plugins: [react(), liveVoiceDev()],
  server: {
    host: '0.0.0.0',
    port: 5180,
    strictPort: false,
    // the preview proxy sends its own origin; never let the dev server reject it
    allowedHosts: true,
    proxy: {
      '/ipc': { target: DEV_RUNTIME, changeOrigin: true },
      '/session-token': { target: DEV_RUNTIME, changeOrigin: true },
    },
  },
  preview: { host: '0.0.0.0', port: 5180, allowedHosts: true },
  build: { target: 'es2021', sourcemap: true },
})
