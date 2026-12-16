import struct
import unittest
from quartet.monsters import Monsters,ROOT,POOL_TYPE
from quartet.memory import Changed


class Process:
    base=0x140000000
    def __init__(self):
        self.data={};self.pool=0x400000;self.count=2
        self.put(self.base+ROOT,struct.pack('<Q',self.pool));self.put(self.pool,struct.pack('<Q',self.base+POOL_TYPE))
        self.nodes=[0x500000,0x500100]
        self.put(self.pool+0x58,struct.pack('<QQ',self.nodes[0]+0x28,self.nodes[1]+0x28))
        for i,node in enumerate(self.nodes):
            raw=bytearray(0x38)
            struct.pack_into('<QQQ',raw,0,self.base+0x3212588,self.nodes[i+1] if i==0 else 0,self.nodes[i-1] if i else 0)
            struct.pack_into('<Q',raw,0x20,self.base+0x3212590);struct.pack_into('<Q',raw,0x30,0x600000+i*0x100)
            self.put(node,raw)
    def put(self,at,data):self.data.update({at+i:b for i,b in enumerate(data)})
    def read(self,at,size):return bytes(self.data[at+i] for i in range(size))
    def qword(self,at):return struct.unpack('<Q',self.read(at,8))[0]
    def wrapper(self,at,size):return self.count
    def verify_code(self,*args):pass


class Client:
    def __init__(self):self.process=Process()
    def roots(self):return (1,2,3,4)


class MonsterPoolTests(unittest.TestCase):
    def reader(self):
        c=Client();r=Monsters(c);r.decode=lambda obj:dict(instance=obj)
        return c,r

    def test_direct_list_returns_each_stable_instance_once(self):
        c,r=self.reader();self.assertEqual([m['instance'] for m in r.read()['mobs']],[0x600000,0x600100])

    def test_empty_pool_is_distinct_from_unavailable_pool(self):
        c,r=self.reader();c.process.count=0;c.process.put(c.process.pool+0x58,b'\0'*16)
        self.assertEqual(r.read()['mobs'],[])
        c.process.put(c.process.pool,b'\0'*8)
        with self.assertRaises(Changed):r.read()

    def test_cycle_and_broken_previous_link_fail_closed(self):
        for at,value in ((0x500008,0x500000),(0x500110,0)):
            c,r=self.reader();c.process.put(at,struct.pack('<Q',value))
            with self.assertRaises(Changed):r.read()

    def test_unbounded_count_is_rejected_before_object_decoding(self):
        c,r=self.reader();c.process.count=1025
        r.decode=lambda obj:self.fail('Invalid pool must not decode targets')
        with self.assertRaises(Changed):r.read()

    def test_torn_count_is_retried_with_a_bound(self):
        c,r=self.reader();calls=[]
        def count(at,size):calls.append(1);return 2 if len(calls)%2 else 3
        c.process.wrapper=count
        with self.assertRaises(Changed):r.read()
        self.assertEqual(len(calls),6)


if __name__=='__main__':unittest.main()
