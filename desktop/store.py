"""
The folder bank: every grab is plain files in one folder (OneDrive or Documents\\Pluck).

  2026-12-14 203512.md    the text, with a small header (title, tags, links, note)
  2026-12-14 203512.jpg   the picture, for picture grabs

Any picture dropped in the folder without a .md (for example from the iPhone Shortcut
through OneDrive) shows up too, and gets its text read the next time Pluck has a Gemini key.
"""
import json
import re
from datetime import datetime
from pathlib import Path

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic"}
FIELDS = ("id", "created", "kind", "source", "image", "title", "tags", "links", "note")


def _stem_now(folder):
    base = datetime.now().strftime("%Y-%m-%d %H%M%S")
    stem, n = base, 2
    while any((folder / f"{stem}{ext}").exists() for ext in [".md", *IMAGE_EXT]):
        stem, n = f"{base}-{n}", n + 1
    return stem


def write_md(path, item, text):
    head = ["---"] + [f"{k}: {json.dumps(item.get(k), ensure_ascii=False)}" for k in FIELDS if item.get(k) not in (None, "", [])]
    path.write_text("\n".join(head + ["---", "", (text or "").strip(), ""]), encoding="utf-8")


def read_md(path):
    raw = path.read_text(encoding="utf-8", errors="replace")
    item, body = {}, raw
    m = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n?(.*)$", raw, re.S)
    if m:
        for line in m.group(1).splitlines():
            k, _, v = line.partition(":")
            try:
                item[k.strip()] = json.loads(v.strip())
            except json.JSONDecodeError:
                item[k.strip()] = v.strip()
        body = m.group(2)
    item["text"] = body.strip()
    item["id"] = path.stem
    item.setdefault("created", datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds"))
    item.setdefault("kind", "image" if item.get("image") else "text")
    item.setdefault("title", "")
    return item


class FolderBank:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)

    def save(self, *, text="", image_bytes=None, image_ext=".jpg", title="", tags=(), links=(), note="", source="windows"):
        stem = _stem_now(self.folder)
        item = {"id": stem, "created": datetime.now().isoformat(timespec="seconds"),
                "kind": "image" if image_bytes else "text", "source": source,
                "title": title, "tags": list(tags), "links": list(links), "note": note}
        if image_bytes:
            name = stem + image_ext
            (self.folder / name).write_bytes(image_bytes)
            item["image"] = name
        write_md(self.folder / f"{stem}.md", item, text)
        item["text"] = text
        return item

    def items(self):
        out, used = [], set()
        for md in self.folder.glob("*.md"):
            try:
                it = read_md(md)
            except OSError:
                continue
            if it.get("image"):
                used.add(it["image"].lower())
            out.append(it)
        for f in self.folder.iterdir():
            if f.suffix.lower() in IMAGE_EXT and f.name.lower() not in used:
                out.append({"id": f.stem, "kind": "image", "image": f.name, "title": "", "text": "",
                            "pending": True, "source": "",
                            "created": datetime.fromtimestamp(f.stat().st_mtime).isoformat(timespec="seconds")})
        out.sort(key=lambda i: i.get("created", ""), reverse=True)
        return out

    def find(self, item_id):
        return next((i for i in self.items() if i["id"] == item_id), None)

    def image_path(self, item_id):
        it = self.find(item_id)
        if it and it.get("image"):
            p = self.folder / it["image"]
            return p if p.exists() else None
        return None

    def delete(self, item_id):
        it = self.find(item_id)
        if not it:
            return False
        for name in (f"{item_id}.md", it.get("image")):
            if name and (self.folder / name).exists():
                (self.folder / name).unlink()
        return True

    def pending(self):
        return [i for i in self.items() if i.get("pending")]

    def fill_in(self, item, meta):
        """Write the text Gemini read for a picture that came in without one."""
        new = {"id": item["id"], "created": item["created"], "kind": "image", "image": item["image"],
               "source": item.get("source") or "phone", "title": meta.get("title", ""),
               "tags": meta.get("tags", []), "links": meta.get("links", [])}
        write_md(self.folder / f"{Path(item['image']).stem}.md", new, meta.get("text", ""))
