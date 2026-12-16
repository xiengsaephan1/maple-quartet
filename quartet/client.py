"""Current-build read-only observations. Coverage is reported field by field.

The stats fields added here were checksum-discovered and cross-checked against
the current client's character window. Unvalidated action capabilities remain
separate from observation coverage.
"""
from dataclasses import dataclass, asdict
import re
import struct
import time
from .memory import Process, Changed

SHA256='0ed9420ee4a7722763ebbc5d97de1ad54b47a18efaea9e984a1557bce923aefb'
ROOT=0x38f6c40
CONTEXT=0x38f6bc8
LOCAL_TYPES=(53495928,53496352,53496464)
JOBS={0:'Beginner',100:'Warrior',110:'Fighter',200:'Magician',210:'Fire/Poison Wizard',300:'Archer',310:'Hunter',320:'Crossbowman',400:'Thief',410:'Assassin'}
INTEGER_FIELDS={'level':0x27,'hp':0x5b,'base_max_hp':0x67,'mp':0x73,'base_max_mp':0x7f}
SHORT_FIELDS={'job':0x33,'str':0x3b,'dex':0x43,'int':0x4b,'luk':0x53,'ap':0x8b,'sp':0x93}


@dataclass(frozen=True)
class Character:
    character_id: int
    name: str
    level: int
    job: int
    exp: int
    mesos: int
    hp: int
    max_hp: int
    mp: int
    max_mp: int
    ap: int
    sp: int
    strength: int
    dexterity: int
    intelligence: int
    luck: int
    channel: int
    x: float
    y: float
    foothold: int
    epoch: tuple

    @property
    def identity(self):
        return str(self.character_id)+':'+self.name.casefold()


class Client:
    def __init__(self,process=None):
        self.process=process or Process()
        try:
            if self.process.fingerprint['sha256']!=SHA256:
                raise Changed('Unsupported client executable; no inputs enabled')
            self.process.verify_code(0xcffb30,bytes.fromhex('488b059170bf02c3'))
            self.process.verify_code(0x2b2bde0,bytes.fromhex('8b81c0210000c3'))
        except BaseException:
            if process is None:
                self.process.close()
            raise

    def roots(self):
        p=self.process;p.guard()
        actor=p.qword(p.base+ROOT)
        context=p.qword(p.base+CONTEXT)
        stats=p.qword(context+0x22b8)
        effective=p.qword(context+0x2310)
        if min(actor,context,stats,effective)<65536:
            raise Changed('Character is loading or unavailable')
        return actor,context,stats,effective

    def _once(self):
        p=self.process;b=p.base
        actor,context,stats,effective=self.roots()
        raw=p.read(actor,0x600)
        if struct.unpack_from('<QQQ',raw)!=tuple(b+v for v in LOCAL_TYPES) or struct.unpack_from('<Q',raw,0x130)[0]!=b+51353544:
            raise Changed('Local character type mismatch')
        ids=[struct.unpack_from('<I',raw,o)[0] for o in (0x387,0x5ef)]
        names=[raw[o:o+13].split(b'\0',1)[0] for o in (0x38b,0x5f3)]
        if ids[0]!=ids[1] or not ids[0] or names[0]!=names[1] or not re.fullmatch(rb'[A-Za-z0-9_]{1,12}',names[0]):
            raise Changed('Character identity copies disagree')
        values={k:p.integer(stats+v) for k,v in INTEGER_FIELDS.items()}
        values.update({k:p.short(stats+v) for k,v in SHORT_FIELDS.items()})
        exp,mesos=p.long(stats+0x9b),p.long(stats+0xbf)
        maximum_hp,maximum_mp=p.integer(effective+0x60),p.integer(effective+0x78)
        if not (1<=values['level']<=250 and values['job']<=10000 and 0<=exp<2**53 and 0<=mesos<2**53 and
                0<=values['hp']<=maximum_hp<=1000000 and 0<=values['mp']<=maximum_mp<=1000000):
            raise Changed('Character stats outside validated ranges')
        channel=p.u32(context+0x21c0)
        channels=p.qword(context+0x2ce8)
        count=p.u32(channels-8)
        if p.qword(context)!=b+0x3314d90 or not 0<=channel<count<=100:
            raise Changed('Channel context inconsistent')
        body=p.qword(actor+15216)
        user=p.qword(body+0xc0)
        physical_id=p.u32(actor+4564)
        if not physical_id or p.u32(user)!=physical_id:
            raise Changed('Physics-body identity mismatch')
        vector=p.qword(actor+0x12b8)
        controller=vector-0x20
        x,y=p.wrapper(controller+0x170,8),p.wrapper(controller+0x188,8)
        foothold=p.long(controller+0x2b0)
        plain_foothold=p.qword(controller+0x2c8)
        if max(abs(x),abs(y))>100000:
            raise Changed('Position observation outside supported range')
        # Position remains checksum-validated in the air. Do not assert a
        # supporting surface while the two foothold fields disagree.
        if foothold!=plain_foothold:
            foothold=0
        if foothold:
            x1,y1,x2,y2=struct.unpack('<4i',p.read(foothold,16))
            if x1==x2 or not min(x1,x2)-3<=x<=max(x1,x2)+3:
                foothold=0
            elif abs(y-(y1+(x-x1)*(y2-y1)/(x2-x1)))>5:
                foothold=0
        identity_spans=((0,24),(0x130,8),(0x387,17),(0x5ef,17))
        if (self.roots()!=(actor,context,stats,effective) or any(p.read(actor+off,size)!=raw[off:off+size] for off,size in identity_spans) or
                p.qword(actor+0x12b8)!=vector or p.qword(actor+15216)!=body or p.u32(user)!=physical_id or
                p.u32(context+0x21c0)!=channel or p.qword(context+0x2ce8)!=channels):
            raise Changed('Character transitioned during observation')
        return Character(ids[0],names[0].decode('ascii'),values['level'],values['job'],exp,mesos,
                         values['hp'],maximum_hp,values['mp'],maximum_mp,values['ap'],values['sp'],
                         values['str'],values['dex'],values['int'],values['luk'],channel+1,x,y,foothold,
                         (p.pid,p.started,actor,stats))

    def read(self,attempts=3):
        last=None
        for attempt in range(attempts):
            try:
                first=self._once();second=self._once()
                # Position can move between independently coherent observations.
                if (first.identity,first.epoch,first.level,first.job,first.exp,first.mesos,first.ap,first.sp,first.channel)!=(second.identity,second.epoch,second.level,second.job,second.exp,second.mesos,second.ap,second.sp,second.channel):
                    raise Changed('Progression observation changed during read')
                return second
            except (OSError,ValueError,struct.error) as error:
                last=error
                if attempt+1<attempts:
                    time.sleep(.015)
        raise Changed('No coherent character observation: '+str(last)) from last

    def coverage(self):
        return {'identity':True,'level':True,'job':True,'hp_mp':True,'ap_sp':True,'exp':True,
                'mesos':True,'channel':True,'position':True,
                'map':False,'inventory':False,'equipment':False,'menus':False,'ld':False,'live_leveling':False}

    def close(self):
        self.process.close()
