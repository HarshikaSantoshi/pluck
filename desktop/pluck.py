"""
Pluck for Windows: press Ctrl+Shift+Space anywhere.
- If text is highlighted, Pluck grabs the text (and its links).
- Otherwise you drag a box around part of the screen.
The grab is copied right away. Then pick: Ask, Save, Send to (Claude, ChatGPT, Cursor,
WhatsApp, ...), Notepad or Word. Nothing is stored unless you press Save.
"""
import ctypes
import io
import json
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.parse
import webbrowser
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUNDLE = Path(getattr(sys, "_MEIPASS", HERE))  # where bundled files live inside Pluck.exe

try:  # sharp, correctly-placed capture on scaled displays
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

import win32clipboard
import win32con
import win32gui
from PIL import Image, ImageEnhance, ImageGrab, ImageTk
import pystray

import brain
import localserver
from store import FolderBank

SETTINGS = brain.load_settings(env_dir=HERE)
BRAIN = brain.Brain(SETTINGS)
BANK = FolderBank(SETTINGS["folder"])
TEMP = brain.APPDATA / "grabs"
TEMP.mkdir(parents=True, exist_ok=True)


def load_targets():
    own = brain.APPDATA / "targets.json"  # your own list, if you made one
    src = own if own.exists() else BUNDLE / "targets.json"
    return json.loads(src.read_text(encoding="utf-8"))["targets"]


TARGETS = load_targets()

INK, PAPER, MUTED, ACCENT, LINE = "#1d1b26", "#fbfaf7", "#6b6878", "#3a5bd9", "#dcd9e3"
FONT = ("Segoe UI", 10)

# ---------------------------------------------------------------- clipboard

def clip_read():
    """Return (text, dib_bytes) currently on the clipboard."""
    text = dib = None
    for _ in range(5):
        try:
            win32clipboard.OpenClipboard()
            break
        except Exception:
            time.sleep(0.05)
    else:
        return None, None
    try:
        if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
            text = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
        if win32clipboard.IsClipboardFormatAvailable(win32con.CF_DIB):
            dib = win32clipboard.GetClipboardData(win32con.CF_DIB)
    finally:
        win32clipboard.CloseClipboard()
    return text, dib


_HISTORY_OK = None
_PNG = None


def clip_write(text=None, dib=None, png=None):
    """Put text and/or a picture on the clipboard, and tell Windows it may go in Win+V history."""
    global _HISTORY_OK, _PNG
    if _HISTORY_OK is None:
        _HISTORY_OK = win32clipboard.RegisterClipboardFormat("CanIncludeInClipboardHistory")
        _PNG = win32clipboard.RegisterClipboardFormat("PNG")
    for _ in range(10):
        try:
            win32clipboard.OpenClipboard()
            break
        except Exception:
            time.sleep(0.05)
    try:
        win32clipboard.EmptyClipboard()
        if text is not None:
            win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)
        if dib is not None:
            win32clipboard.SetClipboardData(win32con.CF_DIB, dib)
        if png is not None:
            win32clipboard.SetClipboardData(_PNG, png)
        win32clipboard.SetClipboardData(_HISTORY_OK, (1).to_bytes(4, "little"))
    finally:
        win32clipboard.CloseClipboard()


def image_to_dib(img):
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "BMP")
    return buf.getvalue()[14:]  # strip the BMP file header


def copy_image(img):
    png = io.BytesIO()
    img.save(png, "PNG")
    clip_write(dib=image_to_dib(img), png=png.getvalue())


VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_SPACE, VK_C = 0x10, 0x11, 0x12, 0x5B, 0x20, 0x43
KEYUP = 0x0002


def key_down(vk):
    return ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000


def press_ctrl_c():
    """A clean Ctrl+C: let go of Shift/Alt/Win first so apps never see Ctrl+Shift+C."""
    kb = ctypes.windll.user32.keybd_event
    for vk in (VK_SHIFT, VK_MENU, VK_LWIN):
        kb(vk, 0, KEYUP, 0)
    kb(VK_CONTROL, 0, 0, 0)
    kb(VK_C, 0, 0, 0)
    kb(VK_C, 0, KEYUP, 0)
    kb(VK_CONTROL, 0, KEYUP, 0)


def grab_selected_text():
    """Press Ctrl+C for the user. If the clipboard changes to text, that was a selection (and it stays copied)."""
    for _ in range(80):  # wait (up to 2s) until the hotkey keys are physically let go
        if not any(key_down(k) for k in (VK_SHIFT, VK_CONTROL, VK_MENU, VK_SPACE)):
            break
        time.sleep(0.025)
    time.sleep(0.03)
    before = win32clipboard.GetClipboardSequenceNumber()
    press_ctrl_c()
    deadline = time.time() + 0.35
    while time.time() < deadline and win32clipboard.GetClipboardSequenceNumber() == before:
        time.sleep(0.02)
    if win32clipboard.GetClipboardSequenceNumber() == before:
        return None
    time.sleep(0.03)
    text, _ = clip_read()
    return text if text and text.strip() else None

# ---------------------------------------------------------------- saving and opening

def stamp():
    return datetime.now().strftime("%Y-%m-%d %H%M%S")


def save_grab(text="", img=None, image_bytes=None, note="", source="windows"):
    """Save to the folder bank (and to your web bank too, if you set one up)."""
    if img is not None and image_bytes is None:
        image_bytes = brain.jpeg(img)
    meta = None
    if BRAIN.has_bank:
        try:
            import base64
            payload = {"text": text, "note": note, "source": source}
            if image_bytes:
                payload["image"] = "data:image/jpeg;base64," + base64.b64encode(image_bytes).decode()
            meta = BRAIN.bank("/api/save", payload)["item"]
        except Exception as e:  # noqa: BLE001  the folder copy still gets saved
            print("Web bank save failed:", e)
    if meta is None:
        meta = BRAIN.describe(text=text, image_bytes=image_bytes)
    return BANK.save(text=meta.get("text") or text, image_bytes=image_bytes, title=meta.get("title", ""),
                     tags=meta.get("tags", []), links=meta.get("links", []), note=note, source=source)


def read_waiting_pictures():
    """Pictures that arrived without text (e.g. from the iPhone via OneDrive): read them now."""
    if not SETTINGS.get("gemini_key"):
        return
    for it in BANK.pending()[:10]:
        p = BANK.folder / it["image"]
        try:
            data = p.read_bytes()
            if p.suffix.lower() in (".png", ".webp", ".heic"):
                data = brain.jpeg(Image.open(io.BytesIO(data)))
            BANK.fill_in(it, BRAIN.describe(image_bytes=data))
        except Exception as e:  # noqa: BLE001
            print("Couldn't read", p.name, e)


def open_notepad(text):
    p = TEMP / f"{stamp()}.txt"
    p.write_text(text, encoding="utf-8")
    subprocess.Popen(["notepad.exe", str(p)])


def open_word(text, img):
    from docx import Document
    from docx.shared import Inches
    doc = Document()
    doc.add_heading(f"Pluck - {datetime.now():%b %d, %Y %I:%M %p}", level=2)
    if img is not None:
        pic = TEMP / f"{stamp()}.png"
        img.save(pic)
        doc.add_picture(str(pic), width=Inches(6))
    for para in (text or "").split("\n"):
        doc.add_paragraph(para)
    p = TEMP / f"{stamp()}.docx"
    doc.save(p)
    os.startfile(p)

# ---------------------------------------------------------------- send to apps

def focus_window(title_part):
    found = []
    def each(h, _):
        if win32gui.IsWindowVisible(h) and title_part.lower() in win32gui.GetWindowText(h).lower():
            found.append(h)
    win32gui.EnumWindows(each, None)
    if not found:
        return False
    h = found[0]
    win32gui.ShowWindow(h, win32con.SW_RESTORE)
    ctypes.windll.user32.keybd_event(VK_MENU, 0, 0, 0)  # lets Windows hand focus to another app
    ctypes.windll.user32.keybd_event(VK_MENU, 0, KEYUP, 0)
    win32gui.SetForegroundWindow(h)
    return True


def send_to(target, text, img):
    """Returns a short message for the popup."""
    if target["type"] == "app":
        copy_image(img) if img is not None else clip_write(text)
        if not focus_window(target.get("title", target["name"])):
            subprocess.Popen(f'start "" {target["start"]}', shell=True)
        return f"Copied. Press Ctrl+V in {target['name']}."
    if img is not None:
        copy_image(img)
        os.startfile(target["image_url"]) if "://" in target["image_url"] and not target["image_url"].startswith("http") \
            else webbrowser.open(target["image_url"])
        return f"Picture copied. Press Ctrl+V in {target['name']}."
    clip_write(text)
    url = target["url"]
    if "{q}" in url:
        url = url.replace("{q}", urllib.parse.quote(text[:1800]))
    os.startfile(url) if not url.startswith("http") else webbrowser.open(url)
    return f"Opened {target['name']}." + ("" if "{q}" in target["url"] else " Text is copied, press Ctrl+V.")

# ---------------------------------------------------------------- region picker

def virtual_screen():
    g = ctypes.windll.user32.GetSystemMetrics
    return g(76), g(77), g(78), g(79)


def pick_region(root, done):
    x, y, w, h = virtual_screen()
    shot = ImageGrab.grab(all_screens=True)
    if shot.size != (w, h):
        shot = shot.resize((w, h))
    dim = ImageEnhance.Brightness(shot).enhance(0.5)

    win = tk.Toplevel(root)
    win.overrideredirect(True)
    win.attributes("-topmost", True)
    win.geometry(f"{w}x{h}+{x}+{y}")
    cv = tk.Canvas(win, width=w, height=h, highlightthickness=0, cursor="crosshair")
    cv.pack()
    bg = ImageTk.PhotoImage(dim)
    cv.create_image(0, 0, image=bg, anchor="nw")
    cv.create_text(w // 2, 40, text="Drag around what you want. Esc to cancel.",
                   fill="white", font=("Segoe UI", 13))
    state = {"start": None, "photo": None, "rect": None, "lit": None}

    def press(e):
        state["start"] = (e.x, e.y)

    def drag(e):
        if not state["start"]:
            return
        x0, y0 = state["start"]
        l, t, r, b = min(x0, e.x), min(y0, e.y), max(x0, e.x), max(y0, e.y)
        if r - l < 2 or b - t < 2:
            return
        state["photo"] = ImageTk.PhotoImage(shot.crop((l, t, r, b)))
        if state["lit"]:
            cv.delete(state["lit"]); cv.delete(state["rect"])
        state["lit"] = cv.create_image(l, t, image=state["photo"], anchor="nw")
        state["rect"] = cv.create_rectangle(l, t, r, b, outline="#8fa8ff", width=2)

    def release(e):
        if not state["start"]:
            return
        x0, y0 = state["start"]
        l, t, r, b = min(x0, e.x), min(y0, e.y), max(x0, e.x), max(y0, e.y)
        win.destroy()
        if r - l > 6 and b - t > 6:
            img = shot.crop((l, t, r, b))
            try:
                copy_image(img)  # copied right away, ready to paste anywhere
            except Exception:
                pass
            done(img)

    cv.bind("<ButtonPress-1>", press)
    cv.bind("<B1-Motion>", drag)
    cv.bind("<ButtonRelease-1>", release)
    win.bind("<Escape>", lambda e: win.destroy())
    win.bg = bg
    win.focus_force()

# ---------------------------------------------------------------- popup

class Popup:
    def __init__(self, root, text=None, img=None):
        self.root, self.text, self.img = root, text, img
        self.read_text = None  # text read from the picture, filled on demand
        w = self.win = tk.Toplevel(root, bg=PAPER)
        w.title("Pluck")
        w.attributes("-topmost", True)
        w.resizable(False, False)
        w.bind("<Escape>", lambda e: w.destroy())

        top = tk.Frame(w, bg=PAPER, padx=14, pady=12)
        top.pack(fill="both")
        kind = "Picture" if img is not None else "Text"
        tk.Label(top, text=f"{kind} copied. Paste it anywhere, or pick an action. Esc closes.", bg=PAPER, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w")

        if img is not None:
            thumb = img.copy()
            thumb.thumbnail((380, 220))
            self.thumb = ImageTk.PhotoImage(thumb)
            tk.Label(top, image=self.thumb, bg=PAPER, bd=1, relief="solid").pack(anchor="w", pady=(4, 10))
        else:
            box = tk.Text(top, height=5, width=52, wrap="word", font=FONT, bg="white", fg=INK,
                          relief="solid", bd=1, padx=6, pady=4)
            box.insert("1.0", text)
            box.configure(state="disabled")
            box.pack(pady=(4, 10))

        self.q = tk.Entry(top, font=FONT, width=52, relief="solid", bd=1, fg=INK)
        self.q.pack(ipady=4)
        self.q.insert(0, "")
        tk.Label(top, text=("Question, direction for the reply, or a note to save with it (optional)"
                            if SETTINGS.get("show_draft") else "Question, or a note to save with it (optional)"),
                 bg=PAPER, fg=MUTED, font=("Segoe UI", 8)).pack(anchor="w", pady=(2, 8))
        self.q.bind("<Return>", lambda e: self.ask("ask"))

        row1 = tk.Frame(top, bg=PAPER); row1.pack(fill="x", pady=2)
        self.btn(row1, "Ask", lambda: self.ask("ask"), primary=True)
        if SETTINGS.get("show_draft"):
            self.btn(row1, "Draft reply", lambda: self.ask("draft"))
        self.btn(row1, "Save", self.save)
        self.menu_btn(row1, "Send to", save_first=False)
        self.menu_btn(row1, "Save + send", save_first=True)

        row2 = tk.Frame(top, bg=PAPER); row2.pack(fill="x", pady=2)
        self.btn(row2, "Copy", self.copy)
        self.btn(row2, "Notepad", lambda: self.with_text(open_notepad))
        self.btn(row2, "Word", lambda: self.with_text(lambda t: open_word(t, self.img)))

        self.status = tk.Label(top, text="", bg=PAPER, fg=MUTED, font=("Segoe UI", 9), anchor="w")
        self.status.pack(fill="x", pady=(8, 0))

        self.out_frame = tk.Frame(top, bg=PAPER)
        self.out = tk.Text(self.out_frame, height=9, width=52, wrap="word", font=FONT, bg="white",
                           fg=INK, relief="solid", bd=1, padx=6, pady=4)
        self.out.pack()
        outrow = tk.Frame(self.out_frame, bg=PAPER); outrow.pack(fill="x", pady=(6, 0))
        self.btn(outrow, "Copy answer", self.copy_answer)

        x, y = root.winfo_pointerxy()
        w.update_idletasks()
        sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
        ww, wh = w.winfo_reqwidth(), w.winfo_reqheight() + 220  # room for the answer box
        w.geometry(f"+{max(10, min(x - ww // 2, sw - ww - 20))}+{max(10, min(y - 60, sh - wh - 60))}")
        w.focus_force()
        self.q.focus_set()

    # widgets
    def btn(self, parent, label, cmd, primary=False):
        b = tk.Button(parent, text=label, command=cmd, font=FONT, relief="flat", cursor="hand2",
                      bg=ACCENT if primary else "#ecebf2", fg="white" if primary else INK,
                      activebackground=INK, activeforeground="white", padx=10, pady=3)
        b.pack(side="left", padx=(0, 6))
        return b

    def menu_btn(self, parent, label, save_first):
        mb = tk.Menubutton(parent, text=label + " ▾", font=FONT, relief="flat", cursor="hand2",
                           bg="#ecebf2", fg=INK, activebackground=INK, activeforeground="white",
                           padx=10, pady=3)
        m = tk.Menu(mb, tearoff=0, font=FONT)
        for t in TARGETS:
            m.add_command(label=t["name"], command=lambda t=t: self.send(t, save_first))
        mb["menu"] = m
        mb.pack(side="left", padx=(0, 6))

    # helpers
    def say(self, msg):
        self.root.after(0, lambda: self.status.configure(text=msg))

    def background(self, work, then=None):
        def run():
            try:
                result = work()
                if then:
                    self.root.after(0, lambda: then(result))
            except brain.NoAI as e:
                self.say(str(e) + " (tray icon > Settings)")
            except Exception as e:
                self.say(f"Didn't work: {e}")
        threading.Thread(target=run, daemon=True).start()

    def image_bytes(self):
        if self.img is None:
            return None
        if not hasattr(self, "_jpeg"):
            self._jpeg = brain.jpeg(self.img)
        return self._jpeg

    def note(self):
        return self.q.get().strip()

    def full_text(self):
        """The grab as text: the selection, or the text read out of the picture."""
        if self.text:
            return self.text
        if self.read_text is None:
            self.read_text = BRAIN.answer("read", image_bytes=self.image_bytes())
        return self.read_text

    # actions
    def ask(self, mode):
        self.say("Thinking..." if mode == "ask" else "Writing a draft...")
        note = self.note()
        def work():
            return BRAIN.answer(mode, text=self.text or "", image_bytes=self.image_bytes(), question=note)
        def show(answer):
            self.out.delete("1.0", "end")
            self.out.insert("1.0", answer)
            self.out_frame.pack(fill="x", pady=(8, 0))
            self.status.configure(text="Draft ready. Edit it here, then copy." if mode == "draft" else "")
        self.background(work, show)

    def do_save(self, note):
        return save_grab(text=self.text or "", img=self.img, image_bytes=self.image_bytes(), note=note)

    def save(self):
        self.say("Saving...")
        note = self.note()
        self.background(lambda: self.do_save(note), lambda item: self.say(f"Saved: {item.get('title') or 'grab'}. Open it from the tray: Open bank."))

    def send(self, target, save_first):
        note = self.note()
        def work():
            if save_first:
                self.say("Saving...")
                self.do_save(note)
            text = self.text or ""
            if note and self.img is None:
                text = f"{note}\n\n{text}"
            return text
        def go(text):
            try:
                msg = send_to(target, text, self.img)
                self.status.configure(text=("Saved. " if save_first else "") + msg)
            except Exception as e:
                self.status.configure(text=f"Couldn't open {target['name']}: {e}")
        self.background(work, go)

    def copy(self):
        if self.img is not None:
            copy_image(self.img)
        else:
            clip_write(self.text)
        self.say("Copied.")

    def copy_answer(self):
        clip_write(self.out.get("1.0", "end").strip())
        self.say("Answer copied.")

    def with_text(self, fn):
        self.say("Reading the picture..." if self.img is not None and self.read_text is None else "")
        self.background(self.full_text, lambda t: (fn(t), self.say("")))

# ---------------------------------------------------------------- hotkey (Windows RegisterHotKey)

MODS = {"ctrl": 0x2, "control": 0x2, "shift": 0x4, "alt": 0x1, "win": 0x8}
KEYS = {"space": 0x20, "enter": 0x0D, "tab": 0x09, "insert": 0x2D, "printscreen": 0x2C}
KEYS.update({f"f{i}": 0x6F + i for i in range(1, 13)})


def parse_hotkey(combo):
    mods, vk = 0x4000, None  # 0x4000 = no auto-repeat
    for part in combo.lower().replace(" ", "").split("+"):
        if part in MODS:
            mods |= MODS[part]
        elif part in KEYS:
            vk = KEYS[part]
        elif len(part) == 1:
            vk = ord(part.upper())
    if vk is None:
        raise ValueError(f"Can't read the hotkey '{combo}'. Try something like ctrl+shift+space.")
    return mods, vk


def listen_hotkey(combo, on_press, on_fail):
    """Runs in its own thread: registers the hotkey with Windows and waits for it."""
    import ctypes.wintypes as wt
    user32 = ctypes.windll.user32
    try:
        mods, vk = parse_hotkey(combo)
    except ValueError as e:
        on_fail(str(e)); return
    if not user32.RegisterHotKey(None, 1, mods, vk):
        on_fail(f"Windows wouldn't give Pluck {combo}. Another app is probably using it. "
                f"Pick another one in Pluck's settings (tray icon > Settings), like ctrl+alt+space.")
        return
    msg = wt.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
        if msg.message == 0x0312:  # WM_HOTKEY
            on_press()

# ---------------------------------------------------------------- settings window

def settings_window(root, on_saved, first=False):
    w = tk.Toplevel(root, bg=PAPER)
    w.title("Pluck settings")
    w.attributes("-topmost", True)
    w.resizable(False, False)
    f = tk.Frame(w, bg=PAPER, padx=18, pady=16)
    f.pack(fill="both")

    def label(text, small=False, **kw):
        tk.Label(f, text=text, bg=PAPER, fg=MUTED if small else INK, justify="left", wraplength=440,
                 font=("Segoe UI", 9 if small else 10, "normal"), **kw).pack(anchor="w")

    if first:
        tk.Label(f, text="Welcome to Pluck", bg=PAPER, fg=INK, font=("Segoe UI", 15, "bold")).pack(anchor="w")
        label(f"Press {SETTINGS['hotkey']} anywhere to grab what's on your screen. It's copied right away. "
              "Everything below is optional.", small=True)
        tk.Frame(f, height=10, bg=PAPER).pack()

    def entry(value, show=None):
        e = tk.Entry(f, font=FONT, width=56, relief="solid", bd=1, fg=INK, show=show or "")
        e.insert(0, value or "")
        e.pack(anchor="w", ipady=3, pady=(2, 10))
        return e

    label("Gemini key (free) — for Ask, and to make saved screenshots searchable")
    gem = entry(SETTINGS.get("gemini_key"), show="•")
    link = tk.Label(f, text="Get a free key at aistudio.google.com/apikey", bg=PAPER, fg=ACCENT, cursor="hand2",
                    font=("Segoe UI", 9, "underline"))
    link.pack(anchor="w", pady=(0, 10))
    link.bind("<Button-1>", lambda e: webbrowser.open("https://aistudio.google.com/apikey"))

    label("Save folder — put it in OneDrive or iCloud Drive to see your saves on your phone too")
    row = tk.Frame(f, bg=PAPER); row.pack(anchor="w", fill="x")
    folder = tk.Entry(row, font=FONT, width=46, relief="solid", bd=1, fg=INK)
    folder.insert(0, SETTINGS.get("folder"))
    folder.pack(side="left", ipady=3)

    def browse():
        from tkinter import filedialog
        d = filedialog.askdirectory(parent=w, initialdir=folder.get() or str(Path.home()))
        if d:
            folder.delete(0, "end"); folder.insert(0, str(Path(d)))
    tk.Button(row, text="Choose…", command=browse, font=FONT, relief="flat", bg="#ecebf2").pack(side="left", padx=6)
    tk.Frame(f, height=10, bg=PAPER).pack()

    label("Hotkey")
    hot = entry(SETTINGS.get("hotkey"))

    draft = tk.BooleanVar(value=bool(SETTINGS.get("show_draft")))
    tk.Checkbutton(f, text="Show a Draft reply button", variable=draft, bg=PAPER, fg=INK, font=FONT,
                   activebackground=PAPER).pack(anchor="w", pady=(0, 10))

    adv = tk.Frame(f, bg=PAPER)
    shown = {"v": bool(SETTINGS.get("bank_url"))}
    toggle = tk.Label(f, text="Web bank (optional) ▸", bg=PAPER, fg=ACCENT, cursor="hand2", font=("Segoe UI", 9, "underline"))
    toggle.pack(anchor="w")
    tk.Label(adv, text="Your own deployed Pluck bank, to search saves from any device. See the README.",
             bg=PAPER, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w", pady=(4, 4))
    tk.Label(adv, text="Bank link", bg=PAPER, fg=INK, font=FONT).pack(anchor="w")
    burl = tk.Entry(adv, font=FONT, width=56, relief="solid", bd=1); burl.insert(0, SETTINGS.get("bank_url", ""))
    burl.pack(anchor="w", ipady=3, pady=(2, 8))
    tk.Label(adv, text="Bank key", bg=PAPER, fg=INK, font=FONT).pack(anchor="w")
    bkey = tk.Entry(adv, font=FONT, width=56, relief="solid", bd=1, show="•"); bkey.insert(0, SETTINGS.get("bank_key", ""))
    bkey.pack(anchor="w", ipady=3, pady=(2, 8))

    def flip(_=None):
        shown["v"] = not shown["v"]
        (adv.pack(anchor="w", fill="x", after=toggle) if shown["v"] else adv.pack_forget())
        toggle.configure(text="Web bank (optional) " + ("▾" if shown["v"] else "▸"))
    toggle.bind("<Button-1>", flip)
    if shown["v"]:
        shown["v"] = False; flip()

    msg = tk.Label(f, text="", bg=PAPER, fg=MUTED, font=("Segoe UI", 9))
    msg.pack(anchor="w", pady=(10, 0))

    def save():
        try:
            brain_hot = hot.get().strip() or "ctrl+shift+space"
            parse_hotkey(brain_hot)
        except ValueError as e:
            msg.configure(text=str(e), fg="#b3261e"); return
        new = {"gemini_key": gem.get().strip(), "folder": folder.get().strip() or brain.default_folder(),
               "hotkey": brain_hot, "show_draft": draft.get(),
               "bank_url": burl.get().strip().rstrip("/"), "bank_key": bkey.get().strip(),
               "model": SETTINGS.get("model") or brain.DEFAULTS["model"]}
        hot_changed = new["hotkey"] != SETTINGS.get("hotkey")
        brain.save_settings(new)
        SETTINGS.update(new)
        on_saved(hot_changed)
        w.destroy()

    bar = tk.Frame(f, bg=PAPER); bar.pack(anchor="w", pady=(12, 0))
    tk.Button(bar, text="Save settings", command=save, font=FONT, relief="flat", bg=ACCENT, fg="white",
              padx=12, pady=4, cursor="hand2").pack(side="left")
    tk.Button(bar, text="Cancel" if not first else "Skip for now", command=lambda: (first and brain.save_settings(SETTINGS), w.destroy()),
              font=FONT, relief="flat", bg="#ecebf2", padx=12, pady=4).pack(side="left", padx=8)
    w.bind("<Escape>", lambda e: w.destroy())
    w.update_idletasks()
    w.geometry(f"+{(w.winfo_screenwidth() - w.winfo_reqwidth()) // 2}+{(w.winfo_screenheight() - w.winfo_reqheight()) // 3}")
    w.focus_force()

# ---------------------------------------------------------------- app

class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.events = queue.Queue()
        self.popup = None
        threading.Thread(target=listen_hotkey, daemon=True, args=(
            SETTINGS["hotkey"], lambda: self.events.put("grab"), lambda m: self.events.put(("fail", m)))).start()
        self.server = localserver.start(BANK, lambda **kw: save_grab(**kw))
        self.tray = pystray.Icon("Pluck", self.icon(), f"Pluck ({SETTINGS['hotkey']})", menu=pystray.Menu(
            pystray.MenuItem("Grab", lambda: self.events.put("grab"), default=True),
            pystray.MenuItem("Open bank", lambda: webbrowser.open(f"http://127.0.0.1:{localserver.PORT}/")),
            pystray.MenuItem("Open web bank", lambda: webbrowser.open(SETTINGS["bank_url"]),
                             visible=lambda item: bool(SETTINGS.get("bank_url"))),
            pystray.MenuItem("Open save folder", lambda: os.startfile(BANK.folder)),
            pystray.MenuItem("Settings", lambda: self.events.put("settings")),
            pystray.MenuItem("Quit", lambda: self.events.put("quit")),
        ))
        self.tray.run_detached()
        threading.Thread(target=self.reader, daemon=True).start()
        self.root.after(50, self.poll)
        if brain.first_run():
            self.root.after(400, lambda: settings_window(self.root, self.settings_saved, first=True))
        print(f"Pluck is running. Press {SETTINGS['hotkey']} anywhere, or click the tray icon.")

    def reader(self):
        while True:
            try:
                read_waiting_pictures()
            except Exception as e:  # noqa: BLE001
                print("Reader:", e)
            time.sleep(60)

    def settings_saved(self, hot_changed):
        global BANK
        BRAIN.s = SETTINGS
        if Path(SETTINGS["folder"]) != BANK.folder:
            BANK = FolderBank(SETTINGS["folder"])
            if self.server:
                self.server.shutdown(); self.server.server_close()
            self.server = localserver.start(BANK, lambda **kw: save_grab(**kw))
        self.tray.update_menu()
        if hot_changed:
            self.tray.notify("Quit Pluck from the tray and open it again to use the new hotkey.", "Pluck")
        threading.Thread(target=read_waiting_pictures, daemon=True).start()

    @staticmethod
    def icon():
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        from PIL import ImageDraw
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((4, 4, 60, 60), 14, fill=ACCENT)
        d.rectangle((18, 18, 46, 46), outline="white", width=5)
        d.rectangle((30, 4, 34, 22), fill=ACCENT)
        return img

    def poll(self):
        try:
            while True:
                ev = self.events.get_nowait()
                if ev == "grab":
                    self.grab()
                elif ev == "settings":
                    settings_window(self.root, self.settings_saved)
                elif isinstance(ev, tuple) and ev[0] == "fail":
                    print("\n" + ev[1] + "\n(You can still grab from the tray icon: click it.)")
                    self.tray.notify(ev[1], "Pluck hotkey")
                elif ev == "quit":
                    self.tray.stop()
                    self.root.destroy()
                    return
        except queue.Empty:
            pass
        self.root.after(50, self.poll)

    def grab(self):
        self.close_popup()
        text = grab_selected_text()
        if text:
            self.popup = Popup(self.root, text=text.strip())
        else:
            pick_region(self.root, self.show_picture)

    def show_picture(self, img):
        self.close_popup()
        self.popup = Popup(self.root, img=img)

    def close_popup(self):
        if self.popup is not None:
            try:
                self.popup.win.destroy()
            except tk.TclError:
                pass
        self.popup = None

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    if sys.platform != "win32":
        sys.exit("Pluck's desktop app is for Windows.")
    App().run()
