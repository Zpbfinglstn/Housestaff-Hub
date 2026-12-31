import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import fs from 'fs';
import path from 'path';

// The built site contains these packages, and their licenses ask that the notices
// go along with every copy: /licenses.txt, made from what is really installed.
function licenses() {
  return {
    name: 'licenses',
    apply: 'build',
    generateBundle() {
      const { packages } = JSON.parse(fs.readFileSync(path.resolve(__dirname, 'package-lock.json'), 'utf8'));
      const texts = Object.entries(packages)
        .filter(([folder, about]) => folder && (!about.dev || folder === 'node_modules/tailwindcss'))
        .map(([folder, about]) => {
          const files = fs.readdirSync(path.resolve(__dirname, folder)).filter((file) => /^(licen[cs]e|copyright|notice)/i.test(file));
          if (!files.length) throw new Error(`${folder} has no license file`);
          const text = files.map((file) => fs.readFileSync(path.resolve(__dirname, folder, file), 'utf8').trim());
          return [`${folder.split('node_modules/').pop()} ${about.version} (${about.license})`, ...text].join('\n\n');
        });
      this.emitFile({ type: 'asset', fileName: 'licenses.txt', source: `${texts.join(`\n\n${'='.repeat(72)}\n\n`)}\n` });
    },
  };
}

export default defineConfig({
  plugins: [react(), licenses()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  build: {
    assetsInlineLimit: 0, // the CSP (font-src 'self') blocks data: fonts
    chunkSizeWarningLimit: 1000, // one bundle on purpose; the warning reads like a failure
  },
  server: {
    host: 'localhost', // the dev server must not be reachable from the network
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://localhost:8010',
        changeOrigin: true,
      },
    },
  },
});
