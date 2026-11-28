"""Family names of the 104M base with the local model: pipeline/hexmap/names.py's prompt and clean-up, run on CPU
(ollama num_gpu 0, so it needs no GPU lease while the embedding job holds the card). No paid calls.

  $PY famnames.py      rewrites monet104-leaf-base/families.json(.gz); record in work/leaf/family-names.json
"""
import gzip, json, sys, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / 'hexmap')); sys.path.insert(0, str(HERE.parent / 'map2d'))
from w104 import HEX, WORK, log  # noqa: E402
import names as NM  # noqa: E402   (pipeline/hexmap/names.py)


def ask_cpu(prompt):
    body = json.dumps(dict(model=NM.MODEL, prompt=prompt, stream=False, options=dict(temperature=0.2, num_predict=24, seed=0, num_gpu=0))).encode()
    r = urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:11434/api/generate', body, {'Content-Type': 'application/json'}), timeout=600)
    return json.loads(r.read())['response'].strip()


if __name__ == '__main__':
    NM.ask = ask_cpu
    b = HEX / 'monet104-leaf-base'; fams = json.loads((b / 'families.json').read_text()); cl = json.loads((b / 'clusters.json').read_text())
    names = NM.name_families(fams, cl)
    for f in fams:
        f['name'] = names[f['id']]
    (b / 'families.json').write_text(json.dumps(fams, separators=(',', ':'))); (b / 'families.json.gz').write_bytes(gzip.compress((b / 'families.json').read_bytes(), 9))
    (WORK / 'leaf' / 'family-names.json').write_text(json.dumps(dict(model=NM.MODEL, device='cpu (num_gpu 0)', names={str(k): v for k, v in names.items()}), indent=1))
    log('family names', names)
