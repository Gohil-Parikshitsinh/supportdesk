/**
 * `@monaco-editor/react` defaults to loading Monaco from a CDN
 * (jsdelivr), which this sandbox's network doesn't allow and a real
 * deployment shouldn't depend on either. Point its loader at the
 * `monaco-editor` npm package already bundled by Vite instead, with a
 * single web worker (no language-specific workers needed: Monaco's
 * built-in YAML tokenizer is syntax-highlighting only, and all real
 * validation comes from `/v1/config/validate`, not a language server).
 */
import { loader } from '@monaco-editor/react'
import * as monaco from 'monaco-editor'
import EditorWorker from 'monaco-editor/editor/editor.worker?worker'

self.MonacoEnvironment = {
  getWorker() {
    return new EditorWorker()
  },
}

loader.config({ monaco })
