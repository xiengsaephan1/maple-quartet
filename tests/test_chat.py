import struct
import unittest
from quartet.party import Chat
from quartet.memory import Changed


class Memory:
    base=0x140000000
    def __init__(self):
        self.data={};self.root=0x40000000;self.counter=10
        self.put(self.base+0x3919378,struct.pack('<Q',self.root))
        self.put(self.root,struct.pack('<Q',self.base+0x324ee88))
        self.records([])

    def put(self,at,data):
        self.data.update({at+i:b for i,b in enumerate(data)})

    def read(self,at,size):
        return bytes(self.data[at+i] for i in range(size))

    def qword(self,at):return struct.unpack('<Q',self.read(at,8))[0]
    def u32(self,at):return self.counter if at==self.root+0x18 else struct.unpack('<I',self.read(at,4))[0]
    def verify_code(self,*args):pass

    def records(self,values):
        start=0x50000000
        self.put(self.root+0x20+24*2,struct.pack('<QQQ',start,start+16*len(values),start+8000))
        for i,(seq,text) in enumerate(values):
            obj=0x60000000+0x1000*i;ptr=obj+0x100
            self.put(start+16*i,b'\0'*8+struct.pack('<Q',obj))
            raw=bytearray(0x38);struct.pack_into('<Q',raw,0,self.base+0x324ee90)
            struct.pack_into('<I',raw,0x20,seq);struct.pack_into('<Q',raw,0x28,ptr);struct.pack_into('<I',raw,0x30,2)
            self.put(obj,raw);encoded=text.encode('utf-16-le')+b'\0\0';self.put(ptr,encoded+b'\0'*(512-len(encoded)))


class Client:
    def __init__(self):self.process=Memory()
    def roots(self):return (1,2,3,4)


class ChatTests(unittest.TestCase):
    def test_fresh_baseline_rejects_history_and_delivers_new_once(self):
        c=Client();c.process.records([(9,'A : old')]);chat=Chat(c)
        self.assertEqual(chat.poll(),[])
        c.process.counter=11;c.process.records([(9,'A : old'),(10,'B : new')])
        self.assertEqual(chat.poll(),[dict(sequence=10,sender='B',text='new')])
        self.assertEqual(chat.poll(),[])

    def test_reset_and_invalid_vector_fail_closed(self):
        c=Client();chat=Chat(c);chat.poll();c.process.counter=2
        with self.assertRaises(Changed):chat.poll()
        c.process.counter=11;c.process.put(c.process.root+0x20+48,struct.pack('<QQQ',1,2,3))
        with self.assertRaises(Changed):chat.poll()

    def test_unrelated_channels_do_not_replay_older_party_messages(self):
        c=Client();chat=Chat(c);chat.poll();c.process.counter=100;self.assertEqual(chat.poll(),[])
        c.process.records([(50,'A : delayed historical record')])
        self.assertEqual(chat.poll(),[])

    def test_concurrent_change_retries_with_a_bound(self):
        c=Client();original=c.process.u32
        def moving(at):
            c.process.counter+=1
            return original(at)
        c.process.u32=moving
        with self.assertRaises(Changed):Chat(c).poll()


if __name__=='__main__':unittest.main()
