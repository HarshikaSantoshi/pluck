"""Draws pluck.ico (the app icon) so the build doesn't need any image files."""
from PIL import Image, ImageDraw

img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((16, 16, 240, 240), 56, fill="#3a5bd9")
d.rectangle((72, 72, 184, 184), outline="white", width=20)
d.rectangle((120, 16, 136, 88), fill="#3a5bd9")
img.save("pluck.ico", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("made pluck.ico")
