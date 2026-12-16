from pathlib import Path
import tempfile
import unittest
from quartet.chat_ui import ChatUI
from quartet.inputs import text_keys
from quartet.memory import Changed
from quartet.party import frames
from quartet.store import Store


class Character:
    identity='fixture'


class Client:
    def read(self):return Character()


class Inputs:
    def __init__(self):self.value='';self.events=[];self.drop=False
    def tap(self,key,seconds=.04):
        self.events.append(key)
        if key=='BackSpace':self.value=self.value[:-1]
    def hold(self,keys,seconds):
        self.events.append(tuple(keys))
        if self.drop:self.drop=False;return
        key=next(k for k in keys if k!='Shift_L')
        if key=='space':char=' '
        elif key=='slash':char='/'
        elif key=='minus':char='_' if 'Shift_L' in keys else '-'
        elif key=='equal':char='+' if 'Shift_L' in keys else '='
        elif key=='1' and 'Shift_L' in keys:char='!'
        else:char=key.upper() if 'Shift_L' in keys else key
        self.value+=char
    def release(self):pass


class ChatInputTests(unittest.TestCase):
    def adapter(self,store):
        inputs=Inputs();ui=ChatUI(Client(),inputs,store)
        ui.edit=lambda:inputs.value;ui.open=lambda:inputs.value
        return ui,inputs

    def test_restart_discards_owned_partial_draft_and_never_submits_old_frame(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'state.sqlite';s=Store(path);s.prepare_chat('fixture','/p !MQ2 abandoned')
            s.close();s=Store(path)
            try:
                ui,i=self.adapter(s);i.value='/p !MQ2 aban';new=frames({'op':'probe'})[0]
                ui.send_frame(new)
                self.assertEqual(i.events.count('Return'),1)
                self.assertEqual(i.value,'/p '+new)
                self.assertEqual(s.chat_draft('fixture')['phase'],'uncertain')
            finally:s.close()

    def test_user_text_and_oversized_frame_are_preserved_without_submission(self):
        with tempfile.TemporaryDirectory() as folder:
            s=Store(Path(folder)/'state.sqlite')
            try:
                ui,i=self.adapter(s);i.value='my unsent message'
                with self.assertRaises(Changed):ui.send_frame(frames({'op':'probe'})[0])
                self.assertEqual(i.value,'my unsent message');self.assertEqual(i.events,[])
                with self.assertRaises(ValueError):ui.send_frame('!MQ2 123456789abc 1/1 '+'a'*100)
            finally:s.close()

    def test_checked_typing_recovers_one_missed_character(self):
        with tempfile.TemporaryDirectory() as folder:
            s=Store(Path(folder)/'state.sqlite')
            try:
                ui,i=self.adapter(s);i.drop=True;ui.type_checked('A_!')
                self.assertEqual(i.value,'A_!');self.assertNotIn('Return',i.events)
            finally:s.close()

    def test_protocol_chords_and_frame_lengths_fit_verified_short_bound(self):
        self.assertEqual(text_keys('A'),['Shift_L','a'])
        self.assertEqual(text_keys('_'),['Shift_L','minus'])
        for frame in frames({'op':'state','data':list(range(100))}):self.assertLessEqual(len('/p '+frame),65)


if __name__=='__main__':unittest.main()
