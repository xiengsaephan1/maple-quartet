"""Current-build shop/quantity observations and journaled transaction execution."""
import struct
import time
import uuid
from .memory import Changed,Scanner,ScanPending
from .inventory import totals
from .windows import Windows

SHOP_TYPES=(0x32a27e0,0x32a2978,0x32a2a50)
QUANTITY_TYPES=(0x330b420,0x330b570,0x330b648)


class QuantityAbsent(Changed):
    pass


class Shop:
    def __init__(self,client):
        self.client=client
        self.windows=Windows(client)
        p=client.process
        self.quantity_object=None
        self.quantity_scanner=Scanner(p,struct.pack('<Q',p.base+QUANTITY_TYPES[0]),self.decode_quantity)

    def typed(self,obj,tables):
        p=self.client.process
        return obj>=65536 and all(p.qword(obj+off)==p.base+table for off,table in zip((0,8,24),tables))

    def array(self,obj,offset):
        p=self.client.process
        pointer=p.qword(obj+offset);count=p.qword(pointer-8)
        if not 0<=count<=512:
            raise Changed('Invalid shop row count')
        raw=p.read(pointer,count*0x130) if count else b''
        rows=[dict(index=i,item_id=struct.unpack_from('<I',raw,i*0x130+8)[0],quantity=struct.unpack_from('<I',raw,i*0x130+12)[0],
                   price=struct.unpack_from('<I',raw,i*0x130+0x38)[0],limit=struct.unpack_from('<I',raw,i*0x130+0x10c)[0],slot=struct.unpack_from('<I',raw,i*0x130+0x128)[0]) for i in range(count)]
        if any(not 1000000<=row['item_id']<6000000 or row['quantity']>1000000 for row in rows):
            raise Changed('Invalid shop row')
        if p.qword(obj+offset)!=pointer or p.qword(pointer-8)!=count or count and p.read(pointer,len(raw))!=raw:
            raise Changed('Shop rows changed during observation')
        return rows

    def read(self):
        p=self.client.process
        roots=self.client.roots()
        obj=p.qword(p.base+0x38f6c48)
        if not obj:
            return None
        if not self.typed(obj,SHOP_TYPES):
            raise Changed('Unknown shop root type')
        if not p.qword(obj+0x40):
            return None
        npc=p.u32(obj+0x314)
        buy,sell=self.array(obj,0x340),self.array(obj,0x360)
        selected,top,price,sell_selected=[struct.unpack('<i',p.read(obj+off,4))[0] for off in (0x4a0,0x4bc,0x4e0,0x4a8)]
        if not -1<=selected<=512 or not 0<=top<=512 or not -1<=sell_selected<=512:
            raise Changed('Shop selection inconsistent')
        # Selling the last displayed stack leaves the client's selection at the
        # now-removed row index. This is an unselected state, not a new row.
        raw_selected,raw_sell_selected=selected,sell_selected
        if selected>=len(buy):selected=-1
        if sell_selected>=len(sell):sell_selected=-1
        if self.client.roots()!=roots or p.qword(p.base+0x38f6c48)!=obj or not self.typed(obj,SHOP_TYPES):
            raise Changed('Shop or character changed during read')
        tab_values=[]
        for offset,maximum in ((0x2d0,2),(0x2e0,4)):
            control=p.qword(obj+offset)
            if p.qword(control)!=p.base+0x3255960:
                raise Changed('Shop tab type changed')
            current,count=p.u32(control+0x90),p.u32(control+0x9c)
            if not 0<=current<count<=maximum:
                raise Changed('Shop tab state inconsistent')
            tab_values.append(current)
        scrollbar=p.qword(obj+0x308)
        sell_top=p.u32(scrollbar+0x80)
        if tab_values[0]!=0:
            # Buy Back has a different catalog. Never interpret the retained
            # All-tab row index as a verified purchase quote in this tab.
            selected=-1
        quoted_price=buy[selected]['price'] if selected>=0 else None
        sell_price=sell[sell_selected]['price'] if sell_selected>=0 else None
        return dict(object=obj,npc=npc,buy=buy,sell=sell,selected=selected,top=top,price=quoted_price,unverified_legacy_value=price,sell_price=sell_price,sell_selected=sell_selected,
                    buy_tab=tab_values[0],sell_tab=tab_values[1],sell_top=sell_top,
                    raw_selected=raw_selected,raw_sell_selected=raw_sell_selected)

    def decode_quantity(self,obj):
        p=self.client.process
        if not self.typed(obj,QUANTITY_TYPES) or p.read(obj+0x230,8)!=b'\0'*8 or not p.qword(obj+0x40):
            raise QuantityAbsent('Quantity window is not active')
        if (p.wrapper(obj+0x80,4),p.wrapper(obj+0x98,4))!=(266,119):
            raise Changed('Different input window is active')
        edit=p.qword(obj+0x130)
        if p.qword(edit)!=p.base+0x3252678:
            raise Changed('Unknown quantity edit control')
        text=p.qword(edit+0xc0)
        raw=p.read(text,12).split(b'\0',1)[0]
        if not raw.isdigit() or len(raw)>6:
            raise Changed('Invalid quantity text')
        if p.qword(obj+0x130)!=edit or p.qword(edit+0xc0)!=text or p.read(text,len(raw)+1)!=raw+b'\0':
            raise Changed('Quantity changed during read')
        return dict(object=obj,quantity=int(raw))

    def quantity(self,seconds=.2,check=lambda:None):
        check()
        state=self.windows.read()
        if not state.modal:
            raise QuantityAbsent('No modal quantity window is active')
        shop=self.read()
        if not shop:
            raise Changed('Quantity window has no active shop parent')
        p=self.client.process
        if p.qword(shop['object']+0x248)!=state.modal:
            raise Changed('Active modal is not owned by the intended shop')
        edit=p.qword(state.modal+0x130)
        self.windows.require_modal(state.modal,edit)
        result=self.decode_quantity(state.modal)
        self.windows.require_modal(state.modal,edit)
        self.quantity_object=state.modal
        return result


def npc_screen(npc,map_data,character,viewport):
    width,height=viewport;scene_height=height-88
    bounds=map_data['bounds']
    def camera(value,low,high,size):
        if high-low<=size:
            return (low+high-size)/2
        return min(max(value-size/2,low),high-size)
    x=npc['x']-camera(character.x,bounds['VRLeft'],bounds['VRRight'],width)
    y=npc['y']-camera(character.y,bounds['VRTop'],bounds['VRBottom'],scene_height)-18
    if not 10<x<width-10 or not 10<y<scene_height-10:
        raise Changed('NPC is outside the verified viewport')
    return round(x),round(y)


def open_shop(client,world,navigator,inputs,shop,npc_id,check=lambda:None):
    initial=world.identify(client);mid=initial['map_id'];m=world.maps[mid]
    matches=[s for s in m['spawns'] if s['kind']=='npc' and s['id']==npc_id]
    if len(matches)!=1:
        raise Changed('Expected one matching merchant in this map')
    npc=matches[0]
    candidates=[]
    from .world import height
    for floor in m['floors']:
        y=height(floor,npc['x'])
        if y is not None and abs(y-npc['y'])<=120:
            try:
                path=world.transit(mid,(initial['character'].x,initial['character'].y),(npc['x'],y),navigator.model)
                candidates.append((len(path),(npc['x'],y)))
            except ValueError:
                pass
    if not candidates:
        raise Changed('No reachable merchant interaction area')
    for _,target in sorted(candidates):
        navigator.go(mid,target)
        for offset in (0,12,-12):
            check()
            current=world.identify(client)
            if current['map_id']!=mid:
                raise Changed('Map changed before NPC interaction')
            existing=shop.read()
            if existing:
                if existing['npc']!=npc_id:
                    raise Changed('Unexpected merchant opened; no transaction sent')
                return existing
            x,y=npc_screen(npc,m,current['character'],inputs.viewport())
            inputs.click(x,y+offset)
            time.sleep(.12);check();inputs.click(x,y+offset)
            until=time.monotonic()+2
            while time.monotonic()<until:
                check()
                observed=shop.read()
                if observed:
                    if observed['npc']!=npc_id:
                        raise Changed('Wrong merchant readback; no transaction sent')
                    return observed
                time.sleep(.05)
    raise Changed('Merchant opening could not be verified after bounded approaches')


class Transactions:
    """UI adapter must verify All tab, exact row, price, and quantity itself.

    It provides select_all(), select(kind,item,slot), set_quantity(n), confirm().
    Unknown UI states cannot authorize an irreversible confirmation.
    """
    def __init__(self,client,inventory,shop,ui,store,check=lambda:None):
        self.client,self.inventory,self.shop,self.ui,self.store,self.check=client,inventory,shop,ui,store,check

    def observation(self,item):
        for _ in range(3):
            state=self.client.read();inventory=self.inventory.read();after=self.client.read()
            if state.identity!=inventory['identity'] or state.identity!=after.identity:
                raise Changed('Transaction character mismatch')
            if state.mesos==after.mesos:
                return dict(item=item,quantity=totals(inventory).get(item,0),mesos=after.mesos)
            time.sleep(.02)
        raise Changed('Inventory and money did not form a coherent transaction observation')

    def resume_pending(self,seconds=12):
        identity=self.client.read().identity
        for action in self.store.pending(identity):
            data=action['metadata'];request=action['id'];item=data.get('item')
            if action['kind'] not in ('buy','sell') or type(item) is not int:
                raise Changed('Pending action requires its own observed-state reconciliation')
            if action['phase']=='prepared':
                # Dispatch was never committed, so no trade request was sent.
                self.store.cancel_prepared(request)
                continue
            until=time.monotonic()+seconds;confirmed=self.store.step_attempted(request,'quantity_confirmation')
            while time.monotonic()<until:
                self.check();observed=self.observation(item)
                if self.store.reconcile(request,observed):
                    break
                if observed!=action['before']:
                    # Item and money updates can arrive in separate UI ticks.
                    # Observe settlement without authorizing another input.
                    time.sleep(.05);continue
                if not confirmed:
                    state=self.shop.read()
                    if state and state['npc']==data['npc']:
                        key,selected=('buy','selected') if action['kind']=='buy' else ('sell','sell_selected')
                        index=state[selected]
                        if 0<=index<len(state[key]) and state[key][index]['item_id']==item:
                            if state[key][index].get('price',state.get('price'))!=data['unit_price']:
                                raise Changed('Pending trade quote changed; no confirmation sent')
                            try:
                                self.ui.quantity_readback()
                            except (QuantityAbsent,ScanPending):
                                time.sleep(.05);continue
                            self.ui.npc=data['npc']
                            self.ui.set_quantity(data['quantity'])
                            if self.observation(item)!=action['before'] or self.ui.quantity_readback()!=data['quantity']:
                                raise Changed('Pending trade changed before its distinct confirmation step')
                            self.store.dispatch_step(request,'quantity_confirmation',self.ui.confirm)
                            confirmed=True
                time.sleep(.05)
            else:
                raise Changed('Trade '+request+' remains uncertain after readback recovery; no request/confirmation repeated')

    def perform(self,kind,item,quantity,unit_price,npc,limit,reserve=0,slot=None):
        if kind not in ('buy','sell','recharge') or not 1<=quantity<=limit or unit_price<0:
            raise ValueError('Invalid transaction')
        if item==2010005 and quantity>100:
            raise ValueError('Lemon purchase limit is 100')
        if self.store.pending(self.client.read().identity):
            raise Changed('Reconcile the pending character action before any new shop operation')
        self.check()
        self.ui.select_all()
        self.ui.select(kind,item,slot)
        shop=self.shop.read()
        before=self.observation(item)
        if not shop or shop['npc']!=npc or not self.ui.all_tab_verified():
            raise Changed('Shop/tab not verified')
        rows=shop['buy'] if kind=='buy' else shop['sell']
        selected=shop['selected'] if kind=='buy' else shop['sell_selected']
        if not 0<=selected<len(rows) or rows[selected]['item_id']!=item or rows[selected].get('price',shop['price'])!=unit_price:
            raise Changed('Selected item/price mismatch')
        if kind=='buy' and 'limit' in rows[selected] and not 1<=quantity<=rows[selected]['limit']:
            raise Changed('Quantity exceeds the observed per-transaction item limit')
        if kind=='buy':
            cost=quantity*unit_price
            if before['mesos']-cost<reserve:
                raise Changed('Purchase would consume reserved fare')
            expected=dict(item=item,quantity=before['quantity']+quantity,mesos=before['mesos']-cost)
        elif kind=='sell':
            if before['quantity']<quantity or rows[selected]['quantity']<quantity:
                raise Changed('Selected sale stack has insufficient quantity')
            expected=dict(item=item,quantity=before['quantity']-quantity,mesos=before['mesos']+quantity*unit_price)
        else:
            raise ValueError('Recharge requires a distinct observed ammunition-capacity result')
        identity=self.client.read().identity
        request=uuid.uuid4().hex
        self.store.prepare(request,identity,kind,before,expected,metadata=dict(item=item,quantity=quantity,unit_price=unit_price,npc=npc,limit=limit,reserve=reserve,slot=slot))
        if self.observation(item)!=before:
            raise Changed('Transaction changed after preparation')
        self.check()
        # The first request is journaled too: a one-item sale can complete here,
        # before any quantity prompt appears. Never request it a second time.
        self.store.dispatch(request,lambda:self.ui.request_trade(kind))
        until=time.monotonic()+8
        dialog_open=False
        while time.monotonic()<until:
            self.check()
            after=self.observation(item)
            if self.store.reconcile(request,after):
                return after
            if after!=before:
                time.sleep(.05);continue
            try:
                self.ui.quantity_readback();dialog_open=True;break
            except (QuantityAbsent,ScanPending):
                time.sleep(.05)
        if not dialog_open:
            raise Changed('Trade request result uncertain; no request repeated')
        self.ui.set_quantity(quantity)
        if self.observation(item)!=before or self.ui.quantity_readback()!=quantity:
            raise Changed('Quantity or inventory changed before trade confirmation')
        state=self.shop.read()
        selected=state['selected'] if kind=='buy' else state['sell_selected']
        rows=state['buy'] if kind=='buy' else state['sell']
        if (state['npc']!=npc or not 0<=selected<len(rows) or rows[selected]['item_id']!=item or
                rows[selected].get('price',state['price'])!=unit_price):
            raise Changed('Selected trade changed before confirmation')
        self.check()
        self.store.dispatch_step(request,'quantity_confirmation',self.ui.confirm)
        until=time.monotonic()+8
        while time.monotonic()<until:
            self.check()
            try:
                after=self.observation(item)
            except (OSError,ValueError):
                time.sleep(.05);continue
            if self.store.reconcile(request,after):
                return after
            time.sleep(.05)
        raise Changed('Transaction result uncertain; journal blocks duplicate confirmation')
