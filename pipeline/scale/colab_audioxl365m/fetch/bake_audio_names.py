"""Bake the accepted naming run into a separate bundle; large immutable assets are shared."""
import hashlib,json,shutil,sys
from pathlib import Path
from audio_name_evidence import BUILD,RUN
from audio_name_api import MODEL

REPO=Path(__file__).resolve().parents[4]
SOURCE=BUILD.parent.parent/'audioxl365m'
DEST=SOURCE.with_name('audioxl365m-names-v3')


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
 summary=json.loads((RUN/'hierarchy_summary.json').read_text())
 assert summary['districts']==32760 and summary['regions']==1800 and summary['families']==45
 old_names=json.loads((BUILD/'base/names.json').read_text());old_sf=json.loads((BUILD/'base/subfamilies.json').read_text());old_ds=json.loads((BUILD/'base/text/districts.json').read_text())
 rn=json.loads((RUN/'region_names.json').read_text());fn=json.loads((RUN/'family_names.json').read_text());sn=json.loads((RUN/'subfamily_names.json').read_text());dn=json.loads((RUN/'district_names.json').read_text())
 evidence={d['id']:d for d in json.loads((RUN/'district_evidence.json').read_text())}
 without_captions=sum(not d['captions'] for d in evidence.values())
 work=RUN/'work';base=work/'base';text=base/'text';text.mkdir(parents=True,exist_ok=True)
 original=RUN/'original_names';original.mkdir(exist_ok=True)
 for rel in ['names.json','subfamilies.json','text/districts.json','text/celltext.txt']:
  dst=original/rel;dst.parent.mkdir(exist_ok=True);shutil.copy2(BUILD/'base'/rel,dst)
 old_names['clusters']=[rn[str(i)]['name'] for i in range(len(old_names['clusters']))];old_names['families']=[fn[str(i)]['name'] for i in range(len(old_names['families']))]
 old_names['how']=['caption_grounded_v3']*len(rn);old_names['family_how']=['caption_grounded_v3']*len(fn)
 old_names['counts']={'caption_grounded_v3':len(rn)};old_names['family_counts']={'caption_grounded_v3':len(fn)}
 (base/'names.json').write_text(json.dumps(old_names,ensure_ascii=False))
 for sf in old_sf:sf.update(name=sn[str(sf['id'])]['name'],how='caption_grounded_v3',confidence=sn[str(sf['id'])]['confidence'])
 for d in old_ds:
  has_captions=bool(evidence[d['id']]['captions'])
  d.update(name=dn[str(d['id'])]['name'],how='caption_grounded_v3' if has_captions else 'taxonomy_only_v3',confidence=dn[str(d['id'])]['confidence'] if has_captions else 'low')
 (base/'subfamilies.json').write_text(json.dumps(old_sf,ensure_ascii=False));(text/'districts.json').write_text(json.dumps(old_ds,ensure_ascii=False))
 shutil.copy2(RUN/'celltext.txt',text/'celltext.txt');shutil.copy2(BUILD/'base/text/cell_district.i32.npy',text/'cell_district.i32.npy')
 config=(REPO/'configs/audioxl365m_gsv.toml').read_text().replace(str(BUILD),str(work),1)
 configpath=RUN/'bake.toml';configpath.write_text(config)
 # A new root leaves the old names usable and prevents mixed old/new range indexes.
 if DEST.exists():raise RuntimeError(f'{DEST} already exists; refusing to overwrite an earlier review')
 DEST.mkdir();(DEST/'baked').mkdir()
 sys.path.insert(0,str(REPO/'pipeline'))
 from hexmap.bake import WHOLE
 changed={'clusters.json','families.json','subfamilies.json','manifest.json','manifest.json.gz',
 'baked/labels.json','baked/labels.json.gz','baked/startup.json','baked/startup.json.gz','baked/clusters.rec.gzm',
 'baked/districts.json','baked/districts.json.gz','baked/celltext.gzm','baked/text.json','baked/text.json.gz'}
 whole=set(WHOLE) | {f['file'] for f in (json.loads((SOURCE/'manifest.json').read_text())['baked'].get('facets') or {}).values()}
 changed.update(whole);changed.update(x+'.gz' for x in whole)
 def share(src,dst,rel):
  if src.is_dir() and (rel=='baked' or any(x.startswith(rel+'/') for x in changed)):
   dst.mkdir(exist_ok=True)
   for child in src.iterdir():share(child,dst/child.name,rel+'/'+child.name)
  elif rel in changed and src.is_file():shutil.copy2(src,dst)
  else:dst.symlink_to(src,target_is_directory=src.is_dir())
 for src in SOURCE.iterdir():share(src,DEST/src.name,src.name)
 checks={rel:digest(SOURCE/rel) for rel in ['cells.bin','baked/cells.blk.idx','baked/blocks.json']}
 import upgrade_audio_names as old
 old.REPO=REPO;old.CONFIG_PATH=configpath;old.WORK_BASE=base;old.TEXT_DIR=text;old.BUNDLE=DEST
 old.stage_bake()
 # Geometry placement emits only display fields; retain naming provenance in the shipped records too.
 from hexmap.bake import wgz
 district_path=DEST/'baked/districts.json';district_data=json.loads(district_path.read_text());district_meta={d['id']:d for d in old_ds}
 for d in district_data['districts']:
  d.update({k:district_meta[d['id']][k] for k in ['how','confidence']})
 wgz(district_path,json.dumps(district_data,ensure_ascii=False,separators=(',',':')).encode())
 text_path=DEST/'baked/text.json';text_data=json.loads(text_path.read_text());text_data['bytes']=(DEST/'baked/celltext.gzm').stat().st_size+district_path.stat().st_size
 wgz(text_path,json.dumps(text_data,separators=(',',':')).encode())
 man=json.loads((DEST/'manifest.json').read_text());man['names_note']='Districts, regions and families use DeepSeek V4.1 Flash summaries of representative captions and annotations. Districts without captions are marked low confidence. Cell labels use repeated audible traits and supported languages; existing labels are retained when evidence is insufficient.';man['naming_v3']={'model':MODEL,'date':'2026-12-12','cells':'Caption-consensus rules; existing names retained when evidence is insufficient','hierarchy':'Generated from stratified representative captions and taxonomy; districts without captions are low confidence','districts_without_captions':without_captions,'api_cost_usd':summary['committed_usd']}
 man['baked']['text']['bytes']=text_data['bytes']
 (DEST/'manifest.json').write_text(json.dumps(man,indent=1))
 from hexmap.bake import index_bundle
 index_bundle(DEST)
 for rel,sha in checks.items():assert digest(SOURCE/rel)==sha and digest(DEST/rel)==sha
 # Verify every compressed text member against the new staging labels and the shared cell index.
 import gzip,numpy as np
 tx=json.loads((DEST/'baked/text.json').read_text());blocks=json.loads((DEST/'baked/blocks.json').read_text())['blocks'];indices=np.fromfile(DEST/'baked/cells.blk.idx',dtype='<u4');labels=(RUN/'celltext.txt').read_text().splitlines();blob=(DEST/'baked/celltext.gzm').read_bytes()
 ranges=tx['celltext']['blocks'];n=0
 for block,span in zip(blocks,ranges):
  off,length=span;data=json.loads(gzip.decompress(blob[off:off+length]));idx=indices[block['idx'][0]//4:(block['idx'][0]+block['idx'][1])//4]
  assert data['t']==[labels[int(i)] for i in idx];n+=len(data['t'])
 assert n==len(labels)
 report={'bundle':str(DEST),'verified_cells':n,'geometry_sha256':checks,'hierarchy':summary}
 (RUN/'bake_verification.json').write_text(json.dumps(report,indent=1));print(json.dumps(report),flush=True)

if __name__=='__main__':main()
