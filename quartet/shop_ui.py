"""Verified standard shop controls for the tested 1366x768 client layout.

Coordinates choose candidates; typed tab/row/price/quantity readbacks authorize
each subsequent operation. Other layouts remain unsupported until calibrated.
"""
import time
from .memory import Changed,ScanPending
from .shop import QuantityAbsent


class ShopUI:
    def __init__(self,shop,inputs,check=lambda:None):
        self.shop,self.inputs,self.check=shop,inputs,check
        self.npc=None
        self.last_row_click=-1e9

    def guard(self):
        self.check()
        if self.inputs.viewport()!=(1366,768):
            raise Changed('Shop layout requires the tested 1366x768 game viewport')
        state=self.shop.read()
        if not state:
            raise Changed('Shop closed during transaction')
        if self.npc is not None and state['npc']!=self.npc:
            raise Changed('Merchant changed during transaction')
        p=self.shop.client.process;obj=state['object']
        if (p.wrapper(obj+0x80,4),p.wrapper(obj+0x98,4))!=(465,379):
            raise Changed('Shop dimensions differ from the verified layout')
        return state

    def wait(self,predicate,seconds=3):
        until=time.monotonic()+seconds
        while time.monotonic()<until:
            state=self.guard()
            if predicate(state):
                return state
            time.sleep(.04)
        raise Changed('Shop input result did not verify')

    def select_all(self):
        state=self.guard();self.npc=state['npc']
        self.inputs.click(488,300)
        return self.wait(lambda s:s['buy_tab']==0)

    def all_tab_verified(self):
        return self.guard()['buy_tab']==0

    def select(self,kind,item,slot=None):
        state=self.guard()
        if state['buy_tab']!=0:
            raise Changed('All tab is not selected')
        if kind=='buy':
            key,top_key,selected='buy','top','selected'
        elif kind=='sell':
            category=item//1000000
            if category not in (1,2,3,4):
                raise Changed('This shop does not expose that inventory category')
            self.inputs.click({1:710,2:754,3:800,4:844}[category],300)
            state=self.wait(lambda s:s['sell_tab']==category-1)
            key,top_key,selected='sell','sell_top','sell_selected'
        else:
            raise ValueError('Unsupported trade kind')
        rows=[r for r in state[key] if r['item_id']==item]
        if not rows:
            raise Changed('Requested item is not in the verified shop list')
        # For a sale the orchestration layer selects stacks in displayed order.
        row=rows[0] if slot is None else next((r for r in rows if r['index']==slot),None)
        if row is None:
            raise Changed('Requested sale row disappeared')
        index=row['index'];previous=None;stalled=0
        for _ in range(80):
            state=self.guard();top=state[top_key]
            if 0<=index-top<6:
                break
            if previous==top:
                stalled+=1
                if stalled>=3:
                    raise Changed('Shop scrolling made no progress')
            else:
                stalled=0
            previous=top
            self.inputs.click(672 if kind=='buy' else 901,550 if index>=top+6 else 330)
            time.sleep(.08)
        else:
            raise Changed('Shop scrolling limit reached')
        if state[selected]!=index:
            # Repeated selection clicks must not accidentally become a double
            # click that starts a one-item trade before it has been journaled.
            while time.monotonic()-self.last_row_click<.6:
                self.guard();time.sleep(.03)
            self.inputs.click(600 if kind=='buy' else 830,344+40*(index-top))
            self.last_row_click=time.monotonic()
        state=self.wait(lambda s:s[selected]==index)
        if state[key][index]['item_id']!=item:
            raise Changed('Selected row readback is the wrong item')
        return state

    def request_trade(self,kind):
        self.guard()
        # Caller must journal before this input: one-item stacks may transact
        # immediately, without opening a quantity prompt.
        self.inputs.click(636 if kind=='buy' else 871,236)

    def quantity_readback(self):
        self.guard()
        return self.shop.quantity(seconds=.2,check=self.check)['quantity']

    def set_quantity(self,quantity):
        if type(quantity) is not int or not 1<=quantity<=10000:
            raise ValueError('Invalid quantity')
        self.quantity_readback()
        self.inputs.tap('End')
        for _ in range(12):
            self.check();self.inputs.tap('BackSpace',.012)
        for digit in str(quantity):
            self.check();self.inputs.tap(digit,.025)
        until=time.monotonic()+2
        while time.monotonic()<until:
            if self.quantity_readback()==quantity:
                return
            time.sleep(.04)
        raise Changed('Quantity readback differs; no confirmation sent')

    def confirm(self):
        self.quantity_readback()
        self.inputs.tap('Return',.04)
