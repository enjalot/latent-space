"""A naming layer from EVoC cores (ruler J2's suggestion), on BL 1.08M.

  python names.py                 # fit, name, write studies/cluster/names.json and the prototype sidecars

1. e-means, 8,192 centroids on z128 (5 epochs). EVoC 0.3.2 over the centroids, each repeated round(mass / median
   mass) times (1..8, jitter 1e-3) because EVoC takes no weights; two seeds. The layer nearest 250 clusters is used.
   A centroid is a CORE member if both seeds put it in a cluster; an image is in a core if its centroid is.
   Everything else is "between places" and gets no name.
2. Names: a 600-phrase vocabulary (the first study's 172 plus more subjects), SigLIP2 text tower. A core's score for
   a phrase is (mean centred image vector . text), standardised across cores so generic phrases do not win
   everywhere. Name = best phrase; cores that would share a name get their second phrase appended.
3. Per bundle: which cores each cluster holds -> /data2/hunt-lab/cluster/proto-aux/names/<bundle>/names.json
"""
import json, time
import numpy as np
from common import *
from methods import run_emeans

MORE = '''lighthouse|windmill|watermill|bridge|stone bridge over a river|suspension bridge|canal with boats|fountain|garden with paths|park with trees|avenue of trees|forest interior|rocky gorge|cave or grotto|volcano|glacier|iceberg|island in the sea|beach with waves|sand dunes|oasis|jungle|swamp or marsh|prairie or plain|farm with fields|vineyard|orchard|mill or factory|mine or quarry|blacksmith forge|shop front|inn or tavern|railway station|railway bridge|tunnel entrance|harbour quay|dockyard|fishing boats|canoe|native canoe with paddlers|warship|naval battle|sea chart with soundings|compass rose|globe|map of a continent|map of a country|county map|route map|plan of a fortress|plan of a battle|plan of a garden|plan of a church|cross-section of a building|cross-section of a ship|bird's-eye view of a town|panorama of a city|skyline with spires|street at night|ruins of a temple|egyptian temple|pyramid|sphinx|obelisk|greek temple columns|roman arch|amphitheatre|aqueduct|mosque with minarets|pagoda|chinese temple|indian temple|japanese scene|tent encampment|native village huts|igloo|log cabin|fort or stockade|palace facade|town hall|university building|hospital building|prison|school room|library interior|drawing room interior|kitchen interior|bedroom scene|dining scene|banquet|ballroom|church altar|pulpit|font|stained glass window|tomb effigy|gravestone inscription|memorial brass|stone cross|carved capital|doorway with carving|gothic window tracery|vaulted ceiling|staircase|fireplace|furniture|chair|bed|clock|lamp or candlestick|vase|jug or pitcher|bowl or dish|cup or goblet|jewellery|brooch or ring|crown|sceptre|helmet|shield|spear or lance|bow and arrow|cannon|rifle or pistol|flag or banner|drum or trumpet|harp or lyre|violin|piano|bell|anchor|wheel|plough|cart or wagon|carriage with horses|sledge|bicycle|balloon|early aeroplane|telescope|microscope|globe on a stand|chemical apparatus|electrical apparatus|telegraph|printing press|loom|spinning wheel|pump|boiler|gear wheels|bridge truss diagram|graph or chart|statistical table|genealogical tree|family tree diagram|calendar|alphabet chart|musical notation|hieroglyphs|cuneiform inscription|runic inscription|arabic calligraphy|chinese characters|greek inscription|coin obverse and reverse|medal|seal impression|signature facsimile|handwritten letter|envelope or postage|bookplate|publisher's advertisement|price list|catalogue page|newspaper page|title in ornamental lettering|chapter heading|page of verse|page with footnotes|two-column text|dictionary page|page number and running head|geometric proof|triangle and circle diagram|perspective drawing|crystal forms|geological strata|fossil shell|fossil bones|dinosaur skeleton|human skeleton|human skull|anatomical drawing|muscles of the body|internal organs|eye or ear anatomy|hand or foot|surgical instruments|bacteria or cells|embryo|plant cross-section|root and stem|seed and pod|leaf shapes|moss or lichen|seaweed|coral|sponge|jellyfish|starfish|crab or lobster|spider|beetle|butterfly or moth|bee or wasp|caterpillar|worm|snail|frog or toad|lizard|crocodile|turtle|snake|shark|eel|salmon or trout|owl|eagle|parrot|peacock|swan or duck|heron or stork|penguin|ostrich|hummingbird|bird's nest with eggs|feather|bat|mouse or rat|rabbit or hare|squirrel|fox|wolf|bear|camel|giraffe|rhinoceros|hippopotamus|zebra|kangaroo|buffalo or bison|goat|pig|donkey or mule|cow|sheep with shepherd|dog with hunter|cat by a fire|horse race|cavalry charge|knight on horseback|tournament or joust|duel|execution|prison scene|shipwreck|rescue at sea|fire|flood|earthquake ruins|volcanic eruption|storm with lightning|moonlit scene|sunset over water|winter scene with snow|harvest scene|ploughing scene|fishing scene|whaling scene|sealing or arctic hunt|tiger hunt|elephant with riders|caravan|pilgrims|procession|coronation|wedding|baptism|funeral procession|sermon or preaching|schoolmaster with pupils|doctor and patient|lawyer or judge|merchant|sailor|fisherman|miner|farmer|shepherd|blacksmith|carpenter|weaver|musician|actor on stage|dancer|acrobat or circus|beggar|monk or nun|bishop|pope|angel|devil or demon|ghost|fairy|giant|dwarf or gnome|mermaid|dragon|sea monster|witch|skeleton figure of death|allegorical female figure|classical nude statue|bust on a pedestal|relief sculpture|greek vase painting|egyptian wall painting|medieval illuminated manuscript|woodcut from an early printed book|caricature or cartoon|silhouette portrait|profile portrait medallion|portrait of an old man with beard|portrait of a young woman|portrait of a child|portrait of an officer|portrait of a clergyman|portrait of a king|portrait of a queen|portrait of an author|portrait of a native chief|native people in traditional dress|indian or asian figure|african figure|arctic people in furs|american indian|chinese figure|japanese figure|arab figure|turkish figure|highlander in kilt|woman in crinoline dress|man in top hat|lady with fan|girl with doll|boy with hoop|baby in cradle|family group|couple courting|two men talking|man reading|woman sewing|man writing at desk|people at table|card players|drinkers in tavern|sleeping figure|sick bed|death bed|nude figure|bathers|skaters|cricket or football|rowing or sailing sport|archery|fencing|boxing|chess|toys|christmas scene|decorated capital letter A to Z|ornamental rule|corner ornament|arabesque pattern|celtic knot pattern|geometric tile pattern|wallpaper or textile pattern|lace pattern|embroidery pattern|heraldic crest with motto|royal arms|emblem with banner|trophy of arms|cherub or putto|garland or wreath|urn|scroll or cartouche|mask or grotesque|sun or moon face|stars and constellations|comet|eclipse diagram|solar system diagram|tide or wind chart|weather map|blank or nearly blank page|stained or damaged page|page edge or binding|black page|colour swatch'''


def main():
    import evoc, torch
    from transformers import AutoTokenizer, Siglip2TextModel
    out = WORK / 'names'; out.mkdir(exist_ok=True)
    z = load_z(128); rec = {}
    if not (out / 'c8192.npy').exists():
        cent, _, assign, _ = run_emeans(z, 8192, 1, 5, 6)
        np.save(out / 'c8192.npy', unit(np.asarray(cent)).astype(np.float32)); np.save(out / 'assign8192.i32.npy', assign.astype(np.int32))
    C = np.load(out / 'c8192.npy'); assign = np.load(out / 'assign8192.i32.npy'); mass = np.bincount(assign, minlength=len(C))
    rep = np.clip(np.round(mass / np.median(mass[mass > 0])), 1, 8).astype(int); rep[mass == 0] = 0
    owner = np.repeat(np.arange(len(C)), rep); rng = np.random.default_rng(0)
    X = unit(C[owner] + rng.normal(0, 1e-3, (len(owner), C.shape[1]))).astype(np.float32)
    layers = []
    for seed in (1, 2):
        t = time.time(); m = evoc.EVoC(random_state=seed).fit(X); secs = time.time() - t
        ls = []
        for lab in m.cluster_layers_:
            lab = np.asarray(lab); cl = np.full(len(C), -1, np.int64)
            for c in np.flatnonzero(rep):                                   # a centroid takes the majority label of its copies
                v = lab[owner == c]; u, n = np.unique(v, return_counts=True); cl[c] = u[n.argmax()]
            ls.append(cl)
        layers.append(ls); print('seed', seed, round(secs, 1), 's layers', [int(l.max()) + 1 for l in ls], flush=True)
    pick = int(np.argmin([abs(np.log((l.max() + 1) / 250)) for l in layers[0]])); a = layers[0][pick]
    other = min(layers[1], key=lambda l: abs(np.log((l.max() + 1) / (a.max() + 1))))
    core = np.where((a >= 0) & (other >= 0), a, -1)                            # core: clustered in both seeds
    _, core[core >= 0] = np.unique(core[core >= 0], return_inverse=True)
    K = int(core.max()) + 1; img = core[assign]
    from sklearn.metrics import adjusted_rand_score
    both = (a >= 0) & (other >= 0)
    rec.update(layer=pick, clustersSeed1=int(a.max()) + 1, clustersSeed2=int(other.max()) + 1, cores=K,
               noiseMassSeed1=round(float(mass[a < 0].sum() / N), 4), imagesInCores=int((img >= 0).sum()), shareInCores=round(float((img >= 0).mean()), 4),
               coreARI=round(float(adjusted_rand_score(a[both], other[both])), 3))
    print(rec, flush=True)
    # ---- vocabulary and names
    v = np.load(WORK / 'vocab.npz'); vocab = list(v['vocab']) + [w.strip() for w in MORE.split('|') if w.strip() and w.strip() not in set(v['vocab'])]
    if not (out / 'vocab2.npz').exists() or len(np.load(out / 'vocab2.npz')['vocab']) != len(vocab):
        tok = AutoTokenizer.from_pretrained(TEXT_MODEL, local_files_only=True); model = Siglip2TextModel.from_pretrained(TEXT_MODEL, local_files_only=True).eval()
        torch.set_num_threads(4); embs = []
        with torch.inference_mode():
            for s in range(0, len(vocab), 32):
                d = tok(vocab[s:s + 32], padding='max_length', truncation=True, max_length=64, return_tensors='pt')
                embs.append(torch.nn.functional.normalize(model(**d).pooler_output, dim=-1).numpy())
        np.savez(out / 'vocab2.npz', text=np.concatenate(embs).astype(np.float32), vocab=np.array(vocab))
    text = np.load(out / 'vocab2.npz')['text'].astype(np.float64)
    xc = load_full(); sums = np.zeros((K, 1152)); coords = load_coords(); pos = np.zeros((K, 3)); cnt = np.bincount(img[img >= 0], minlength=K)
    for s in range(0, N, 65536):
        lab = img[s:s + 65536]; m = lab >= 0
        np.add.at(sums, lab[m], np.asarray(xc[s:s + 65536], dtype=np.float32)[m]); np.add.at(pos, lab[m], np.asarray(coords[s:s + 65536], dtype=np.float64)[m])
    sims = unit(sums) @ text.T; rel = (sims - sims.mean(0)) / sims.std(0)
    top = np.argsort(-rel, axis=1)[:, :4]; names = [vocab[t[0]] for t in top]
    seen = {}
    for i in np.argsort(-cnt):                                                  # the biggest core keeps the plain name
        if names[i] in seen: names[i] = f'{vocab[top[i][0]]} · {vocab[top[i][1]]}'
        seen[names[i]] = 1
    cores = [dict(id=i, name=names[i], also=[vocab[j] for j in top[i][1:]], z=[round(float(rel[i, j]), 2) for j in top[i]], images=int(cnt[i]),
                  pos=[round(float(x), 4) for x in pos[i] / max(1, cnt[i]) * 2 - 1]) for i in range(K)]
    rec['distinctFirstPhrases'] = len({vocab[t[0]] for t in top}); rec['vocabulary'] = len(vocab)
    np.save(out / 'core_of_image.i32.npy', img.astype(np.int32))
    dump(STUDY / 'names.json', dict(summary=rec, cores=cores))
    # ---- per bundle: the cores each cluster holds
    aux = ROOT / 'proto-aux' / 'names'
    for bundle in ['world-v1', 'world-v1-leiden', 'world-v1-alt', 'world-v1-cleiden', 'world-v1-cleiden-umap', 'world-v1-cleiden-blend', 'world-v1-cleiden-refine']:
        topj = json.loads((ROOT / bundle / 'top.json').read_text()); cl = []
        for c in topj['clusters']:
            n = json.loads((ROOT / bundle / c['interior']['meta']).read_text())['count']
            rows = np.fromfile(ROOT / bundle / c['interior']['bin'], dtype='<u4', count=n); li = img[rows]
            u, k = np.unique(li[li >= 0], return_counts=True); o = np.argsort(-k)[:4]
            cl.append(dict(named=round(float((li >= 0).mean()), 3), cores=[[int(u[j]), int(k[j])] for j in o]))
        (aux / bundle).mkdir(parents=True, exist_ok=True)
        (aux / bundle / 'names.json').write_text(json.dumps(dict(cores=[dict(name=c['name'], images=c['images'], pos=c['pos']) for c in cores], clusters=cl, summary=rec), separators=(',', ':')))
        named = np.mean([c['named'] for c in cl]); lead = np.mean([(c['cores'][0][1] / t['count'] if c['cores'] else 0) >= 0.25 for c, t in zip(cl, topj['clusters'])])
        print(bundle, 'mean share of a cluster inside cores %.2f; clusters whose largest core holds >= 25%% of them: %.0f%%' % (named, 100 * lead), flush=True)


if __name__ == '__main__':
    main()
