"""contact.py OUT.png DIR NAME : 2-row contact sheet (Pillow) from check_pose.py shots in DIR."""
import sys
from PIL import Image, ImageDraw
out, d, n = sys.argv[1:4]
rows = [[f'{n}_rest_front', f'{n}_rest_side', f'{n}_rest_back', f'{n}_bones_front', f'{n}_bones_back'],
        [f'{n}_pose_front', f'{n}_pose_q34', f'{n}_pose_side', f'{n}_pose_bones_q34', f'{n}_pose_handR']]
ims = [[Image.open(f'{d}/{k}.png').convert('RGB') for k in r] for r in rows]
W = 448; H = 640
S = Image.new('RGB', (W * 5, H * 2 + 30), (235, 235, 230)); dr = ImageDraw.Draw(S)
for r, row in enumerate(ims):
    for c, im in enumerate(row):
        im = im.resize((W, int(im.height * W / im.width))) if im.width != W else im
        if im.height > H: im = im.crop((0, (im.height - H) // 2, W, (im.height - H) // 2 + H))
        S.paste(im, (c * W, 30 + r * H))
dr.text((8, 8), f'{n}: rest front/side/back + dominant-bone maps | test pose (L arm up, R arm bent + finger curl, L hip 70 / knee 95, R knee 50) + R hand', fill=(0, 0, 0))
S.save(out)
