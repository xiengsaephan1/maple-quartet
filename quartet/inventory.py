"""Character-owned inventory and equipped slots; fresh roots, checksum readback."""
import struct
import time
from .memory import Changed

CATEGORIES={1:'equip',2:'use',3:'setup',4:'etc',5:'cash'}
TYPES={0x31026d0:'equip',0x3102a80:'bundle',0x3102e08:'pet'}


class Inventory:
    def __init__(self,client):
        self.client=client

    def item(self,obj,category=None):
        p=self.client.process
        table=p.qword(obj)
        kind=TYPES.get(table-p.base)
        if kind is None:
            raise Changed('Unknown item type; inventory unavailable')
        identifier=p.wrapper(obj+0x20,4)
        if not 1000000<=identifier<6000000 or category is not None and identifier//1000000!=category:
            raise Changed('Item identifier/category mismatch')
        if category==1 and kind!='equip' or category not in (None,1) and kind=='equip':
            raise Changed('Equipment type/category mismatch')
        count=p.short(obj+0x4d) if kind=='bundle' else 1
        if not 1<=count<=65535:
            raise Changed('Invalid item quantity')
        if p.qword(obj)!=table or p.wrapper(obj+0x20,4)!=identifier:
            raise Changed('Item changed during read')
        return dict(item_id=identifier,quantity=count,kind=kind)

    def _once(self):
        p=self.client.process
        roots=self.client.roots();stats=roots[2]
        identity=self.client.read().identity
        categories={};guards=[]
        arrays=p.read(stats+0x5ea,48)
        for category,name in CATEGORIES.items():
            array=struct.unpack_from('<Q',arrays,category*8)[0]
            capacity=p.qword(array-8)
            if not 1<=capacity<=257:
                raise Changed('Unexpected inventory capacity')
            raw=p.read(array,capacity*16)
            if struct.unpack_from('<Q',raw,8)[0]:
                raise Changed('Reserved inventory slot occupied')
            items=[]
            for slot in range(1,capacity):
                obj=struct.unpack_from('<Q',raw,slot*16+8)[0]
                if obj:
                    items.append(dict(slot=slot,**self.item(obj,category)))
            guards.append((array-8,p.read(array-8,8)))
            guards.append((array,raw))
            categories[name]=dict(capacity=capacity-1,slots=items)
        equipped={}
        for name,offset in [('normal',0x1c2),('cosmetic',0x3c2)]:
            raw=p.read(stats+offset,32*16)
            slots=[]
            for slot in range(1,32):
                obj=struct.unpack_from('<Q',raw,slot*16+8)[0]
                if obj:
                    slots.append(dict(slot=slot,**self.item(obj,1)))
            equipped[name]=slots
            guards.append((stats+offset,raw))
        if self.client.roots()!=roots or p.read(stats+0x5ea,48)!=arrays or self.client.read().identity!=identity:
            raise Changed('Character changed while reading inventory')
        for address,raw in guards:
            if p.read(address,len(raw))!=raw:
                raise Changed('Inventory slots changed during read')
        return dict(identity=identity,categories=categories,equipped=equipped)

    def read(self,attempts=3):
        error=None
        for attempt in range(attempts):
            try:
                first=self._once();second=self._once()
                if first!=second:
                    raise Changed('Inventory snapshots disagree')
                return second
            except (OSError,ValueError,struct.error) as caught:
                error=caught
                if attempt+1<attempts:
                    time.sleep(.015)
        raise Changed('No coherent inventory observation: '+str(error)) from error


def totals(inventory):
    result={}
    for category in inventory['categories'].values():
        for item in category['slots']:
            result[item['item_id']]=result.get(item['item_id'],0)+item['quantity']
    return result
