"""PNG shots -> small WebP stills, strips and animated loops for the gallery."""
import glob, sys, re
from pathlib import Path
from PIL import Image
src, dst = Path(sys.argv[1]), Path(sys.argv[2])
for f in sorted(src.glob('*.png')):
    if re.match(r'(loop|strip|lod)-', f.name):
        continue
    Image.open(f).convert('RGB').save(dst / (f.stem + '.webp'), quality=72, method=5)
groups = {}
for f in sorted(src.glob('strip-*.png')) + sorted(src.glob('lod-*.png')):
    groups.setdefault(f.stem.rsplit('-', 1)[0], []).append(f)
for name, fs in groups.items():
    ims = [Image.open(f).convert('RGB') for f in fs]
    w, h = 320, round(320 * ims[0].height / ims[0].width)
    sheet = Image.new('RGB', (w * len(ims) + 4 * (len(ims) - 1), h), (10, 18, 32))
    for i, im in enumerate(ims):
        sheet.paste(im.resize((w, h), Image.LANCZOS), (i * (w + 4), 0))
    sheet.save(dst / (name + '.webp'), quality=72, method=5)
loops = {}
for f in sorted(src.glob('loop-*.png')):
    loops.setdefault(f.stem.rsplit('-', 1)[0], []).append(f)
for name, fs in loops.items():
    ims = [Image.open(f).convert('RGB').resize((320, 180), Image.LANCZOS) for f in fs]
    ims[0].save(dst / (name + '.webp'), save_all=True, append_images=ims[1:], duration=70, loop=0, quality=55, method=4)
print('images', len(list(dst.glob('*.webp'))), sum(f.stat().st_size for f in dst.glob('*.webp')) // 1024, 'KB')
