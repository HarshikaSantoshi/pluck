# Pluck on iPhone

Triple-tap the back of your phone. Pluck takes a screenshot of what's on screen and gives you a menu: **Save, Ask, Send to, Save + send**.

The screenshot goes to the shortcut, not to your Photos, so your camera roll doesn't fill up.

## The easy way: add the shared shortcut

If the person who shared Pluck gave you an iCloud link:

1. Open the link and tap **Add Shortcut**.
2. In the Shortcuts app, tap **⋯** on Pluck to edit it.
3. **Your Gemini key:** paste it into the first **Text** action. It's free from [aistudio.google.com/apikey](https://aistudio.google.com/apikey), and it's only needed for Ask.
4. **Save folder:** tap the **Save File** action and pick your `Pluck` folder in OneDrive (or iCloud Drive). Use the same folder your laptop's Pluck saves to.
5. Turn on Back Tap (see the last section).

## Build it yourself (about 10 minutes)

Open **Shortcuts → +** and name the shortcut **Pluck**. Add these actions in order, searching for each one by the name in bold.

1. **Text**: paste your Gemini key. Rename this variable **Key**.
2. **Take Screenshot**.
3. **Convert Image**: JPEG, quality `0.8`.
4. **Resize Image**: width `1200`. This keeps Ask fast.
5. **Choose from Menu**: add the items `Save`, `Ask`, `Send to` and `Save + send`.

### Save

- **Save File**:
  - Input: the converted image from step 3.
  - Turn **Ask Where to Save** off, then choose your `Pluck` folder in OneDrive or iCloud Drive.
- **Show Notification**: "Saved to Pluck".

Your laptop's Pluck sees the picture in that folder, reads the words in it, and makes it searchable.

### Ask

1. **Ask for Input**: "What do you want to know?"
2. **Base64 Encode** the resized image. Set Line Breaks to **None**.
3. **Text**. Type this, putting the two variables in where shown:
   ```
   {"contents":[{"parts":[{"text":"Answer my question about this screenshot. Be direct. Question: [Provided Input]"},{"inline_data":{"mime_type":"image/jpeg","data":"[Base64 Encoded]"}}]}]}
   ```
4. **Get Contents of URL**:
   - URL: `https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent`
   - Method: **POST**
   - Headers:
     - `x-goog-api-key` = **Key**
     - `Content-Type` = `application/json`
   - Request Body: **File**, set to the Text from the step above.
5. Read the answer out of the response:
   - **Get Dictionary Value** `candidates`
   - **Get Item from List** (First Item)
   - **Get Dictionary Value** `content`
   - **Get Dictionary Value** `parts`
   - **Get Item from List** (First Item)
   - **Get Dictionary Value** `text`
6. **Show Result**, then **Copy to Clipboard**.

Avoid typing double quotes (`"`) in your question. They break the request.

### Send to

- **Share**, with the screenshot as input.

The share sheet lists every app on your phone, including Claude, ChatGPT, Gemini, WhatsApp, Notes and Messages.

### Save + send

Copy the Save actions, then add **Share**.

## Turn on Back Tap

1. Go to **Settings → Accessibility → Touch → Back Tap → Triple Tap**.
2. Pick **Pluck**.

(Triple-clicking the side button is reserved by iOS, so Back Tap is the trigger.)

## Sharing your shortcut

Before you share the shortcut:
1. Delete your key from the first Text action.
2. Tap **Share → Copy iCloud Link**.
3. Put the link in your post or the README.

## Using the web bank instead

If you deployed your own web bank, point **Save** at it instead of a folder:
- Base64 encode the image.
- **Get Contents of URL**:
  - URL: `https://YOUR-PLUCK.vercel.app/api/save`
  - Method: **POST**
  - Header: `Authorization: Bearer <your bank key>`
  - JSON body: `image` = Base64 Encoded, `source` = `iphone`
