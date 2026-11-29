"""Flatten each photographed row back to face-on and enlarge it so capitals are 32 pixels tall (so the reader's own
size limit is not what is measured), dark text on light. Reads ocr/rows-<tag>.json + ocr/shots, writes ocr/crops-<tag>.
  venv/bin/python ocr_rectify.py [tag]"""
import json, os, sys
import numpy as np
from PIL import Image, ImageOps
R = '/data2/hunt-lab/text/render/ocr/'; tag = sys.argv[1] if len(sys.argv) > 1 else 'base'
rows = json.load(open(R + f'rows-{tag}.json')); os.makedirs(R + f'crops-{tag}', exist_ok=True); out = []
def homography(src, dst):          # 3x3 H with dst ~ H src, from four point pairs
    A = []
    for (x, y), (u, v) in zip(src, dst): A += [[x, y, 1, 0, 0, 0, -u * x, -u * y, -u], [0, 0, 0, x, y, 1, -v * x, -v * y, -v]]
    return np.linalg.svd(np.array(A, float))[2][-1].reshape(3, 3)
for t in rows:
    img = Image.open(R + f"shots/{t['config']}/{t['id']}.png").convert('L')
    for k, r in enumerate(t['rows']):
        if not r['ocr']: continue
        s = 32 / r['cap']; W, H = int(588 * s), int(r['cap'] * 1.84 * s)
        # PIL wants the map from output pixels to input pixels
        Hm = homography([(0, 0), (W, 0), (W, H), (0, H)], r['quad']); Hm /= Hm[2, 2]
        crop = img.transform((W, H), Image.PERSPECTIVE, Hm.flatten()[:8].tolist(), Image.BICUBIC)
        if t['ground'] != 'light': crop = ImageOps.invert(crop)          # the reader wants dark on light (on the pictures ground the ink is light)
        crop = ImageOps.autocontrast(crop, cutoff=0.5); crop = ImageOps.expand(crop, border=16, fill=255)
        f = f"crops-{tag}/{t['config']}--{t['id']}--{r['cap']}.png"; crop.save(R + f)
        out.append(dict(file=f, config=t['config'], tilt=t['tilt'], axis=t['axis'], ground=t['ground'], set=t['set'], id=t['id'], cap=r['cap'], text=r['text']))
json.dump(out, open(R + f'crops-{tag}.json', 'w')); print(len(out), 'crops')
