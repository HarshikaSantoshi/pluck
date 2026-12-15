# Pluck on iPhone (Back Tap)

Triple-tap the back of your phone. It takes a screenshot of what's on screen and gives you a menu: **Ask, Draft reply, Save, Send to, Save + send**.

The **Take Screenshot** action in Shortcuts hands the picture straight to the shortcut. It doesn't go into your Photos, so you don't end up with a camera roll full of screenshots.

## Build the shortcut (about 5 minutes)

Open **Shortcuts → +** and name the shortcut **Pluck**. Add these actions in order. Search for each action by the name in bold.

1. **Take Screenshot**
2. **Resize Image**: set the width to `1200`. This keeps uploads small.
3. **Convert Image**: set it to `JPEG` with quality `0.8`.
4. **Base64 Encode**: tap the arrow and set Line Breaks to **None**.
5. **Text**: paste your key (`PLUCK_KEY`). Then tap the variable and rename it **Key**.
6. **Choose from Menu** with the prompt "Pluck". Add the items `Ask`, `Draft reply`, `Save`, `Send to` and `Save + send`.

### Ask

- **Ask for Input**, with the prompt "What do you want to know?"
- **Get Contents of URL**:
  - URL: `https://YOUR-PLUCK.vercel.app/api/ask`
  - Method: **POST**
  - Headers: `Authorization` = `Bearer ` followed by the **Key** variable
  - Request Body: **JSON**, with these fields:
    - `mode` = `ask`
    - `question` = **Provided Input**
    - `image` = **Base64 Encoded**
- **Get Dictionary Value**: `answer`
- **Copy to Clipboard**
- **Show Result**

### Draft reply

Set this up the same way as Ask, with three changes:
- Skip Ask for Input.
- Set `mode` = `draft`.
- Leave out `question`.

The draft is copied, so you can paste it straight into the reply box.

### Save

- **Get Contents of URL**:
  - URL: `https://YOUR-PLUCK.vercel.app/api/save`
  - POST, with the same header as Ask
  - JSON fields: `image` = **Base64 Encoded**, `source` = `iphone`
- **Show Notification**: "Saved to Pluck"

### Send to

- **Share**, with input **Screenshot** (the result of step 1).

The share sheet lists every app on your phone, including Claude, ChatGPT, Gemini, WhatsApp, Notes and Messages.

### Save + send

Copy the Save actions, then add **Share** with input **Screenshot**.

## Turn on Back Tap

1. Go to **Settings → Accessibility → Touch → Back Tap → Triple Tap**.
2. Pick **Pluck**.

(Triple-clicking the side button is reserved by iOS for Accessibility Shortcut, so Back Tap is the trigger.)

## Text instead of a picture

To grab highlighted text on the phone, use a second shortcut. Call it **Pluck text**.

1. Turn on **Show in Share Sheet** and set it to accept **Text** and **URLs**.
2. Use the same menu, but send `text` = **Shortcut Input** in place of `image`.
3. Highlight something, tap **Share**, then tap **Pluck text**.
