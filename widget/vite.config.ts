import { defineConfig } from 'vite'

// Library build producing exactly one script, `dist/widget.js`: no code
// splitting, no external chunks, so `<script src=".../widget.js">` is
// the whole thing. No UI framework dependency (see docs/DECISIONS.md
// P3-008) -- this is the only way to stay under the 60 KB gzipped budget.
export default defineConfig({
  build: {
    outDir: 'dist',
    cssCodeSplit: false,
    lib: {
      entry: 'src/main.ts',
      name: 'SupportDeskWidget',
      formats: ['iife'],
      fileName: () => 'widget.js',
    },
    target: 'es2020',
  },
})
