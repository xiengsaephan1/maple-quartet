from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from quartet.shop import Transactions
from quartet.store import Store


class Model:
    def __init__(self,quantity=1,mesos=100):
        self.quantity,self.mesos=quantity,mesos

    def read(self):
        return SimpleNamespace(identity='character',mesos=self.mesos)


class Bag:
    def __init__(self,model):self.model=model
    def read(self):
        return dict(identity='character',categories={'etc':dict(slots=[dict(item_id=4000000,quantity=self.model.quantity)] if self.model.quantity else [])})


class ShopModel:
    def __init__(self,model):self.model=model
    def read(self):
        return dict(npc=21,buy=[dict(item_id=4000000,quantity=100)],sell=[dict(item_id=4000000,quantity=self.model.quantity)],selected=0,sell_selected=0,price=5)


class UI:
    def __init__(self,model,store,immediate=False,lose_result=False):
        self.model,self.store=model,store
        self.immediate,self.lose_result=immediate,lose_result
        self.requests=0;self.confirmations=0;self.number=1

    def select_all(self):pass
    def select(self,*args):pass
    def all_tab_verified(self):return True
    def quantity_readback(self):return self.number
    def set_quantity(self,number):self.number=number

    def request_trade(self,kind):
        pending=self.store.pending('character')
        assert len(pending)==1 and pending[0]['phase']=='uncertain'
        self.requests+=1
        if self.immediate:
            self.model.quantity-=1;self.model.mesos+=5
            if self.lose_result:raise OSError('Request reached game; result lost')

    def confirm(self):
        pending=self.store.pending('character')
        assert self.store.step_attempted(pending[0]['id'],'quantity_confirmation')
        self.confirmations+=1
        self.model.quantity-=self.number;self.model.mesos+=self.number*5
        if self.lose_result:raise OSError('Confirmation reached game; result lost')


class TransactionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name)/'state.sqlite'
        self.store=Store(self.path)

    def tearDown(self):
        self.store.close();self.temp.cleanup()

    def engine(self,model,ui):
        return Transactions(model,Bag(model),ShopModel(model),ui,self.store)

    def test_one_item_sale_can_complete_without_quantity_confirmation(self):
        model=Model();ui=UI(model,self.store,immediate=True)
        result=self.engine(model,ui).perform('sell',4000000,1,5,21,100)
        self.assertEqual(result,dict(item=4000000,quantity=0,mesos=105))
        self.assertEqual((ui.requests,ui.confirmations),(1,0))
        self.assertEqual(self.store.pending('character'),[])

    def test_partial_stack_quantity_confirmation_is_journaled_separately(self):
        model=Model(quantity=5);ui=UI(model,self.store)
        result=self.engine(model,ui).perform('sell',4000000,3,5,21,100)
        self.assertEqual(result['quantity'],2)
        self.assertEqual((ui.requests,ui.confirmations),(1,1))

    def test_restart_after_immediate_sale_does_not_request_it_again(self):
        model=Model();ui=UI(model,self.store,immediate=True,lose_result=True)
        with self.assertRaises(OSError):self.engine(model,ui).perform('sell',4000000,1,5,21,100)
        self.store.close();self.store=Store(self.path);ui.store=self.store
        self.engine(model,ui).resume_pending()
        self.assertEqual((ui.requests,ui.confirmations),(1,0))
        self.assertEqual(self.store.pending('character'),[])

    def test_restart_after_lost_confirmation_reconciles_without_another_return(self):
        model=Model(quantity=5);ui=UI(model,self.store,lose_result=True)
        with self.assertRaises(OSError):self.engine(model,ui).perform('sell',4000000,2,5,21,100)
        self.store.close();self.store=Store(self.path);ui.store=self.store
        self.engine(model,ui).resume_pending()
        self.assertEqual((ui.requests,ui.confirmations),(1,1))
        self.assertEqual(model.quantity,3)

    def test_unsent_prepared_request_is_cancelled_without_game_input(self):
        self.store.prepare('prepared','character','buy',{'quantity':0},{'quantity':1},metadata={'item':4000000})
        model=Model();ui=UI(model,self.store)
        self.engine(model,ui).resume_pending()
        self.assertEqual((ui.requests,ui.confirmations),(0,0))
        self.assertEqual(self.store.pending('character'),[])


if __name__=='__main__':
    unittest.main()
