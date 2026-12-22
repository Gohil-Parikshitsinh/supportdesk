// Minimal static file server for widget/demo.html + dist/widget.js, used
// by the Playwright smoke test (web/playwright.config.ts) and for local
// manual checks. No dependencies: just node:http + node:fs.
import { createServer } from 'node:http'
import { readFile } from 'node:fs/promises'
import { extname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = join(fileURLToPath(import.meta.url), '..', '..')
const PORT = Number(process.env.PORT ?? 4174)

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
}

const server = createServer(async (req, res) => {
  const urlPath = (req.url === '/' ? '/demo.html' : req.url ?? '/demo.html').split('?')[0]
  const filePath = join(ROOT, urlPath)
  try {
    const body = await readFile(filePath)
    res.writeHead(200, { 'Content-Type': MIME[extname(filePath)] ?? 'application/octet-stream' })
    res.end(body)
  } catch {
    res.writeHead(404)
    res.end('Not found')
  }
})

server.listen(PORT, () => {
  console.log(`widget demo server listening on http://localhost:${PORT}`)
})
