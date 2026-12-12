"""Build a small, optional SSP1 overlay without rewriting the MONET pyramid."""
import argparse
import hashlib
import io
import json
import struct
from pathlib import Path
import numpy as np
from members import reader


def build(root, output):
    grid = root/'hexmap/shufflesnap/tiled/monet104m'
    manifest = json.loads((grid/'manifest.json').read_text())
    shape = manifest['gridH'], manifest['gridW']
    meta = np.memmap(grid/'meta.bin', mode='r', dtype='i2,i2,u2,u2', shape=shape)
    refs = np.memmap(grid/'thumbs.bin', mode='r', dtype='u4,u4,u2,u2', shape=shape)
    source = reader(root/'hexmap/monet104-base', root/'monet-thumbs128', refs, meta)
    output.mkdir(parents=True, exist_ok=True)
    regions = []
    for x0,y0 in [(4960,4960), (5056,5056), (2016,8000), (8000,2016)]:
        # Each directory is just 257 little-endian u32 offsets within one small shard.
        stream = io.BytesIO()
        offsets = [0]
        expected = []
        for y in range(y0,y0+64,4):
            for x in range(x0,x0+64,4):
                header = bytearray(struct.pack('<4sIIHH', b'SSP1', x, y, 4, 4))
                body = bytearray()
                for j in range(y,y+4):
                    for i in range(x,x+4):
                        ref, data = source(i,j)
                        header.extend(struct.pack('<III',ref,len(body),len(data)))
                        body.extend(data)
                        expected.append((ref,hashlib.sha256(data).digest()))
                stream.write(header+body)
                offsets.append(stream.tell())
        packed = stream.getvalue()
        key = f'{x0}-{y0}-{hashlib.sha256(packed).hexdigest()[:16]}'
        (output/(key+'.bin')).write_bytes(packed)
        directory = np.asarray(offsets,dtype='<u4').tobytes()
        (output/(key+'.idx')).write_bytes(directory)
        with (output/(key+'.bin')).open('rb') as f:
            for k,(start,end) in enumerate(zip(offsets,offsets[1:])):
                f.seek(start)
                page = f.read(end-start)
                assert struct.unpack_from('<4sIIHH',page) == (b'SSP1',x0+k%16*4,y0+k//16*4,4,4)
                for j in range(16):
                    ref,rel,n = struct.unpack_from('<III',page,16+j*12)
                    blob = page[208+rel:208+rel+n]
                    assert (ref,hashlib.sha256(blob).digest()) == expected[16*k+j]
        regions.append(dict(x=x0,y=y0,key=key,bytes=len(packed)))
        print(key,len(packed),flush=True)
    tmp = output/'index.tmp'
    tmp.write_text(json.dumps(dict(format='SSP1',grid=manifest['id'],regions=regions),indent=2)+'\n')
    tmp.replace(output/'index.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--root',type=Path,default=Path('/data2/hunt-lab'))
    parser.add_argument('--out',type=Path,required=True)
    args = parser.parse_args()
    build(args.root,args.out)
