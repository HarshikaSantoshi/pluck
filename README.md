# Pluck

**Grab anything on your screen and find it again later.**

I take screenshots all day: tweets, code, error messages, things to read later. They pile up in my camera roll and I never find them again. And every time I want to show something to Claude, it's snip → save → open → paste.

Pluck makes that one key.

- **Windows:** press **Ctrl+Shift+Space**. If text is highlighted, Pluck grabs the text. Otherwise you drag a box around part of the screen.
- **iPhone:** triple-tap the back of your phone.

The grab is **copied instantly**, so you can paste it anywhere. Or pick an action:

| | |
|---|---|
| **Save** | Keeps it in your bank. Pictures get their words read out, so you can search the text *inside* your screenshots: "that tweet about SF friends" is one search away. |
| **Send to** | Claude, ChatGPT, Gemini, Grok, Perplexity, Cursor or WhatsApp. Text is filled in for you; pictures are copied, so you just press Ctrl+V. |
| **Ask** | Explain this error, summarize this thread, translate this. The answer shows right in the popup. |
| **Notepad / Word** | Opens the grab as a text file or a Word doc. |

Nothing is stored unless you press Save. Your saves are plain files in a folder you choose.

<!-- screenshot: docs/hero.png -->

## Get it

**Website:** [pluck-desktop.vercel.app](https://pluck-desktop.vercel.app)

### Windows

1. Download **Pluck.exe** from [Releases](../../releases).
2. Double-click it. Windows may show "Windows protected your PC". Click **More info → Run anyway**. (The app isn't code-signed. That costs money; the code is all here to read.)
3. A small settings window opens. Everything in it is optional:
   - **Gemini key (free)**: for Ask, and for making saved screenshots searchable. Get one at [aistudio.google.com/apikey](https://aistudio.google.com/apikey).
   - **Save folder**: put it in **OneDrive** or **iCloud Drive**, and your phone's saves show up on your laptop too.

Pluck lives in the tray as a small blue square. Click it to **Open bank**, which is a search page for everything you saved. It runs only on your computer.

**Start with Windows:** press Win+R, type `shell:startup`, and put a shortcut to Pluck.exe in that folder.

### iPhone

Follow [docs/iphone.md](docs/iphone.md): add the shortcut, then turn on Back Tap.

## How it works

```
 Windows (Pluck.exe)                      iPhone (Shortcuts + Back Tap)
   hotkey, box picker, popup                screenshot, menu, share sheet
          \                                      /
           \---- your Pluck folder (OneDrive / iCloud Drive) ----/
                  2026-12-14 203512.md    text + title, tags, links
                  2026-12-14 203512.jpg   the picture
                          |
                 Gemini 3.5 Flash-Lite (your own free key)
                 reads the text in pictures, answers Ask
```

- **No server and no account.** Each grab is a Markdown file, plus the picture. They open in Notepad, and they sync with whatever already syncs your folder.
- **Pictures saved from your phone** land in the folder without text. Your laptop's Pluck notices them and reads them, so they become searchable too.
- **Your own key, your own quota.** The free tier gives 500 requests a day, which is plenty for one person.
- **Send to** opens each app with your text filled in where the app allows it, or copies the picture for a Ctrl+V.

## Optional: a web bank you can search from any device

`api/` and `public/` are a small Vercel app: the download page at `/`, and your search page at `/bank`, plus private storage in **Vercel Blob**, locked with a key only you know.

1. Fork this repo and import it into Vercel.
2. Add these environment variables:
   - `PLUCK_KEY`: a long random password you make up.
   - `GEMINI_API_KEY`: your Gemini key.
3. Go to **Storage → Blob → Private**, connect it to the project, and redeploy.
4. In Pluck's settings, open **Web bank** and paste the link and the key.

Your keys live only in Vercel's settings. Visitors to the link see a locked page.

Try it locally first: `npm install`, `copy .env.example .env`, then `npm run dev`.

## Run from source

```
cd desktop
pip install -r requirements.txt
python pluck.py
```

`build.bat` makes `dist\Pluck.exe`. Publishing a GitHub release builds it automatically through `.github/workflows/build-exe.yml`.

## Notes

- To find highlighted text, Pluck presses Ctrl+C for you. Don't press the hotkey over a running terminal, because Ctrl+C stops what's running there.
- Grabs go into Windows clipboard history (Win+V) when that's turned on.
- Change the apps in the Send to menu by putting your own `targets.json` in `%APPDATA%\Pluck`.
