"""
Pluck for Windows: press Ctrl+Shift+Space anywhere.
- If text is highlighted, Pluck grabs the text (and its links).
- Otherwise you drag a box around part of the screen.
Then pick: Ask, Draft reply, Save, Send to (Claude, ChatGPT, Cursor, WhatsApp, ...),
Notepad or Word. Nothing is stored unless you press Save.
"""
import base64
import ctypes
import io
import json
import os
import queue
import re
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

try:  # sharp, correctly-placed capture on scaled displays
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

import requests
import win32clipboard
import win32con
import win32gui
from dotenv import load_dotenv
from PIL import Image, ImageEnhance, ImageGrab, ImageTk
import pystray

load_dotenv(HERE / ".env")
URL = os.getenv("PLUCK_URL", "").rstrip("/")
KEY = os.getenv("PLUCK_KEY", "")
HOTKEY = os.getenv("PLUCK_HOTKEY", "ctrl+shift+space")
TARGETS = json.loads((HERE / "targets.json").read_text(encoding="utf-8"))["targets"]

LOCAL = Path.home() / "Documents" / "Pluck"
NOTES = LOCAL / "Pluck notes.md"
(LOCAL / "images").mkdir(parents=True, exist_ok=True)
(LOCAL / "grabs").mkdir(parents=True, exist_ok=True)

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

# ---------------------------------------------------------------- server

def img_b64(img, longest=2000):
    img = img.convert("RGB")
    if max(img.size) > longest:
        img.thumbnail((longest, longest))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def call(path, payload):
    if not URL or not KEY:
        raise RuntimeError("Set PLUCK_URL and PLUCK_KEY in desktop\\.env first.")
    r = requests.post(f"{URL}{path}", json=payload, timeout=90,
                      headers={"Authorization": f"Bearer {KEY}"})
    data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if not r.ok:
        raise RuntimeError(data.get("error") or f"Server said {r.status_code}")
    return data

# ---------------------------------------------------------------- local copies

def stamp():
    return datetime.now().strftime("%Y-%m-%d %H%M%S")


def save_local(item, img):
    """Append to 'Pluck notes.md' and keep the picture in Documents\\Pluck\\images."""
    lines = [f"\n## {datetime.now():%b %d, %Y %I:%M %p} - {item.get('title') or 'Grab'}"]
    if img is not None:
        p = LOCAL / "images" / f"{stamp()}.png"
        img.save(p)
        lines.append(f"Picture: {p}")
    if item.get("note"):
        lines.append(f"Note: {item['note']}")
    if item.get("text"):
        lines.append("\n" + item["text"].strip())
    if item.get("links"):
        lines.append("\nLinks: " + "  ".join(item["links"]))
    with NOTES.open("a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def open_notepad(text):
    p = LOCAL / "grabs" / f"{stamp()}.txt"
    p.write_text(text, encoding="utf-8")
    subprocess.Popen(["notepad.exe", str(p)])


def open_word(text, img):
    from docx import Document
    from docx.shared import Inches
    doc = Document()
    doc.add_heading(f"Pluck - {datetime.now():%b %d, %Y %I:%M %p}", level=2)
    if img is not None:
        pic = LOCAL / "images" / f"{stamp()}.png"
        img.save(pic)
        doc.add_picture(str(pic), width=Inches(6))
    for para in (text or "").split("\n"):
        doc.add_paragraph(para)
    p = LOCAL / "grabs" / f"{stamp()}.docx"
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
        tk.Label(top, text="Question, direction for the reply, or a note to save with it (optional)",
                 bg=PAPER, fg=MUTED, font=("Segoe UI", 8)).pack(anchor="w", pady=(2, 8))
        self.q.bind("<Return>", lambda e: self.ask("ask"))

        row1 = tk.Frame(top, bg=PAPER); row1.pack(fill="x", pady=2)
        self.btn(row1, "Ask", lambda: self.ask("ask"), primary=True)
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
            except Exception as e:
                self.say(f"Didn't work: {e}")
        threading.Thread(target=run, daemon=True).start()

    def payload(self):
        p = {"text": self.text or ""}
        if self.img is not None:
            p["image"] = img_b64(self.img)
        return p

    def note(self):
        return self.q.get().strip()

    def full_text(self):
        """The grab as text: the selection, or the text read out of the picture."""
        if self.text:
            return self.text
        if self.read_text is None:
            self.read_text = call("/api/ask", {**self.payload(), "mode": "read"})["answer"]
        return self.read_text

    # actions
    def ask(self, mode):
        self.say("Thinking..." if mode == "ask" else "Writing a draft...")
        note = self.note()
        def work():
            return call("/api/ask", {**self.payload(), "mode": mode, "question": note})["answer"]
        def show(answer):
            self.out.delete("1.0", "end")
            self.out.insert("1.0", answer)
            self.out_frame.pack(fill="x", pady=(8, 0))
            self.status.configure(text="Draft ready. Edit it here, then copy." if mode == "draft" else "")
        self.background(work, show)

    def do_save(self, note):
        item = call("/api/save", {**self.payload(), "note": note, "source": "windows"})["item"]
        save_local(item, self.img)
        return item

    def save(self):
        self.say("Saving...")
        note = self.note()
        self.background(lambda: self.do_save(note), lambda item: self.say(f"Saved to your bank: {item.get('title') or 'grab'}"))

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
                f"Set PLUCK_HOTKEY in desktop\\.env to something else, like ctrl+shift+x or ctrl+alt+space.")
        return
    msg = wt.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
        if msg.message == 0x0312:  # WM_HOTKEY
            on_press()

# ---------------------------------------------------------------- app

class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.events = queue.Queue()
        threading.Thread(target=listen_hotkey, daemon=True, args=(
            HOTKEY, lambda: self.events.put("grab"), lambda m: self.events.put(("fail", m)))).start()
        self.tray = pystray.Icon("Pluck", self.icon(), "Pluck (" + HOTKEY + ")", menu=pystray.Menu(
            pystray.MenuItem("Grab", lambda: self.events.put("grab"), default=True),
            pystray.MenuItem("Open bank", lambda: webbrowser.open(URL or "https://vercel.com")),
            pystray.MenuItem("Open notes", lambda: subprocess.Popen(["notepad.exe", str(NOTES)]) if NOTES.exists() else os.startfile(LOCAL)),
            pystray.MenuItem("Open Pluck folder", lambda: os.startfile(LOCAL)),
            pystray.MenuItem("Quit", lambda: self.events.put("quit")),
        ))
        self.tray.run_detached()
        self.root.after(50, self.poll)
        print(f"Pluck is running. Press {HOTKEY} anywhere, or click the tray icon. Close this window or use the tray icon to quit.")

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
        old = getattr(self, "popup", None)
        if old is not None:
            try:
                old.win.destroy()
            except tk.TclError:
                pass
        self.popup = None

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    if sys.platform != "win32":
        sys.exit("Pluck's desktop app is for Windows.")
    App().run()
