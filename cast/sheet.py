"""sheet.py OUT.png IN1.png IN2.png ... : horizontal montage (Pillow)."""
import sys
from PIL import Image
ims = [Image.open(p).convert('RGB') for p in sys.argv[2:]]
H = max(i.height for i in ims); W = sum(i.width for i in ims)
s = Image.new('RGB', (W, H), (200, 200, 200)); x = 0
for i in ims: s.paste(i, (x, 0)); x += i.width
s.save(sys.argv[1])
