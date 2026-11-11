"""Encode a fixed label vocabulary with the game's SigLIP2 text tower (CPU) -> WORK/vocab.npz.

Discovery-only, like the game's own use of the text model. Run once.
"""
import numpy as np
import torch
from transformers import AutoTokenizer, Siglip2TextModel
from common import *

VOCAB = '''printed text page|title page|advertisement page|handwritten manuscript|table of numbers|sheet music|index or list page
decorated initial letter|ornamental headpiece band|tailpiece ornament|floral ornament|decorative border frame|small vignette|printer's device or emblem|monogram|coat of arms|heraldic shield|seal or stamp|coin or medal|flag or banner
map|city plan|coastal chart|battle plan map|geological section diagram|architectural floor plan|building elevation drawing
portrait of a man|portrait of a woman|portrait bust in oval frame|group portrait|full-length figure in costume|soldier in uniform|king or queen|clergyman or saint|children playing|mother and child|peasants and workers|native people in traditional dress|caricature or cartoon|silhouette
crowd scene|battle scene|shipwreck or storm at sea|interior scene with people|theatre or stage scene|religious scene|funeral or tomb|court or ceremony|hunting scene|dancing or music scene|street scene with people|market scene
landscape with trees|mountain landscape|river landscape|lake view|waterfall|coastal cliffs|harbour with ships|sailing ship|steamship|rowing boat|desert with camels|tropical landscape with palms|snow and ice arctic scene|volcano|cave or rock formation|garden or park|country road|bridge
castle|ruined abbey|cathedral exterior|church interior|village church|country house or mansion|cottage|city skyline view|town square|street of houses|tower or lighthouse|gateway or arch|monument or statue|temple or mosque|pyramid or egyptian ruins|classical ruins with columns|windmill or mill|fortress or city walls|palace|tomb or gravestone|stone cross or standing stones
horse|horse and rider|dog|cat|cattle or sheep|lion or tiger|elephant|deer or antelope|monkey|bird|bird of prey|fish|whale or seal|reptile or snake|insect or butterfly|shell or mollusc|fossil|skeleton or skull|microscope view of cells
botanical plant illustration|flower|tree study|fern or leaf|fruit|mushroom
scientific diagram|geometric diagram|astronomical diagram or star chart|machine or engine|steam locomotive or railway|mechanical parts drawing|scientific instrument|weapon or sword|armour|tools and implements|pottery or vase|jewellery or ornament object|furniture|carved stone or sculpture|inscription or runes|ancient artefacts|musical instrument|costume or clothing|carriage or cart|balloon or airship|anatomical drawing|medical illustration|chemistry apparatus|graph or chart
decorated book cover|gilt cloth binding|plain cloth book cover|marbled paper|leather binding|book spine|pictorial book cover|blank page|library stamp
colour plate illustration|chromolithograph|wood engraving|steel engraving|etching|pen sketch|photograph|facsimile of old document|playing card or game|fashion plate|comic illustration with caption|fairy tale illustration|mythological scene|angel or allegorical figure|devil or monster|egyptian hieroglyphs|oriental or asian art|medieval illuminated manuscript|stained glass window|mosaic or tile pattern|textile or lace pattern|wallpaper pattern'''
vocab = [v.strip() for line in VOCAB.split('\n') for v in line.split('|') if v.strip()]
tok = AutoTokenizer.from_pretrained(TEXT_MODEL, local_files_only=True)
model = Siglip2TextModel.from_pretrained(TEXT_MODEL, local_files_only=True).eval()
torch.set_num_threads(4)
out = []
with torch.inference_mode():
    for s in range(0, len(vocab), 32):
        data = tok([f'an illustration of a {v}' if False else v for v in vocab[s:s + 32]], padding='max_length', truncation=True, max_length=64, return_tensors='pt')
        out.append(torch.nn.functional.normalize(model(**data).pooler_output, dim=-1).numpy())
t = np.concatenate(out)
assert t.shape[1] == 1152, t.shape
np.savez(WORK / 'vocab.npz', text=t.astype(np.float32), vocab=np.array(vocab))
print(len(vocab), t.shape)
