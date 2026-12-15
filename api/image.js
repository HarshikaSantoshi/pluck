// GET ?id= -> the saved screenshot (private; needs the key).
import { authed, cors, readIndex, readImage } from '../lib/core.js';
import { Readable } from 'node:stream';

export default async function handler(req, res) {
  if (cors(req, res)) return;
  if (!authed(req, res)) return;
  const it = (await readIndex()).find(i => i.id === req.query.id);
  if (!it?.image) return res.status(404).json({ error: 'No picture for that id.' });
  const r = await readImage(it.image);
  if (!r) return res.status(404).json({ error: 'Picture is missing from storage.' });
  res.setHeader('Content-Type', r.blob.contentType || 'image/jpeg');
  res.setHeader('Cache-Control', 'private, max-age=86400');
  Readable.fromWeb(r.stream).pipe(res);
}
