/// <reference types="vitest/config" />
import { fileURLToPath, URL } from 'node:url'
import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'
import { configDefaults } from 'vitest/config'

const backend = process.env.BACKEND_URL ?? 'http://localhost:8000'
const aiService = process.env.AI_SERVICE_URL ?? 'http://localhost:8001'

export default defineConfig({
  plugins: [vue()],
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  server: {
    proxy: {
      '/api': { target: backend, changeOrigin: true },
      '/chat': { target: aiService, changeOrigin: true },
    },
  },
  test: { environment: 'jsdom', setupFiles: ['./src/test-setup.ts'], exclude: [...configDefaults.exclude, '**/*.browser.spec.ts'] },
})
