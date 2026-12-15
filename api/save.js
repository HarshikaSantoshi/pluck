// POST { text?, image?, note?, source? } -> saves one item to the bank.
// Text grabs are saved as-is. Picture grabs get the text read out of them by Gemini.
import { authed, cors, parseImage, gemini, readIndex, writeIndex, putImage, newId } from '../lib/core.js';

const READ_PROMPT = `Read this screenshot. Return JSON with:
"title": a short title (max 8 words) for what this is,
"text": all the readable text in it, in reading order, keeping line breaks,
"links": any URLs or @handles visible,
"tags": 1-4 lowercase topic tags.`;

const TEXT_PROMPT = `Here is a snippet someone saved. Return JSON with "title" (max 8 words) and "tags" (1-4 lowercase topic tags).\n\n`;

export default async function handler(req, res) {
  if (cors(req, res)) return;
  if (req.method !== 'POST') return res.status(405).json({ error: 'Use POST.' });
  if (!authed(req, res)) return;

  const { text = '', note = '', source = '' } = req.body || {};
  const img = parseImage(req.body?.image);
  if (!text.trim() && !img) return res.status(400).json({ error: 'Send text or an image.' });

  const id = newId();
  const item = { id, created: new Date().toISOString(), kind: img ? 'image' : 'text', note, source, text, links: [], tags: [], title: '' };

  try {
    const meta = JSON.parse(await gemini(img ? READ_PROMPT : TEXT_PROMPT + text.slice(0, 4000), img, { json: true }));
    item.title = meta.title || '';
    item.tags = Array.isArray(meta.tags) ? meta.tags.slice(0, 4) : [];
    if (img) {
      item.text = meta.text || '';
      item.links = Array.isArray(meta.links) ? meta.links : [];
    }
  } catch (e) {
    item.title = img ? 'Screenshot' : text.slice(0, 50);
    item.warning = 'Could not read it with Gemini: ' + e.message;
  }
  if (!img) item.links = [...new Set(text.match(/https?:\/\/[^\s)>\]]+/g) || [])];

  if (img) item.image = await putImage(id, img);
  const items = await readIndex();
  items.unshift(item);
  await writeIndex(items);
  res.status(200).json({ ok: true, item });
}
