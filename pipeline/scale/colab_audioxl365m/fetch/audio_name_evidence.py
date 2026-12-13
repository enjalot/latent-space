"""Caption-consensus cell labels and stratified evidence for the audio naming pass.

No network calls. Taxonomy is supporting evidence, not an assertion of activity.
"""
import json, math, re, time
from collections import Counter, defaultdict
from pathlib import Path
import numpy as np
import pyarrow.parquet as pq
from upgrade_audio_names import build_lang_names

BUILD = Path('/data2/hunt-lab/hexmap/build/audioxl365m')
RUN = BUILD / 'naming_v3_20261212'
# Caption words nominate audible traits. Each caption contributes at most one vote per trait.
FEATURES = {
 'Speech':'speech speaking speaks spoken voice voices speaker speakers says saying talks speak explains explaining lecturer lectures narrates',
 'Conversation':'conversation conversing chatting talking dialogue discussion',
 'Narration':'narration narrating narrator monologue',
 'Overlapping voices':'overlapping babble chattering',
 'Shouting':'shout shouts shouting yelled yelling yells',
 'Whispering':'whisper whispers whispering',
 'Laughter':'laugh laughs laughing laughter giggling chuckling',
 'Crying':'crying sobbing sobs weeping',
 'Screaming':'screaming screams screeching',
 'Crowd voices':'crowd crowds cheering cheers applause clapping',
 'Singing':'singing sings sung vocals vocalists',
 'Chanting':'chant chanting chants',
 'Humming tones':'humming hums hum',
 'Breathing':'breathing breath breaths panting',
 'Coughing':'cough coughing coughs',
 'Music':'music musical instrumental melody melodic',
 'Lectured speech':'lecture lectures lecturer lecturing instructional explaining explains',
 'Dramatic speech':'dramatic dramatically emphatic emphatically menacing menacingly',
 'Recited speech':'recites reciting recitation prayer praying',
 'Word pronunciation':'pronunciation pronouncing pronounces syllable syllables',
 'Mechanical hum':'hum humming hums buzzing buzz',
 'Bubbling sounds':'bubbling bubble bubbles gurgles gurgling gulping gulp',
 'Growling':'growl growls growling guttural',
 'Low rumbles':'rumble rumbling rumbles',
 'Metallic clinks':'clink clinks clinking clang clanging clanks clanking',
 'Electronic tones':'electronic digital synthesized',
 'Jazz music':'jazz jazzy',
 'Rock music':'rock',
 'Metal music':'metal',
 'Folk music':'folk',
 'Funk music':'funk funky',
 'Blues music':'blues bluesy',
 'Ambient music':'ambient',
 'Techno music':'techno',
 'House music':'house',
 'Reggae music':'reggae',
 'Bluegrass music':'bluegrass',
 'Salsa music':'salsa',
 'Samba music':'samba',
 'Tango music':'tango',
 'Flamenco music':'flamenco',
 'Qawwali singing':'qawwali',
 'Gospel singing':'gospel',
 'Throat singing':'throat',
 'Piano':'piano keyboard',
 'Acoustic guitar':'acoustic',
 'Guitar':'guitar guitars guitarist strumming strummed',
 'Electric guitar':'distorted electric',
 'Bass':'bass bassline',
 'Drums':'drums drumming drummer drumbeat drumbeats',
 'Percussion':'percussion percussive',
 'Cymbals':'cymbal cymbals',
 'Strings':'strings string violin violins cello orchestral orchestra',
 'Violin':'violin violins fiddle',
 'Cello':'cello',
 'Flute':'flute flutes',
 'Brass':'brass trumpet trombone tuba',
 'Saxophone':'saxophone sax',
 'Clarinet':'clarinet',
 'Accordion':'accordion',
 'Harp':'harp',
 'Organ':'organ',
 'Sitar':'sitar',
 'Tabla':'tabla',
 'Oud':'oud',
 'Erhu':'erhu',
 'Koto':'koto',
 'Guzheng':'guzheng',
 'Shakuhachi':'shakuhachi',
 'Gamelan':'gamelan',
 'Balafon':'balafon',
 'Kora':'kora',
 'Synthesizer':'synth synths synthesizer synthesizers synthesized',
 'Electronic beats':'beats beat rhythmic rhythm',
 'Rapping':'rapping rap rapper',
 'Choral singing':'choir choral chorus',
 'Distorted tones':'distorted distortion buzzing',
 'Sustained tones':'sustained drone droning',
 'Ringing tones':'ringing chimes chiming bell bells',
 'Whistling':'whistle whistling whistles',
 'Beeps':'beep beeps beeping bleep',
 'Alarms':'alarm alarms siren sirens',
 'Static':'static crackle crackling',
 'Clicks':'click clicks clicking',
 'Taps':'tap taps tapping',
 'Thuds':'thud thuds thudding',
 'Rattling':'rattle rattles rattling',
 'Scraping':'scrape scraping scraping',
 'Squeaking':'squeak squeaks squeaking',
 'Rustling':'rustling rustle',
 'Footsteps':'footsteps footstep walking footsteps',
 'Impacts':'impact impacts bang bangs banging crash crashes crashing',
 'Explosions':'explosion explosions explosive',
 'Gunfire':'gunshots gunshot gunfire shooting',
 'Engine sounds':'engine engines motor motors',
 'Revving engines':'revving revs accelerates accelerating acceleration',
 'Traffic':'traffic vehicles honking horns',
 'Tires screeching':'tires tyres skidding',
 'Train sounds':'train trains railway locomotive',
 'Aircraft':'airplane aircraft jet helicopter',
 'Machinery':'machine machinery mechanical machinery',
 'Tools':'drill drilling saw sawing grinding',
 'Doors':'door doors closing slamming',
 'Water sounds':'water watery liquid',
 'Flowing water':'flowing stream river gurgling trickling',
 'Splashing':'splash splashing splashes',
 'Waves':'waves surf ocean',
 'Rain':'rain rainfall raining raindrops',
 'Thunder':'thunder thunderstorm',
 'Wind':'wind windy whooshing windblown',
 'Fire crackling':'fire fireplace burning',
 'Bird calls':'bird birds birdcall birdsong chirping tweeting',
 'Chicken calls':'chicken chickens clucking rooster crowing',
 'Duck calls':'duck ducks quacking',
 'Crow calls':'crow crows cawing',
 'Owl calls':'owl owls hooting',
 'Dog barks':'dog dogs barking barks',
 'Cat calls':'cat cats meowing meows purring',
 'Frog calls':'frog frogs croaking',
 'Insects':'insect insects crickets cicadas',
 'Animal calls':'animal animals howling growling grunting',
}
SPEECH_WORDS=set(FEATURES['Speech'].split()) | {'monologue','narration','conversation'}
MUSIC_WORDS=set(FEATURES['Music'].split()) | {'guitar','drums','song','track','band','ensemble','sings','singing','synthesizer'}
# Broad terms alone must not invent an instrument or sound source.
REQUIRE = {'Acoustic guitar': {'guitar','guitars','strumming'}, 'Electric guitar': {'guitar','guitars'},
           'Tires screeching': {'screech','screeching','screeches','skidding'},
           'Fire crackling': {'crackling','crackle','roaring'}, 'Doors': {'door','doors'},
           'Mechanical hum': {'machine','mechanical','machinery','refrigerator','motor','appliance','engine','stove'},
           'Throat singing': {'singing','sings','sung'},
           'Lectured speech':SPEECH_WORDS, 'Dramatic speech':SPEECH_WORDS, 'Recited speech':SPEECH_WORDS,
           'Electronic beats': {'music','electronic','synth','dance','techno','hip','hop'}}
for f in ['Jazz music','Rock music','Metal music','Folk music','Funk music','Blues music','Ambient music','Techno music','House music','Reggae music','Bluegrass music','Salsa music','Samba music','Tango music','Flamenco music']: REQUIRE[f]=MUSIC_WORDS
PARENTS = {'Piano':'Music','Guitar':'Music','Acoustic guitar':'Guitar','Electric guitar':'Guitar',
 'Bass':'Music','Drums':'Music','Percussion':'Music','Violin':'Strings','Cello':'Strings','Strings':'Music',
 'Singing':'Speech','Choral singing':'Singing','Chanting':'Speech','Rapping':'Speech','Conversation':'Speech',
 'Narration':'Speech','Shouting':'Speech','Whispering':'Speech','Overlapping voices':'Speech','Crowd voices':'Speech',
 'Revving engines':'Engine sounds','Chicken calls':'Bird calls','Duck calls':'Bird calls','Crow calls':'Bird calls','Owl calls':'Bird calls',
 'Flowing water':'Water sounds','Splashing':'Water sounds','Waves':'Water sounds','Rain':'Water sounds',
 'Dog barks':'Animal calls','Cat calls':'Animal calls','Frog calls':'Animal calls','Bird calls':'Animal calls'}
for k in ['Flute','Brass','Saxophone','Clarinet','Accordion','Harp','Organ','Sitar','Tabla','Oud','Erhu','Koto','Guzheng','Shakuhachi','Gamelan','Balafon','Kora','Synthesizer','Electronic beats']:
 PARENTS[k]='Music'
for f in ['Lectured speech','Dramatic speech','Recited speech','Word pronunciation']: PARENTS[f]='Speech'
for f in ['Jazz music','Rock music','Metal music','Folk music','Funk music','Blues music','Ambient music','Techno music','House music','Reggae music','Bluegrass music','Salsa music','Samba music','Tango music','Flamenco music']: PARENTS[f]='Music'
PARENTS['Mechanical hum']='Humming tones'
PARENTS['Synthesizer']='Electronic tones'
TOK = re.compile(r"[a-z]+")
WORD_FEATURES=defaultdict(set)
for f, words in FEATURES.items():
 for w in words.split(): WORD_FEATURES[w].add(f)
BROAD = {'Speech': 'Speech textures', 'Music': 'Mixed music textures', 'Animal  -  bioacoustics':'Animal sounds',
 'Nature  -  environmental':'Environmental sounds', 'Human non-speech':'Human vocal sounds',
 'Urban  -  transport':'Transport sounds', 'Domestic  -  household':'Household sounds',
 'Industrial  -  mechanical':'Mechanical sounds', 'Interface  -  electronic':'Electronic sounds',
 'Sports  -  recreation':'Voices and movement', 'Sound effects  -  designed sounds':'Mixed sound textures'}

def caption_features(caption):
 words=set(TOK.findall(caption.lower())); found=set()
 for w in words: found.update(WORD_FEATURES.get(w, ()))
 return {f for f in found if f not in REQUIRE or words & REQUIRE[f]}


STYLE={
 'Slow': re.compile(r'\b(?:slow(?:ly)?|deliberate(?:ly)?)\b'),
 'Fast': re.compile(r'\b(?:fast|rapid(?:ly)?|quick(?:ly)?)\b'),
 'Soft': re.compile(r'\b(?:soft(?:ly)?|gentle|gently)\b'),
 'Reverberant': re.compile(r'\b(?:reverberant|reverberation|echoing|resonant)\b'),
 'Distorted': re.compile(r'\b(?:distorted|distortion|fuzzy)\b'),
 'Rhythmic': re.compile(r'\b(?:rhythmic|rhythmically|pulsating|pulsing)\b'),
 'Low-pitched': re.compile(r'\b(?:deep|low-pitched|low pitch)\b'),
 'High-pitched': re.compile(r'\b(?:high-pitched|high pitch|shrill)\b'),
}

def label_from_evidence(caps, languages, top_class):
 counts=Counter()
 for c in caps: counts.update(caption_features(c))
 n=len(caps); need=max(2, math.ceil(n*.5)); supported={k:v for k,v in counts.items() if v>=need}
 # Keep specific traits when supported as strongly as their broader parent.
 for child in list(supported):
  parent=PARENTS.get(child)
  if child in supported and parent in supported and supported[child]>=supported[parent]*.65: supported.pop(parent,None)
 ranked=sorted(supported,key=lambda k:(-counts[k], k in ('Speech','Music','Water sounds','Animal calls'),k))
 primary=ranked[0] if ranked else BROAD.get(top_class,'Mixed sounds')
 secondary=next((k for k in ranked[1:] if k not in ('Speech','Music','Animal calls','Water sounds') and counts[k]>=max(3,math.ceil(n*.4))),None)
 if primary=='Shouting' and 'Crowd voices' in counts and counts['Crowd voices']>=need: primary='Crowd voices and shouts';secondary=None
 elif primary=='Crowd voices' and counts['Shouting']>=need: primary='Crowd voices and shouts';secondary=None
 if secondary and secondary.lower() not in primary.lower(): primary += ' and ' + secondary[0].lower()+secondary[1:]
 if primary in ('Speech','Conversation','Narration','Lectured speech','Dramatic speech') and counts['Music']>=need: primary+=' over music'
 style_counts={k:sum(bool(p.search(c.lower())) for c in caps) for k,p in STYLE.items()}
 style=max(style_counts,key=style_counts.get) if style_counts else None
 if ranked and style and style_counts[style]>=max(3,math.ceil(n*.6)) and style.lower() not in primary.lower(): primary=style+' '+primary[0].lower()+primary[1:]
 vocal = any(k in supported for k in ['Speech','Conversation','Narration','Overlapping voices','Shouting','Whispering','Singing','Chanting','Rapping','Lectured speech','Dramatic speech','Recited speech','Word pronunciation'])
 if languages and vocal and languages[0][1]>=.6: primary=languages[0][0]+' '+primary[0].lower()+primary[1:]
 return primary, counts, ('caption_consensus' if ranked else 'broad_fallback')


def prepare():
 RUN.mkdir(parents=True,exist_ok=True);t0=time.monotonic()
 voc=json.loads((BUILD/'meta/vocabs.json').read_text()); lang=build_lang_names(voc['lang_id'])
 lang_names={x.lower():x for x in lang if x and len(x)>2};lang_names['chinese']='Chinese';lang_names['mandarin chinese']='Mandarin'
 lang_re=re.compile(r'\b('+ '|'.join(re.escape(x) for x in sorted(lang_names,key=len,reverse=True))+r')\b',re.I)
 a1=np.load(BUILD/'meta/tax_l1.u8.npy',mmap_mode='r');a3=np.load(BUILD/'meta/tax_l3.u16.npy',mmap_mode='r');al=np.load(BUILD/'meta/lang_id.u8.npy',mmap_mode='r')
 layout=np.load(BUILD/'base/layout.npz');cent_of_cell=layout['cent_of_cell'];cell_regions=layout['ccl'];region_families=layout['fam'];med=np.load(BUILD/'map_v2_2d/top10_medoids.npz')['rows']
 cd=np.load(BUILD/'base/text/cell_district.i32.npy');nc=len(cd);nd=int(cd.max())+1
 print('Loading representative captions',flush=True)
 cap_map={}
 for batch in pq.ParquetFile(BUILD/'meta/medoid_records.parquet').iter_batches(columns=['row','short_caption'],batch_size=100000):
  d=batch.to_pydict();cap_map.update((r,c.strip()) for r,c in zip(d['row'],d['short_caption']) if c and len(c.strip())>=6)
 print(f'Loaded {len(cap_map):,} captions in {time.monotonic()-t0:.1f}s',flush=True)
 old=(BUILD/'base/text/celltext.txt').read_text().splitlines()
 # Fixed seed, all families, plus known mixed-cell examples. One pilot of 316-ish cells.
 rng=np.random.default_rng(20261212);pilot={6}
 fam=region_families[cell_regions]
 for f in np.unique(fam):
  candidates=np.flatnonzero(fam==f);pilot.update(rng.choice(candidates,min(7,len(candidates)),replace=False).tolist())
 labels=['']*nc;methods=Counter();evidence=[];pilot_records=[]
 order=np.argsort(cd,kind='stable');bounds=np.searchsorted(cd[order],np.arange(nd+1))
 for district in range(nd):
  cells=order[bounds[district]:bounds[district+1]];classes=Counter();tax=Counter();languages=Counter();features=Counter();sample_caps=[];examples=Counter()
  # Sample across each district, not just the first few cells, with two captions per sampled cell.
  sample_cells=set(cells[np.linspace(0,len(cells)-1,min(8,len(cells)),dtype=int)].tolist())
  for cell in cells.tolist():
   rows=med[cent_of_cell[cell]];rows=rows[rows>=0]
   c1=Counter(int(x) for x in a1[rows] if x);c3=Counter(int(x) for x in a3[rows] if x);cl=Counter(int(x) for x in al[rows] if x)
   langs=[(lang[k],round(v/max(1,len(rows)),2)) for k,v in cl.most_common(3)]
   caps=[cap_map[int(r)] for r in rows if int(r) in cap_map]
   cap_langs=Counter()
   for cap in caps:cap_langs.update(set(lang_names[m.group(0).lower()] for m in lang_re.finditer(cap)))
   if caps and cap_langs and cap_langs.most_common(1)[0][1]/len(caps)>=.6 and (not langs or langs[0][1]<.6):
    langs=[(l,round(v/len(caps),2)) for l,v in cap_langs.most_common(3)]
   top=voc['tax_l1'][c1.most_common(1)[0][0]] if c1 else ''
   label,fc,method=label_from_evidence(caps,langs,top)
   if method=='broad_fallback':label=old[cell];method='retained_insufficient_consensus'
   labels[cell]=label;methods[method]+=1
   classes.update(c1);tax.update(c3);languages.update(cl);features.update(fc);examples[label]+=1
   if cell in sample_cells and caps:sample_caps.extend(caps[i] for i in sorted({0,len(caps)//2}))
   if cell in pilot:
    pilot_records.append(dict(id=cell,district=district,region=int(cell_regions[cell]),family=int(fam[cell]),old=old[cell],name=label,method=method,captions=caps[:6],traits=fc.most_common(6),languages=langs,taxonomy=[(voc['tax_l3'][k],v) for k,v in c3.most_common(3)]))
  total=sum(classes.values()) or 1;cid=int(cell_regions[cells[0]])
  evidence.append(dict(id=district,cluster=cid,family=int(region_families[cid]),n_cells=len(cells),langs=[(lang[k],round(v/total,2)) for k,v in languages.most_common(3) if v/total>=.15],
   taxonomy=[(voc['tax_l3'][k].split('/')[-1],round(v/total,2)) for k,v in tax.most_common(3)],traits=features.most_common(8),captions=list(dict.fromkeys(sample_caps))[:12],cell_names=examples.most_common(5),fallback=examples.most_common(1)[0][0]))
  if district%2000==0:print(f'{district:,}/{nd:,} districts, {(time.monotonic()-t0)/60:.1f} min',flush=True)
 (RUN/'celltext.txt').write_text('\n'.join(labels));(RUN/'district_evidence.json').write_text(json.dumps(evidence,ensure_ascii=False))
 (RUN/'pilot_cells.json').write_text(json.dumps(pilot_records,ensure_ascii=False,indent=1))
 summary=dict(cells=nc,districts=nd,pilot=len(pilot_records),methods=dict(methods),unique_names=len(set(labels)),changed=sum(x!=y for x,y in zip(labels,old)),top_names=Counter(labels).most_common(20),seconds=round(time.monotonic()-t0,1))
 (RUN/'evidence_summary.json').write_text(json.dumps(summary,indent=1));print(json.dumps(summary),flush=True)

if __name__=='__main__':prepare()
