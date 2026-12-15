// Shared helpers: auth, Gemini calls, and the bank index in private Blob storage.
import { put as blobPut, get as blobGet, del as blobDel } from '@vercel/blob';
import fs from 'node:fs/promises';
import path from 'node:path';

// Local mode: with no Blob token (e.g. testing with dev-server.js), files go in ./.data instead.
const LOCAL = !process.env.BLOB_READ_WRITE_TOKEN;
const DATA = path.resolve('.data');
async function put(p, body, opts) {
  if (!LOCAL) return blobPut(p, body, opts);
  const f = path.join(DATA, p);
  await fs.mkdir(path.dirname(f), { recursive: true });
  await fs.writeFile(f, body);
  await fs.writeFile(f + '.type', opts.contentType || 'application/octet-stream');
  return { pathname: p };
}
async function get(p, opts) {
  if (!LOCAL) return blobGet(p, opts);
  try {
    const f = path.join(DATA, p);
    const buf = await fs.readFile(f);
    const type = await fs.readFile(f + '.type', 'utf8').catch(() => 'application/octet-stream');
    return { statusCode: 200, stream: new Blob([buf]).stream(), blob: { contentType: type, size: buf.length } };
  } catch { return null; }
}
async function del(p) {
  if (!LOCAL) return blobDel(p);
  const f = path.join(DATA, p);
  await fs.rm(f, { force: true }); await fs.rm(f + '.type', { force: true });
}

const INDEX = 'pluck/index.json';
const MODEL = process.env.GEMINI_MODEL || 'gemini-3.5-flash-lite';

export function authed(req, res) {
  const key = process.env.PLUCK_KEY;
  const sent = (req.headers.authorization || '').replace(/^Bearer\s+/i, '');
  if (!key || sent !== key) {
    res.status(401).json({ error: 'Wrong or missing key.' });
    return false;
  }
  return true;
}

export function cors(req, res) {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Headers', 'Authorization, Content-Type');
  res.setHeader('Access-Control-Allow-Methods', 'GET, POST, DELETE, OPTIONS');
  if (req.method === 'OPTIONS') { res.status(204).end(); return true; }
  return false;
}

// "data:image/png;base64,AAAA" or plain base64 -> { mime, b64 }
export function parseImage(image) {
  if (!image) return null;
  const m = /^data:([\w/+.-]+);base64,(.*)$/s.exec(image);
  const b64 = (m ? m[2] : image).replace(/\s/g, '');
  const mime = m ? m[1] : sniff(b64);
  return { mime, b64 };
}
function sniff(b64) {
  if (b64.startsWith('/9j/')) return 'image/jpeg';
  if (b64.startsWith('iVBOR')) return 'image/png';
  if (b64.startsWith('UklGR')) return 'image/webp';
  if (b64.startsWith('AAAA')) return 'image/heic';
  return 'image/jpeg';
}

export async function gemini(prompt, img, { json = false } = {}) {
  const parts = [{ text: prompt }];
  if (img) parts.push({ inline_data: { mime_type: img.mime, data: img.b64 } });
  const body = { contents: [{ role: 'user', parts }] };
  if (json) body.generationConfig = { responseMimeType: 'application/json' };
  const r = await fetch(
    `https://generativelanguage.googleapis.com/v1beta/models/${MODEL}:generateContent`,
    { method: 'POST', headers: { 'Content-Type': 'application/json', 'x-goog-api-key': process.env.GEMINI_API_KEY }, body: JSON.stringify(body) }
  );
  const data = await r.json();
  if (!r.ok) throw new Error(data?.error?.message || `Gemini error ${r.status}`);
  return (data.candidates?.[0]?.content?.parts || []).map(p => p.text || '').join('').trim();
}

export async function readIndex() {
  try {
    const r = await get(INDEX, { access: 'private', useCache: false });
    if (!r) return [];
    return JSON.parse(await new Response(r.stream).text());
  } catch (e) {
    if (e?.name === 'BlobNotFoundError' || /not found/i.test(e?.message || '')) return [];
    throw e;
  }
}

export async function writeIndex(items) {
  await put(INDEX, JSON.stringify(items), {
    access: 'private', contentType: 'application/json',
    addRandomSuffix: false, allowOverwrite: true, cacheControlMaxAge: 60,
  });
}

export async function putImage(id, img) {
  const ext = (img.mime.split('/')[1] || 'jpg').replace('jpeg', 'jpg');
  const blob = await put(`pluck/img/${id}.${ext}`, Buffer.from(img.b64, 'base64'), {
    access: 'private', contentType: img.mime, addRandomSuffix: false,
  });
  return blob.pathname;
}

export async function readImage(pathname) {
  return get(pathname, { access: 'private' });
}

export async function deleteImage(pathname) {
  try { await del(pathname); } catch {}
}

export const newId = () =>
  new Date().toISOString().replace(/\D/g, '').slice(0, 14) + Math.random().toString(36).slice(2, 6);
