import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Serveur de développement volontairement restreint à l'interface de
// bouclage : rien n'est exposé au-delà du poste de travail.
export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
  },
  preview: {
    host: '127.0.0.1',
    port: 4173,
    strictPort: true,
  },
})
