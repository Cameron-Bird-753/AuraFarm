import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// Development server and test setup for the AuraFarm UI.
// node_modules is a read-only shared folder, so the Vite cache lives in .vite
// inside the app and module caching is disabled for vitest.
export default defineConfig({
  plugins: [react()],
  cacheDir: '.vite',
  server: {
    host: '127.0.0.1',
    proxy: {
      // xfwd: the hub sees the real client, so `--host` does not open writes to the network.
      '/api': { target: 'http://127.0.0.1:8470', changeOrigin: true, xfwd: true },
    },
  },
  test: {
    environment: 'jsdom',
    fsModuleCache: false,
    setupFiles: ['./src/test/setup.ts'],
  },
})
