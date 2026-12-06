import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const base = process.env.SANCTUM_BASE || '/';
const outDir = process.env.SANCTUM_OUT_DIR || 'dist';

export default defineConfig({
  base,
  plugins: [react()],
  build: {
    outDir,
    emptyOutDir: true,
    target: 'es2020',
    cssCodeSplit: true,
    rollupOptions: {
      output: {
        manualChunks: {
          'vendor-react': ['react', 'react-dom', 'react-router-dom'],
          'vendor-icons': ['lucide-react'],
        },
      },
    },
  },
  server: {
    host: '127.0.0.1',
    port: 8765,
    strictPort: true,
  },
  preview: {
    host: '127.0.0.1',
    port: 8765,
    strictPort: true,
  },
});
