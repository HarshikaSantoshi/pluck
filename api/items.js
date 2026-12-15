// GET -> all items (newest first). DELETE ?id= -> remove one. PATCH { id, note } -> edit note.
import { authed, cors, readIndex, writeIndex, deleteImage } from '../lib/core.js';

export default async function handler(req, res) {
  if (cors(req, res)) return;
  if (!authed(req, res)) return;
  res.setHeader('Cache-Control', 'no-store');

  if (req.method === 'GET') return res.status(200).json({ items: await readIndex() });

  if (req.method === 'DELETE') {
    const id = req.query.id;
    const items = await readIndex();
    const gone = items.find(i => i.id === id);
    if (!gone) return res.status(404).json({ error: 'No item with that id.' });
    if (gone.image) await deleteImage(gone.image);
    await writeIndex(items.filter(i => i.id !== id));
    return res.status(200).json({ ok: true });
  }

  if (req.method === 'PATCH') {
    const { id, note = '' } = req.body || {};
    const items = await readIndex();
    const it = items.find(i => i.id === id);
    if (!it) return res.status(404).json({ error: 'No item with that id.' });
    it.note = note;
    await writeIndex(items);
    return res.status(200).json({ ok: true, item: it });
  }
  res.status(405).json({ error: 'Use GET, PATCH or DELETE.' });
}
