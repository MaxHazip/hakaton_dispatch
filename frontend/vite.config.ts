import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import { fileURLToPath, URL } from 'node:url'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'VITE_')
  const target = env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000'

  return {
    plugins: [react()],
    server: {
      host: '127.0.0.1',
      port: 5173,
      strictPort: true,
      fs: { allow: [fileURLToPath(new URL('.', import.meta.url)), fileURLToPath(new URL('../contracts/examples', import.meta.url)), fileURLToPath(new URL('../demo/audio', import.meta.url))] },
      proxy: {
        '/api/v1': { target, changeOrigin: true },
        '/ws/v1': { target, changeOrigin: true, ws: true },
        '/health': { target, changeOrigin: true },
      },
    },
  }
})
