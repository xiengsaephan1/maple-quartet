"""Party-chat transport and automatic four-controller discovery.

The game server supplies the Party channel and sender name. A controller only
joins after Go and a fresh chat baseline. Four fresh run nonces establish a new
session; historical chat cannot establish membership. No GitHub live database
or relay setup is needed for this mode.
"""
import base64
from dataclasses import dataclass
import hashlib
import json
import re
import secrets
import struct
import time
import zlib
from .memory import Changed

FRAME=re.compile(r'!MQ2 ([a-f0-9]{12}) (\d)/(\d) ([A-Za-z0-9_-]+)\Z')
LINE=re.compile(r'([A-Za-z0-9_]{1,12}) : (.{1,220})',re.DOTALL)
PATHS={'assassin','hunter','crossbowman','fire_poison'}


def frames(body,token=None):
    packed=base64.urlsafe_b64encode(zlib.compress(json.dumps(body,sort_keys=True,separators=(',',':'),allow_nan=False).encode())).decode().rstrip('=')
    # The live chat edit truncated the former 150-character payload. Keep the
    # entire /p command below 70 characters, including its routing prefix.
    fragments=[packed[i:i+40] for i in range(0,len(packed),40)]
    if not 1<=len(fragments)<=8:
        raise ValueError('Party protocol packet exceeds message bound')
    token=token or secrets.token_hex(6)
    if not re.fullmatch('[a-f0-9]{12}',token):
        raise ValueError('Invalid frame token')
    return [f'!MQ2 {token} {i+1}/{len(fragments)} {part}' for i,part in enumerate(fragments)]


class Assembler:
    def __init__(self):
        self.pending={};self.completed={}

    def receive(self,sender,text,now=None):
        now=time.monotonic() if now is None else now
        self.pending={k:v for k,v in self.pending.items() if now-v['at']<30}
        self.completed={k:v for k,v in self.completed.items() if now-v<60}
        match=FRAME.fullmatch(text)
        if not match:
            return None
        token,index,count,part=match.groups();index,count=int(index),int(count)
        if not 1<=index<=count<=8:
            raise ValueError('Invalid frame indices')
        key=(sender.casefold(),token)
        if key in self.completed:
            return None
        record=self.pending.setdefault(key,dict(at=now,count=count,parts={}))
        if record['count']!=count or index in record['parts'] and record['parts'][index]!=part:
            del self.pending[key]
            raise ValueError('Conflicting Party fragments')
        record['parts'][index]=part
        if len(record['parts'])!=count:
            return None
        packed=''.join(record['parts'][i] for i in range(1,count+1))
        raw=base64.urlsafe_b64decode(packed+'='*((-len(packed))%4))
        decoder=zlib.decompressobj();decoded=decoder.decompress(raw,16385)
        if len(decoded)>16384 or decoder.unconsumed_tail or not decoder.eof or decoder.unused_data:
            raise ValueError('Invalid compressed Party packet')
        body=json.loads(decoded)
        if not isinstance(body,dict):
            raise ValueError('Invalid Party packet body')
        self.completed[key]=now;del self.pending[key]
        return body


class Chat:
    def __init__(self,client):
        self.client=client;self.watermark=None;self.root=None
        p=client.process
        p.verify_code(0x14cc434,bytes.fromhex('488b1d3dcf4402'))

    def decode(self,obj):
        p=self.client.process
        raw=p.read(obj,0x38)
        if struct.unpack_from('<Q',raw)[0]!=p.base+0x324ee90:
            raise Changed('Chat object type changed')
        seq=struct.unpack_from('<I',raw,0x20)[0];channel=struct.unpack_from('<I',raw,0x30)[0];text_pointer=struct.unpack_from('<Q',raw,0x28)[0]
        if not 0<=seq<=10000000 or not 0<=channel<=64:
            raise Changed('Invalid chat metadata')
        data=p.read(text_pointer,512)
        end=next((i for i in range(0,len(data)-1,2) if data[i:i+2]==b'\0\0'),None)
        if end is None:
            raise Changed('Unterminated chat text')
        text=data[:end].decode('utf-16-le')
        if not 0<len(text)<=240 or p.read(obj,0x38)!=raw or p.read(text_pointer,end+2)!=data[:end+2]:
            raise Changed('Chat changed during observation')
        return dict(sequence=seq,channel=channel,text=text)

    def snapshot(self):
        """Bounded direct read of the current-build Party message vector.

        The manager increments its global sequence before constructing a record.
        Read the counter and vector header again after all records; a concurrent
        append/trim is retried rather than accepting a partial message batch.
        """
        p=self.client.process
        for attempt in range(3):
            try:
                roots=self.client.roots()
                root=p.qword(p.base+0x3919378)
                if root<65536 or p.qword(root)!=p.base+0x324ee88:
                    raise Changed('Chat manager unavailable or unsupported')
                counter=p.u32(root+0x18)
                header=p.read(root+0x20+24*2,24)
                start,end,capacity=struct.unpack('<QQQ',header)
                if start==end==capacity==0:
                    pointers=b''
                elif start<65536 or not start<=end<=capacity or (end-start)%16 or (end-start)//16>500:
                    raise Changed('Invalid Party message vector')
                else:
                    pointers=p.read(start,end-start) if end>start else b''
                events={}
                for at in range(0,len(pointers),16):
                    record=self.decode(struct.unpack_from('<Q',pointers,at+8)[0])
                    if record['channel']!=2 or record['sequence']>=counter:
                        raise Changed('Party vector contains inconsistent metadata')
                    old=events.get(record['sequence'])
                    if old and old!=record:
                        raise Changed('Conflicting Party sequence')
                    events[record['sequence']]=record
                if (p.qword(p.base+0x3919378)!=root or p.u32(root+0x18)!=counter or
                        p.read(root+0x20+24*2,24)!=header or self.client.roots()!=roots or
                        pointers and p.read(start,len(pointers))!=pointers):
                    raise Changed('Chat changed during observation')
                return root,counter,events
            except (OSError,ValueError,UnicodeError):
                if attempt==2:
                    raise Changed('Coherent Party observation unavailable after three attempts')

    def poll(self,seconds=.2):
        root,counter,events=self.snapshot()
        if self.watermark is None:
            self.root=root;self.watermark=counter-1
            return []
        if root!=self.root or counter-1<self.watermark:
            raise Changed('Chat sequence reset; establish a fresh session')
        result=[]
        for seq,record in sorted(events.items()):
            if seq<=self.watermark:
                continue
            self.watermark=seq
            match=LINE.fullmatch(record['text'])
            if match:
                result.append(dict(sequence=seq,sender=match[1],text=match[2]))
        self.watermark=max(self.watermark,counter-1)
        return result


@dataclass
class Peer:
    name: str
    character_id: int
    run: str
    path: str
    map_id: int
    channel: int
    level: int
    seen: float


class Lobby:
    def __init__(self,name,character_id,path,run=None):
        if path not in PATHS or not re.fullmatch('[A-Za-z0-9_]{1,12}',name) or type(character_id) is not int or character_id<1:
            raise ValueError('Verified character and configured class path required')
        self.name,self.character_id,self.path=name,character_id,path
        self.run=run or secrets.token_hex(6)
        self.peers={};self.retired={};self.session=None

    def hello(self,map_id,channel,level):
        return dict(op='hello',id=self.character_id,run=self.run,path=self.path,m=map_id,c=channel,l=level)

    def receive(self,sender,body,now=None):
        now=time.monotonic() if now is None else now
        if body.get('op')!='hello':
            return False
        if not re.fullmatch('[A-Za-z0-9_]{1,12}',sender):
            raise ValueError('Invalid server-supplied Party sender')
        name=sender.casefold()
        if (type(body.get('id')) is not int or body['id']<1 or body.get('path') not in PATHS or
                not re.fullmatch('[a-f0-9]{12}',body.get('run','')) or
                any(type(body.get(k)) is not int for k in ('m','c','l')) or not 1<=body['c']<=100 or not 1<=body['l']<=250):
            raise ValueError('Invalid member declaration')
        if name==self.name.casefold() and (body['id'],body['run'],body['path'])!=(self.character_id,self.run,self.path):
            raise ValueError('Local identity/run/configuration mismatch')
        if body['run'] in self.retired.get(name,set()):
            return False
        old=self.peers.get(name)
        if old and (old.character_id!=body['id'] or old.path!=body['path']):
            raise ValueError('A configured member changed identity/build')
        if any(peer.character_id==body['id'] and key!=name for key,peer in self.peers.items()):
            raise ValueError('Duplicate character identity')
        if old and old.run!=body['run']:
            self.retired.setdefault(name,set()).add(old.run)
            self.session=None
        if name not in self.peers and len(self.peers)>=4:
            raise ValueError('More than four controllers requested membership')
        self.peers[name]=Peer(sender,body['id'],body['run'],body['path'],body['m'],body['c'],body['l'],now)
        return True

    def establish(self,now=None):
        now=time.monotonic() if now is None else now
        if len(self.peers)!=4 or self.name.casefold() not in self.peers or any(now-p.seen>15 for p in self.peers.values()):
            raise Changed('Waiting for four fresh Party controller declarations')
        if len({(p.map_id,p.channel) for p in self.peers.values()})!=1:
            raise Changed('The four members are not on the same map/channel')
        if sorted(p.path for p in self.peers.values())!=sorted(PATHS):
            raise Changed('Team must contain Assassin, Hunter, Fire/Poison and Crossbowman builds')
        roster=sorted((p.character_id,p.name.casefold(),p.run,p.path) for p in self.peers.values())
        self.session=hashlib.sha256(json.dumps(roster,separators=(',',':')).encode()).hexdigest()[:16]
        return dict(session=self.session,coordinator=min(self.peers.values(),key=lambda p:p.character_id).name,members=[p.name for p in sorted(self.peers.values(),key=lambda p:p.character_id)])


class Reliable:
    """Retry the same packet/sequence until every intended member acknowledges."""
    def __init__(self,session,name,members):
        self.session,self.name,self.members=session,name.casefold(),{m.casefold() for m in members}
        self.sequence=0;self.received={};self.pending={}

    def request(self,operation,data,now=None):
        self.sequence+=1
        body=dict(s=self.session,q=self.sequence,op=operation,d=data)
        self.pending[self.sequence]=dict(body=body,acks={self.name},sent=-1e9,started=time.monotonic() if now is None else now)
        return body

    def receive(self,sender,body):
        sender=sender.casefold()
        if sender not in self.members or body.get('s')!=self.session:
            raise Changed('Unverified sender or stale session')
        if body.get('op')=='ack':
            sequence=body.get('q')
            if body.get('to')==self.name and sequence in self.pending:
                self.pending[sequence]['acks'].add(sender)
            return None,None
        sequence=body.get('q')
        if type(sequence) is not int or sequence<1:
            raise Changed('Invalid Party protocol sequence')
        ack=dict(s=self.session,op='ack',q=sequence,to=sender)
        digest=hashlib.sha256(json.dumps(body,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        previous=self.received.get(sender)
        if previous and sequence<=previous[0]:
            if sequence==previous[0] and previous[1]!=digest:
                raise Changed('Conflicting duplicate Party packet')
            return ack,None
        if sequence!=(previous[0]+1 if previous else 1):
            return None,None
        self.received[sender]=(sequence,digest)
        return ack,body

    def due(self,now=None):
        now=time.monotonic() if now is None else now
        output=[]
        for sequence,record in sorted(list(self.pending.items())):
            if record['acks']>=self.members:
                del self.pending[sequence];continue
            if now-record['started']>30:
                raise Changed('Unacknowledged member(s): '+', '.join(sorted(self.members-record['acks'])))
            if now-record['sent']>=3:
                output.append(record['body']);record['sent']=now
            break
        return output


def command(text):
    text=' '.join(text.casefold().split())
    simple={'hunting time':'train','stop hunting':'idle','go repot':'repot','restart controller':'restart','alarm test':'alarm'}
    if text in simple:
        return dict(kind=simple[text])
    match=re.fullmatch(r'go to ch ([1-9]\d?)',text)
    if match:
        return dict(kind='channel',channel=int(match[1]))
    if text.startswith('go to ') and len(text)>6:
        return dict(kind='travel',name=text[6:])
    return None
