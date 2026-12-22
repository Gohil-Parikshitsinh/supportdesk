import { gzipSync } from 'node:zlib'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const BUDGET_BYTES = 60 * 1024

const here = path.dirname(fileURLToPath(import.meta.url))
const distFile = path.join(here, '..', 'dist', 'widget.js')

const source = readFileSync(distFile)
const gzipped = gzipSync(source, { level: 9 })

const rawKb = (source.length / 1024).toFixed(1)
const gzipKb = (gzipped.length / 1024).toFixed(1)

console.log(`widget.js: ${rawKb} KB raw, ${gzipKb} KB gzipped (budget: 60 KB gzipped)`)

if (gzipped.length > BUDGET_BYTES) {
  console.error(`FAIL: widget.js is ${gzipKb} KB gzipped, over the 60 KB budget.`)
  process.exit(1)
}
console.log('PASS: under budget.')
