"""Bounded read-only current-build monster pool and checked combat observations.

HP is a paired percentage, not exact monster HP. An unreadable or changed pool
never authorizes attack input. No heap scan, game calls or memory writes occur.
"""
import struct
import time
from .memory import Changed

ROOT=0x390e208
POOL_TYPE=0x328ed30
MOB_TYPE=0x328d3c0
CONTROLLER_TYPE=53533784
TEMPLATE_TYPE=51438960


class Monsters:
    def __init__(self,client):
        self.client=client
        client.process.verify_code(0x16da7c7,bytes.fromhex('488b0d3a3a2302'))
        client.process.verify_code(0x1afa26b,bytes.fromhex('488d054e317901'))

    def decode(self,obj):
        p=self.client.process;b=p.base;raw=p.read(obj,0x520)
        if struct.unpack_from('<Q',raw)[0]!=b+MOB_TYPE:raise Changed('Unsupported monster object type')
        instance=struct.unpack_from('<I',raw,0x3a8)[0]
        template=struct.unpack_from('<Q',raw,0x3b0)[0]
        if not instance or template<65536 or p.qword(template)!=b+TEMPLATE_TYPE:raise Changed('Monster identity/template unavailable')
        species=p.u32(template+0x60);text=p.qword(template+0x68)
        encoded=p.read(text,96);end=encoded.find(b'\0')
        if not 0<end<96:raise Changed('Monster name is unavailable')
        name=encoded[:end].decode('utf-8')
        if any(ord(c)<32 for c in name):raise Changed('Invalid monster name')
        positions=[];controllers=[];grounds=[]
        for offset in (0x2b8,0x2c0):
            interface=struct.unpack_from('<Q',raw,offset)[0];ctrl=interface-0x20
            if ctrl<65536 or p.qword(ctrl)!=b+CONTROLLER_TYPE:raise Changed('Unsupported monster controller')
            positions.append((p.wrapper(ctrl+0x170,8),p.wrapper(ctrl+0x188,8)));controllers.append(ctrl)
            plain=p.qword(ctrl+0x2c8)
            grounds.append(plain if p.long(ctrl+0x2b0)==plain else 0)
        dead=bool(struct.unpack_from('<I',raw,0x4ec)[0] or struct.unpack_from('<I',raw,0x50c)[0] or struct.unpack_from('<I',raw,0x514)[0]==0x7fffffff)
        hp,mirror=struct.unpack('<ii',p.read(obj+0x8bc,8))
        health=hp if hp==mirror and 0<=hp<=100 else None
        # Controllers can legitimately differ during prediction; expose A's
        # checked position and B separately rather than claiming exact equality.
        x,y=positions[0]
        if max(abs(x),abs(y))>100000:raise Changed('Monster position outside supported bounds')
        if (p.qword(obj)!=b+MOB_TYPE or p.u32(obj+0x3a8)!=instance or p.qword(obj+0x3b0)!=template or
                p.qword(obj+0x2b8)!=controllers[0]+0x20 or p.qword(obj+0x2c0)!=controllers[1]+0x20 or
                p.u32(template+0x60)!=species or p.qword(template+0x68)!=text or p.read(text,end+1)!=encoded[:end+1]):
            raise Changed('Monster changed during observation')
        return dict(object=obj,instance=instance,species=species,name=name,x=x,y=y,predicted_x=positions[1][0],predicted_y=positions[1][1],foothold_a=grounds[0],foothold_b=grounds[1],hp_percent=health,dead=dead)

    def read(self):
        p=self.client.process;b=p.base
        for attempt in range(3):
            try:
                roots=self.client.roots();pool=p.qword(b+ROOT)
                if pool<65536 or p.qword(pool)!=b+POOL_TYPE:raise Changed('Monster pool unavailable')
                count=p.wrapper(pool+0x40,4);head,tail=struct.unpack('<QQ',p.read(pool+0x58,16))
                if not 0<=count<=1024 or bool(count)!=bool(head) or bool(count)!=bool(tail):raise Changed('Monster list header inconsistent')
                mobs=[];nodes=[];seen=set();position=head;previous=0
                for _ in range(count):
                    if position<65536 or position in seen:raise Changed('Monster list cycle or short chain')
                    seen.add(position);node=position-0x28;raw=p.read(node,0x38)
                    table,next_node,prev_node=struct.unpack_from('<QQQ',raw)
                    if table!=b+0x3212588 or prev_node!=previous or struct.unpack_from('<Q',raw,0x20)[0]!=b+0x3212590:
                        raise Changed('Monster list node links/type changed')
                    obj=struct.unpack_from('<Q',raw,0x30)[0]
                    mobs.append(self.decode(obj));nodes.append((node,raw));previous=node
                    position=next_node+0x28 if next_node else 0
                if position or (count and previous+0x28!=tail):raise Changed('Monster count/tail did not reconcile')
                if (self.client.roots()!=roots or p.qword(b+ROOT)!=pool or p.wrapper(pool+0x40,4)!=count or
                        p.read(pool+0x58,16)!=struct.pack('<QQ',head,tail) or any(p.read(node,0x38)!=raw for node,raw in nodes)):
                    raise Changed('Monster list changed during observation')
                if len({m['instance'] for m in mobs})!=len(mobs):raise Changed('Duplicate monster instance identity')
                return dict(observed_at=time.monotonic(),mobs=mobs)
            except InterruptedError:raise
            except (OSError,ValueError,UnicodeError):
                if attempt==2:raise Changed('Coherent monster pool unavailable after three attempts')
                time.sleep(.01)
