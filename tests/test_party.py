import unittest
from quartet.memory import Changed
from quartet.party import Assembler,Lobby,Reliable,frames

NAMES=('A','B','C','D')
PATHS=('assassin','hunter','fire_poison','crossbowman')


class PartyTests(unittest.TestCase):
    def peers(self):
        return [Lobby(name,i+1,path,run=f'{i+1:012x}') for i,(name,path) in enumerate(zip(NAMES,PATHS))]

    def test_four_go_buttons_discover_same_session_and_coordinator(self):
        peers=self.peers()
        for receiver in peers:
            for sender in peers:
                receiver.receive(sender.name,sender.hello(40,24,1),now=1)
        results=[p.establish(now=2) for p in peers]
        self.assertEqual(len({r['session'] for r in results}),1)
        self.assertEqual({r['coordinator'] for r in results},{'A'})

    def test_missing_delayed_same_map_and_build_checks(self):
        peers=self.peers();leader=peers[0]
        for p in peers[:3]:leader.receive(p.name,p.hello(40,1,1),now=1)
        with self.assertRaises(Changed):leader.establish(now=2)
        leader.receive('D',peers[3].hello(41,1,1),now=3)
        with self.assertRaises(Changed):leader.establish(now=4)
        leader.receive('D',peers[3].hello(40,1,1),now=5)
        leader.establish(now=6)
        with self.assertRaises(Changed):leader.establish(now=30)

    def test_restart_retires_old_run_and_creates_new_session(self):
        peers=self.peers();leader=peers[0]
        for p in peers:leader.receive(p.name,p.hello(40,1,1),now=1)
        old=leader.establish(now=2)['session']
        restarted=Lobby('D',4,'crossbowman',run='eeeeeeeeeeee')
        leader.receive('D',restarted.hello(40,1,1),now=3)
        self.assertNotEqual(leader.establish(now=4)['session'],old)
        self.assertFalse(leader.receive('D',peers[3].hello(40,1,1),now=5))
        self.assertEqual(leader.peers['d'].run,restarted.run)

    def test_fragments_duplicate_delay_reordering_and_conflict(self):
        body={'op':'state','data':list(range(100))}
        encoded=frames(body,'123456789abc')
        self.assertGreater(len(encoded),1)
        a=Assembler();result=None
        for part in reversed(encoded):
            result=a.receive('A',part,now=1)
        self.assertEqual(result,body)
        self.assertIsNone(a.receive('A',encoded[0],now=2))
        a=Assembler();a.receive('A',encoded[0],now=1)
        with self.assertRaises(ValueError):a.receive('A',encoded[0][:-1]+'A',now=2)
        a=Assembler();a.receive('A',encoded[0],now=1)
        for part in encoded[1:]:self.assertIsNone(a.receive('A',part,now=32))

    def test_lost_ack_retry_duplicate_and_ordered_delivery(self):
        sender=Reliable('session','A',NAMES);receiver=Reliable('session','B',NAMES)
        first=sender.request('travel',{'map':41},now=0)
        second=sender.request('resume',{},now=0)
        self.assertEqual(sender.due(now=0),[first])
        self.assertEqual(receiver.receive('A',second),(None,None))
        ack,event=receiver.receive('A',first)
        self.assertEqual(event,first)
        ack2,event=receiver.receive('A',first)
        self.assertIsNone(event);self.assertEqual(ack2,ack)
        self.assertEqual(sender.due(now=3),[first])
        for name in ('B','C','D'):sender.receive(name,ack)
        self.assertEqual(sender.due(now=4),[second])
        _,event=receiver.receive('A',second)
        self.assertEqual(event,second)
        with self.assertRaises(Changed):receiver.receive('A',dict(second,s='old-session'))
        with self.assertRaises(Changed):sender.due(now=31)


if __name__=='__main__':
    unittest.main()
