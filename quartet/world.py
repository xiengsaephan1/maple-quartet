"""Geometry-based world routing and platform transit planning.

Edges are candidates derived from measured movement limits. The navigator must
verify every edge at runtime and blacklist failed approaches for this objective.
No path is called live-tested because a static graph contains it.
"""
from collections import deque
from dataclasses import dataclass
import heapq
import itertools
import hashlib
import json
import math
from pathlib import Path
import struct
from .memory import Changed


def height(floor,x):
    if floor['x1']==floor['x2'] or not min(floor['x1'],floor['x2'])<=x<=max(floor['x1'],floor['x2']):
        return None
    return floor['y1']+(x-floor['x1'])*(floor['y2']-floor['y1'])/(floor['x2']-floor['x1'])


def shape(f):
    return tuple(f[k] for k in ('x1','y1','x2','y2'))


@dataclass(frozen=True)
class MotionModel:
    jump_height: float
    jump_distance: float
    step_height: float=16
    maximum_drop: float=400

    def __post_init__(self):
        if not (10<=self.jump_height<=200 and 10<=self.jump_distance<=400 and 0<=self.step_height<=32 and 0<self.maximum_drop<=800):
            raise ValueError('Invalid movement measurement')


class World:
    def __init__(self,path=None):
        self.path=Path(path) if path is not None else Path(__file__).parent/'data/world.json'
        data=json.loads(self.path.read_text(encoding='utf-8'))
        if data['schema']!=2:
            raise ValueError('Unsupported catalog schema')
        self.maps={int(k):v for k,v in data['maps'].items()}
        self.items={int(k):v for k,v in data['items'].items()}
        self.sources=data.get('sources',[])
        self.skills=data.get('skills',{})
        self.shapes={k:{shape(f) for f in m['floors']} for k,m in self.maps.items()}
        self.components={}
        for mid,m in self.maps.items():
            by_id={str(f['id']):i for i,f in enumerate(m['floors'])}
            if len(by_id)!=len(m['floors']):raise ValueError('Ambiguous original foothold IDs')
            links={i:set() for i in range(len(m['floors']))}
            for i,f in enumerate(m['floors']):
                for key in ('prev','next'):
                    other=by_id.get(str(f.get(key,0))) if f.get(key,0) else None
                    if other is not None:links[i].add(other);links[other].add(i)
            groups={};remaining=set(links)
            while remaining:
                pending=[remaining.pop()];label=len(groups)
                while pending:
                    index=pending.pop();groups[index]=label
                    neighbors=links[index]&remaining;remaining-=neighbors;pending.extend(neighbors)
            self.components[mid]=groups

    def verify_sources(self,client):
        if not self.sources:
            raise Changed('Catalog has no installed-client provenance')
        root=Path(client.process.path).parent/'Data'
        for source in self.sources:
            relative=Path(source['relative'])
            if relative.is_absolute() or '..' in relative.parts:
                raise Changed('Invalid catalog source path')
            digest=hashlib.sha256()
            with (root/relative).open('rb') as stream:
                for chunk in iter(lambda:stream.read(1024*1024),b''):
                    digest.update(chunk)
            if digest.hexdigest()!=source['sha256']:
                raise Changed('Installed data changed; refresh the independent catalog')
        return True

    def route(self,start,target,blocked=frozenset()):
        if start not in self.maps or target not in self.maps:
            raise ValueError('Map is not in the imported catalog')
        queue=deque([(start,[])])
        seen={start}
        while queue:
            mid,path=queue.popleft()
            if mid==target:
                return path
            for portal in self.maps[mid]['portals']:
                destination=portal.get('tm')
                if (mid,portal['pn']) in blocked or portal.get('pt') not in (1,2) or portal.get('script') or destination not in self.maps or destination in seen:
                    continue
                arrival=[p for p in self.maps[destination]['portals'] if p['pn']==portal.get('tn') and p['pn']!='sp']
                if len(arrival)!=1:
                    continue
                seen.add(destination)
                queue.append((destination,path+[dict(source=mid,target=destination,portal=portal,arrival=arrival[0])]))
        raise ValueError('No verified catalog portal chain to the agreed destination')

    def identify(self,client):
        before=client.read()
        p=client.process;pending=[before.foothold];seen={};limits=3000
        # Reuse the owner's inspection strategy: seed the live graph from the
        # player AND every coherently observed monster controller. A small
        # isolated player platform alone is shared by several island maps.
        from .monsters import Monsters
        from .owner.map_matching import match_shapes
        actor=client.roots()[0];ctrl=p.qword(actor+0x12b8)-0x20
        plain=p.qword(ctrl+0x2c8)
        if p.long(ctrl+0x2b0)==plain:pending.append(plain)
        for mob in Monsters(client).read()['mobs']:
            pending.extend((mob['foothold_a'],mob['foothold_b']))
        while pending:
            pointer=pending.pop()
            if pointer in seen or pointer<65536:
                continue
            if len(seen)>=limits:
                raise Changed('Foothold graph exceeded bound')
            raw=p.read(pointer,0x70)
            coords=struct.unpack_from('<4i',raw)
            if max(abs(v) for v in coords)>100000 or coords[:2]==coords[2:]:
                raise Changed('Invalid live foothold geometry')
            seen[pointer]=coords
            pending.extend(struct.unpack_from('<2Q',raw,0x60))
            if p.read(pointer,0x70)!=raw:
                raise Changed('Geometry changed during map observation')
        live=set(seen.values())
        records=[dict(id=mid,name=self.maps[mid]['name'],shapes=known,ropes=len(self.maps[mid]['ropes'])) for mid,known in self.shapes.items()]
        matches=match_shapes(live,records)
        after=client.read()
        if after.epoch!=before.epoch or after.channel!=before.channel or after.foothold and after.foothold not in seen:
            raise Changed('Map transitioned during identification')
        if (not matches or matches[0]['fraction']<.95 or len(matches)>1 and matches[0]['overlap']==matches[1]['overlap']):
            raise Changed('Map geometry is unavailable or ambiguous: '+str([m['id'] for m in matches[:12]]))
        return dict(map_id=matches[0]['id'],geometry_token=tuple(sorted(seen)),character=after)

    def floor_at(self,map_id,xy,tolerance=35):
        choices=[]
        for index,f in enumerate(self.maps[map_id]['floors']):
            y=height(f,xy[0])
            if y is not None and abs(y-xy[1])<=tolerance:
                choices.append((abs(y-xy[1]),index))
        if not choices:
            raise ValueError('No supported floor at the observed position')
        return min(choices)[1]

    def transit(self,map_id,start,target,model,blocked=frozenset()):
        m=self.maps[map_id]
        floors=m['floors'];source=self.floor_at(map_id,start);goal=self.floor_at(map_id,target)
        serial=itertools.count()
        queue=[(0,next(serial),source,[])];best={}
        while queue:
            cost,_,index,path=heapq.heappop(queue)
            if cost>=best.get(index,math.inf):
                continue
            best[index]=cost
            if index==goal:
                return path+[dict(kind='walk',to=tuple(target),floor=goal)]
            a=floors[index]
            if a['x1']==a['x2']:
                continue
            arrival=path[-1]['to'] if path else start
            barriers=[]
            for wi,wall in enumerate(floors):
                if self.components[map_id][wi]!=self.components[map_id][index]:continue
                if wall['x1']!=wall['x2']:continue
                wy=height(a,wall['x1'])
                if wy is not None and min(wall['y1'],wall['y2'])+2<wy<=max(wall['y1'],wall['y2'])+2:
                    barriers.append(wall['x1'])
            def clear_approach(point):
                # Vertical footholds are solid stair/cliff faces. A horizontal
                # floor can continue underneath one in the data; that does not
                # make the position behind the face walk-reachable.
                for wx in barriers:
                    # A live position touching a wall must be allowed to back
                    # away on its own floor before attempting another jump.
                    side=(a['x1']+a['x2'])/2-wx
                    if (abs(arrival[0]-wx)<=12 and (point[0]-wx)*side>0 and
                            abs(point[0]-wx)>abs(arrival[0]-wx)):
                        continue
                    if min(arrival[0],point[0])-12<wx<max(arrival[0],point[0])+12:return False
                return True
            for other,b in enumerate(floors):
                if other==index or b['x1']==b['x2']:
                    continue
                lo=max(min(a['x1'],a['x2']),min(b['x1'],b['x2']))
                hi=min(max(a['x1'],a['x2']),max(b['x1'],b['x2']))
                pairs=[]
                if lo<=hi:
                    margin=min(12,(hi-lo)/3)
                    pairs=[((x,height(a,x)),(x,height(b,x))) for x in ((lo+hi)/2,lo+margin,hi-margin)]
                    # Take off before a raised platform's solid side, then land
                    # inside it. Aligning directly underneath its edge can be
                    # impossible even though the lower foothold overlaps it.
                    left,right=sorted((b['x1'],b['x2']))
                    inset=min(12,(right-left)/3)
                    for ox,tx in ((left-20,left+inset),(right+20,right-inset)):
                        oy,ty=height(a,ox),height(b,tx)
                        if oy is not None and ty is not None and oy>ty:pairs.insert(0,((ox,oy),(tx,ty)))
                else:
                    def inset_ends(f):
                        left,right=sorted((f['x1'],f['x2']));margin=min(12,(right-left)/3)
                        return [(x,height(f,x)) for x in (left+margin,right-margin)]
                    pairs=[(origin,destination) for origin in inset_ends(a) for destination in inset_ends(b)]
                for origin,destination in pairs:
                    if not clear_approach(origin):continue
                    dx=abs(origin[0]-destination[0]);rise=origin[1]-destination[1]
                    if dx<=3 and abs(rise)<=model.step_height:
                        kind='walk'
                    elif -model.maximum_drop<=rise<0 and dx<=model.jump_distance:
                        kind='drop'
                    elif 0<=rise<=model.jump_height and dx<=model.jump_distance*math.sqrt(max(.05,1-rise/model.jump_height)):
                        kind='jump'
                    else:
                        continue
                    edge=(index,other,kind,round(origin[0],2),round(destination[0],2))
                    if edge not in blocked:
                        action=dict(kind=kind,origin=origin,to=destination,floor=other,edge=edge)
                        heapq.heappush(queue,(cost+math.dist(arrival,origin)+math.dist(origin,destination)+(50 if kind=='jump' else 20),next(serial),other,path+[action]))
            for rope_index,rope in enumerate(m['ropes']):
                x=rope['x'];top,bottom=sorted((rope['y1'],rope['y2']))
                y=height(a,x)
                if y is None or not top-15<=y<=bottom+model.jump_height or not clear_approach((x,y)):
                    continue
                for other,b in enumerate(floors):
                    by=height(b,x)
                    edge=(index,other,'rope',rope_index)
                    if other!=index and by is not None and top-30<=by<=top+25 and edge not in blocked:
                        action=dict(kind='rope',origin=(x,y),to=(x,by),floor=other,rope=rope,edge=edge)
                        heapq.heappush(queue,(cost+abs(y-by)+50,next(serial),other,path+[action]))
        raise ValueError('No reachable transit path; retain the agreed destination')

    def hunting_zones(self,map_id):
        floors=self.maps[map_id]['floors'];groups=[]
        # Connected walkable surfaces are grouped by touching endpoints.
        remaining={i for i,f in enumerate(floors) if f['x1']!=f['x2']}
        while remaining:
            pending=[remaining.pop()];group=[]
            while pending:
                index=pending.pop();group.append(index);f=floors[index]
                ends={(f['x1'],f['y1']),(f['x2'],f['y2'])}
                touching={j for j in remaining if ends & {(floors[j]['x1'],floors[j]['y1']),(floors[j]['x2'],floors[j]['y2'])}}
                remaining-=touching;pending.extend(touching)
            spawns=[]
            for s in self.maps[map_id]['spawns']:
                if (s['kind'] in ('mob','monster') and not s.get('hidden',False) and s.get('mobTime',0)>=0 and
                        any(height(floors[i],s['x']) is not None and abs(height(floors[i],s['x'])-s['y'])<100 for i in group)):
                    spawns.append(s)
            if spawns:
                groups.append(dict(id=str(min(group)),floors=group,spawn_count=len(spawns),spawns=spawns))
        return groups
