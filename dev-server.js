// Run Pluck on your own laptop: `node dev-server.js`, then open http://localhost:3000
// Reads keys from .env. Without a Blob token, saves go to the .data folder here.
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';

for (const line of (fs.existsSync('.env') ? fs.readFileSync('.env', 'utf8') : '').split(/\r?\n/)) {
  const m = /^\s*([A-Z_]+)\s*=\s*(.*)\s*$/.exec(line);
  if (m && !process.env[m[1]]) process.env[m[1]] = m[2].replace(/^["']|["']$/g, '');
}
if (!process.env.PLUCK_KEY || !process.env.GEMINI_API_KEY) {
  console.error('Put PLUCK_KEY and GEMINI_API_KEY in a .env file in this folder first (see .env.example).');
  process.exit(1);
}

const routes = {};
for (const name of ['ask', 'save', 'items', 'image']) routes[name] = (await import(`./api/${name}.js`)).default;
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png' };

http.createServer(async (req, res) => {
  const url = new URL(req.url, 'http://localhost');
  res.status = c => { res.statusCode = c; return res; };
  res.json = d => { res.setHeader('Content-Type', 'application/json'); res.end(JSON.stringify(d)); return res; };

  const api = /^\/api\/(\w+)$/.exec(url.pathname);
  if (api) {
    const handler = routes[api[1]];
    if (!handler) return res.status(404).json({ error: 'No such route.' });
    req.query = Object.fromEntries(url.searchParams);
    const chunks = []; for await (const c of req) chunks.push(c);
    const raw = Buffer.concat(chunks).toString();
    try { req.body = raw ? JSON.parse(raw) : {}; } catch { return res.status(400).json({ error: 'Body must be JSON.' }); }
    try { await handler(req, res); } catch (e) { console.error(e); if (!res.headersSent) res.status(500).json({ error: e.message }); }
    console.log(req.method, url.pathname, res.statusCode);
    return;
  }
  let p = url.pathname === '/' ? '/index.html' : url.pathname;
  if (!path.extname(p)) p += '.html';
  const file = path.join('public', path.normalize(p));
  if (!file.startsWith('public') || !fs.existsSync(file)) { res.statusCode = 404; return res.end('Not found'); }
  res.setHeader('Content-Type', TYPES[path.extname(file)] || 'application/octet-stream');
  fs.createReadStream(file).pipe(res);
}).listen(3000, () => console.log(`Pluck is running locally at http://localhost:3000 (saves go to ${process.env.BLOB_READ_WRITE_TOKEN ? 'Vercel Blob' : 'the .data folder'})`));
