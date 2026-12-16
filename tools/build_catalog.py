"""Export gameplay facts only, never profiles, images, logs or personal state.

Input: an owner's locally extracted game catalog. Imported records remain
unverified for live actions until their client provenance and transit are tested.
"""
import argparse
import json
from pathlib import Path
import sqlite3


def flatten(node):
    if isinstance(node,dict):
        if all(k in node for k in ('x1','y1','x2','y2')):
            yield node
        else:
            for value in node.values():
                yield from flatten(value)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--catalog',type=Path,required=True)
    parser.add_argument('--maps',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    db=sqlite3.connect(args.catalog.resolve().as_uri()+'?mode=ro',uri=True)
    db.row_factory=sqlite3.Row
    maps={}
    for path in args.maps.glob('*.json'):
        data=json.loads(path.read_text(encoding='utf-8-sig'))
        record=dict(id=data['id'],name=data['name'],floors=[dict(id=str(i),**{k:v for k,v in f.items() if k in ('x1','y1','x2','y2','prev','next')}) for i,f in enumerate(flatten(data.get('foothold',{})))],
                    ropes=list(data.get('ladderRope',{}).values()),portals=list(data.get('portal',{}).values()),bounds={k:v for k,v in data.get('info',{}).items() if k.startswith('VR')},spawns=[])
        for row in db.execute('SELECT kind,id,x,y FROM spawn WHERE map=?',(data['id'],)):
            record['spawns'].append(dict(row))
        maps[str(data['id'])]=record
    items={}
    for row in db.execute('SELECT id,name,payload FROM entity WHERE kind=?',('item',)):
        data=json.loads(row['payload']);info=data.get('data',data).get('info',{})
        # "price" is deliberately excluded: metadata prices may be resale values.
        keys=('hp','mp','hpR','mpR','slotMax','reqLevel','reqJob','reqSTR','reqDEX','reqINT','reqLUK','incPAD','incMAD','incSTR','incDEX','incINT','incLUK')
        items[row['id']]=dict(name=row['name'],**{k:info[k] for k in keys if k in info})
    output=dict(schema=1,provenance='owner local extracted game catalog; live transit unverified',maps=maps,items=items)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(output,separators=(',',':')),encoding='utf-8')
    print(json.dumps(dict(maps=len(maps),items=len(items),bytes=args.output.stat().st_size)))


if __name__=='__main__':
    main()
