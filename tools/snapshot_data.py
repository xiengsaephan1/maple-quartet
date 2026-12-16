"""Copy three read-only data files into a private parser workspace.

Some libwz WASM builds cannot open UNC paths. Copies are never release inputs;
the extraction output records their hashes and verifies the live originals.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

SOURCES=('Map/Map/Map0/Map0_000.wz','Item/Consume/Consume_000.wz','Skill/_Canvas/_Canvas_000.wz','String/String_000.wz')


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--data',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    records=[]
    for relative in SOURCES:
        source=args.data/relative;target=args.output/relative
        target.parent.mkdir(parents=True,exist_ok=True)
        with source.open('rb') as original,target.open('wb') as copy:
            shutil.copyfileobj(original,copy)
        source_hash=hashlib.sha256(source.read_bytes()).hexdigest()
        if source_hash!=hashlib.sha256(target.read_bytes()).hexdigest():
            raise RuntimeError('Data file changed during snapshot')
        records.append(dict(relative=relative,sha256=source_hash))
    print(json.dumps(records))


if __name__=='__main__':
    main()
