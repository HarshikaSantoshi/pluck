"""Settings, and the AI calls: straight to Gemini with your own key, or through your own Pluck bank."""
import base64
import io
import json
import os
import re
from pathlib import Path

import requests

APPDATA = Path(os.getenv("APPDATA") or Path.home() / ".config") / "Pluck"
SETTINGS_FILE = APPDATA / "settings.json"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def default_folder():
    od = os.getenv("OneDrive") or os.getenv("OneDriveConsumer")
    if od and Path(od).exists():
        return str(Path(od) / "Pluck")
    return str(Path.home() / "Documents" / "Pluck")


DEFAULTS = {
    "gemini_key": "",
    "model": "gemini-3.5-flash-lite",
    "folder": "",
    "hotkey": "ctrl+shift+space",
    "show_draft": False,
    "bank_url": "",
    "bank_key": "",
}


def load_settings(env_dir=None):
    s = dict(DEFAULTS)
    if SETTINGS_FILE.exists():
        try:
            s.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            pass
    # a .env next to the script still works (handy while developing)
    env = {}
    if env_dir and (Path(env_dir) / ".env").exists():
        for line in (Path(env_dir) / ".env").read_text(encoding="utf-8").splitlines():
            m = re.match(r"^\s*([A-Z_]+)\s*=\s*(.*?)\s*$", line)
            if m:
                env[m.group(1)] = m.group(2).strip("\"'")
    env.update({k: v for k, v in os.environ.items() if k.startswith(("PLUCK_", "GEMINI_"))})
    for key, name in (("gemini_key", "GEMINI_API_KEY"), ("bank_url", "PLUCK_URL"), ("bank_key", "PLUCK_KEY"),
                      ("hotkey", "PLUCK_HOTKEY"), ("folder", "PLUCK_FOLDER")):
        if env.get(name) and not s.get(key):
            s[key] = env[name]
    if env.get("PLUCK_DRAFT", "").lower() in ("1", "on", "true", "yes"):
        s["show_draft"] = True
    s["folder"] = s["folder"] or default_folder()
    s["bank_url"] = s["bank_url"].rstrip("/")
    return s


def save_settings(s):
    APPDATA.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(s, indent=2), encoding="utf-8")


def first_run():
    return not SETTINGS_FILE.exists()


# ---------------------------------------------------------------- prompts (same as the web bank)

READ = ('Read this screenshot. Return JSON with: "title": a short title (max 8 words) for what this is, '
        '"text": all the readable text in it, in reading order, keeping line breaks, '
        '"links": any URLs or @handles visible, "tags": 1-4 lowercase topic tags.')
TAGS = 'Here is a snippet someone saved. Return JSON with "title" (max 8 words) and "tags" (1-4 lowercase topic tags).\n\n'
DRAFT = ("You are drafting a reply or comment for the user to post as themselves. Look at the post or message in what "
         "they captured and write ONE reply they could post. Sound like a real person: casual, specific to the content, "
         "no hashtags, no emojis unless the post uses them, no \"Great post!\" openers, proper capitalization and "
         "punctuation. Keep it under 60 words unless asked otherwise. Return only the reply text.")
ASK = ("Answer the user's question about what they captured. Be direct and concise. "
       "If they gave no question, explain what it is and anything useful to know about it.")
PLAIN = "Return all the readable text in this, in reading order, keeping line breaks. Include any URLs. Return only the text."


class NoAI(Exception):
    pass


def jpeg(img, longest=2000):
    img = img.convert("RGB")
    if max(img.size) > longest:
        img.thumbnail((longest, longest))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()


class Brain:
    def __init__(self, settings):
        self.s = settings

    @property
    def has_ai(self):
        return bool(self.s.get("gemini_key") or (self.s.get("bank_url") and self.s.get("bank_key")))

    @property
    def has_bank(self):
        return bool(self.s.get("bank_url") and self.s.get("bank_key"))

    # -- low level
    def gemini(self, prompt, image_bytes=None, mime="image/jpeg", as_json=False):
        parts = [{"text": prompt}]
        if image_bytes:
            parts.append({"inline_data": {"mime_type": mime, "data": base64.b64encode(image_bytes).decode()}})
        body = {"contents": [{"role": "user", "parts": parts}]}
        if as_json:
            body["generationConfig"] = {"responseMimeType": "application/json"}
        r = requests.post(GEMINI_URL.format(model=self.s.get("model") or DEFAULTS["model"]), json=body, timeout=90,
                          headers={"x-goog-api-key": self.s["gemini_key"]})
        data = r.json()
        if not r.ok:
            raise RuntimeError(data.get("error", {}).get("message") or f"Gemini said {r.status_code}")
        cands = data.get("candidates") or [{}]
        return "".join(p.get("text", "") for p in cands[0].get("content", {}).get("parts", [])).strip()

    def bank(self, path, payload):
        r = requests.post(self.s["bank_url"] + path, json=payload, timeout=90,
                          headers={"Authorization": f"Bearer {self.s['bank_key']}"})
        data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if not r.ok:
            raise RuntimeError(data.get("error") or f"Bank said {r.status_code}")
        return data

    # -- what the app uses
    def answer(self, mode, text="", image_bytes=None, question=""):
        """mode: ask | draft | read"""
        if self.s.get("gemini_key"):
            prompt = {"draft": DRAFT, "read": PLAIN}.get(mode, ASK)
            if question.strip():
                prompt += f"\n\n{'Extra direction' if mode == 'draft' else 'Question'}: {question}"
            if text.strip():
                prompt += f'\n\nCaptured text:\n"""\n{text[:20000]}\n"""'
            return self.gemini(prompt, image_bytes)
        if self.has_bank:
            payload = {"mode": mode, "question": question, "text": text}
            if image_bytes:
                payload["image"] = "data:image/jpeg;base64," + base64.b64encode(image_bytes).decode()
            return self.bank("/api/ask", payload)["answer"]
        raise NoAI("Add a free Gemini key in Pluck's settings to use Ask.")

    def describe(self, text="", image_bytes=None, mime="image/jpeg"):
        """Title, tags, links (and text for pictures). Never raises: saving must still work offline."""
        meta = {"title": "", "tags": [], "links": [], "text": text}
        if self.s.get("gemini_key"):
            try:
                got = json.loads(self.gemini(READ if image_bytes else TAGS + text[:4000], image_bytes, mime, as_json=True))
                meta.update({k: got[k] for k in ("title", "tags", "links", "text") if k in got and (image_bytes or k != "text")})
            except Exception as e:  # noqa: BLE001
                meta["warning"] = str(e)
        if not image_bytes:
            meta["links"] = sorted(set(re.findall(r"https?://[^\s)>\]]+", text)))
            meta["title"] = meta["title"] or text.strip().splitlines()[0][:60] if text.strip() else meta["title"]
        return meta
