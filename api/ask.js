// POST { mode: "ask" | "draft" | "read", question?, text?, image? } -> { answer }
// Nothing is stored. Used by the desktop popup and the iPhone Shortcut.
import { authed, cors, parseImage, gemini } from '../lib/core.js';

const DRAFT = `You are drafting a reply or comment for the user to post as themselves.
Look at the post or message in what they captured and write ONE reply they could post.
Sound like a real person: casual, specific to the content, no hashtags, no emojis unless the post uses them,
no "Great post!" openers, proper capitalization and punctuation. Keep it under 60 words unless asked otherwise.
Return only the reply text.`;

const READ = `Return all the readable text in this, in reading order, keeping line breaks. Include any URLs. Return only the text.`;

const ASK = `Answer the user's question about what they captured. Be direct and concise.
If they gave no question, explain what it is and anything useful to know about it.`;

export default async function handler(req, res) {
  if (cors(req, res)) return;
  if (req.method !== 'POST') return res.status(405).json({ error: 'Use POST.' });
  if (!authed(req, res)) return;

  const { mode = 'ask', question = '', text = '' } = req.body || {};
  const img = parseImage(req.body?.image);
  if (!text.trim() && !img) return res.status(400).json({ error: 'Send text or an image.' });

  let prompt = mode === 'draft' ? DRAFT : mode === 'read' ? READ : ASK;
  if (question.trim()) prompt += `\n\n${mode === 'draft' ? 'Extra direction' : 'Question'}: ${question}`;
  if (text.trim()) prompt += `\n\nCaptured text:\n"""\n${text.slice(0, 20000)}\n"""`;

  try {
    res.status(200).json({ answer: await gemini(prompt, img) });
  } catch (e) {
    res.status(502).json({ error: e.message });
  }
}
