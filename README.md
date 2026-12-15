# Pluck

**Grab anything on your screen and do something with it in two clicks.**

My old routine was: open the Snipping Tool, snip, copy, switch to Claude, paste. On my phone it was a screenshot that then sat in my camera roll forever. Pluck turns that into one shortcut.

Press **Ctrl+Shift+Space** on Windows, or **triple-tap the back of your iPhone**.

- **If text is highlighted**, Pluck takes the text and its links. No picture.
- **Otherwise**, you drag a box around part of the screen.

Then pick what to do with it:

| Action | What it does |
|---|---|
| **Ask** | Ask a question about it. The answer shows up right in the popup. |
| **Draft reply** | Writes a reply or comment for the post you grabbed, ready to copy. |
| **Save** | Puts it in your bank: a private, searchable page. Picture grabs get their text read out, so you can search words that were inside the screenshot. |
| **Send to ▾** | Claude, ChatGPT, Gemini, Grok, Perplexity, Cursor or WhatsApp. Text is filled in for you. Pictures are copied, so you just press Ctrl+V. |
| **Save + send** | Both. |
| **Notepad / Word** | Opens the grab as a text file or a Word doc. For pictures, the text is read out first. |

Nothing is stored unless you press Save.

## How it's built

```
Windows tray app (Python)            iPhone Shortcut (Back Tap)
   hotkey, region picker, popup          screenshot, menu, share sheet
            \                              /
             \--------- Pluck API --------/      Vercel functions, locked with your key
                  /api/ask    Gemini answers and drafts (nothing stored)
                  /api/save   Gemini reads the picture, then saved to private Vercel Blob
                  /api/items  the bank: search, delete
                  /api/image  private pictures, only with your key
```

- **AI**: Gemini 3.5 Flash-Lite on the free tier. Reading the text in a screenshot and answering about it use the same call.
- **Storage**: Vercel Blob in **private** mode. Pictures can't be opened by URL; every read goes through the API with your key. A single index file keeps the bank fast and well inside the free tier.
- **Local copies**: every save on your laptop is also added to `Documents\Pluck\Pluck notes.md`, and the picture goes in `Documents\Pluck\images`.

## Set it up

### Try it on your laptop first (no Vercel needed)

Needs [Node.js](https://nodejs.org) 20 or newer.

```
npm install
copy .env.example .env
npm run dev
```

Fill in `PLUCK_KEY` and `GEMINI_API_KEY` in `.env`, then open http://localhost:3000. In `desktop\.env`, set `PLUCK_URL=http://localhost:3000`. Saves go to the `.data` folder instead of Vercel.

### 1. Deploy the bank (Vercel)

1. Fork this repo and import it into Vercel. No build settings are needed.
2. Go to **Storage → Create → Blob**, choose **Private**, and connect the store to the project. This adds `BLOB_READ_WRITE_TOKEN` for you.
3. In **Settings → Environment Variables**, add:
   - `PLUCK_KEY`: a long random key. You can make one with `python -c "import secrets; print(secrets.token_urlsafe(32))"`
   - `GEMINI_API_KEY`: get a free key from [Google AI Studio](https://aistudio.google.com/apikey)
4. Redeploy. Open the site and enter your key. That's your bank.

### 2. Windows app

```
cd desktop
pip install -r requirements.txt
copy .env.example .env
```

Put your Vercel URL and `PLUCK_KEY` in `desktop\.env`. Then double-click `start-pluck.bat`. The blue square in the tray means it's running.

- **Start with Windows**: press Win+R, type `shell:startup`, and put a shortcut to `start-pluck.bat` in that folder.
- **Change the apps** in the Send to menu by editing `desktop\targets.json`.

### 3. iPhone

See [docs/iphone.md](docs/iphone.md). It takes about five minutes in the Shortcuts app.

## Notes

- To find highlighted text, Pluck presses Ctrl+C for you and then puts your clipboard back. In a terminal, Ctrl+C stops the running command, so don't press the hotkey over a running terminal.
- The free Gemini tier gives 500 requests a day for Flash-Lite. That's plenty for one person.
- Everything goes through your own deploy. No one else can see your bank without your key.
