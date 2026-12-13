import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'
import { compressedAssets } from './compressed-assets.mjs'
import { planReview, version } from './package.json'

export default defineConfig(({ mode }) => {
  const base = (loadEnv(mode, '.', 'APP_').APP_BASE_PATH || '/plan-review').replace(/\/$/, '')
  if (!/^\/[a-zA-Z0-9_-]+(?:\/[a-zA-Z0-9_-]+)*$/.test(base)) throw new Error('Invalid APP_BASE_PATH')
  return {
    base: base + '/',
    plugins: [
      react(),
      compressedAssets(),
      {
        name: 'deployment-contract',
        generateBundle() {
          this.emitFile({
            type: 'asset',
            fileName: 'app-build.json',
            source: JSON.stringify({ version, base_path: base, ...planReview }),
          })
        },
      },
    ],
    server: { proxy: { [base + '/api']: 'http://127.0.0.1:3350' } },
  }
})
