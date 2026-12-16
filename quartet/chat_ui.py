"""Experimental chat input adapter; live Party delivery is NOT verified.

Only protocol frames and the retained control commands are accepted. The input
owner must serialize this with movement, combat, shop and dialogue work.
This module is not wired to the application or authorized to dispatch team work.
Exact edit readback succeeded, but the server Party echo has not been established.
"""
import time
from .memory import Changed
from .party import FRAME
from .windows import Windows
from .inputs import text_keys


class ChatUI:
    def __init__(self,client,inputs,store,check=lambda:None):
        self.client,self.inputs,self.store,self.check=client,inputs,store,check
        self.windows=Windows(client)

    def edit(self):
        for attempt in range(4):
            try:return self._edit()
            except (OSError,ValueError):
                if attempt==3:raise
                time.sleep(.01)

    def _edit(self):
        self.check();p=self.client.process;state=self.windows.read()
        if state.modal or not state.focused or not state.keyboard:
            raise Changed('Chat edit does not have unobstructed keyboard focus')
        obj=state.keyboard-8
        if (p.qword(state.focused)!=p.base+0x322afd8 or p.qword(obj)!=p.base+0x3252678 or
                p.qword(obj+0x50)!=state.focused):
            raise Changed('Expected typed chat edit is not focused')
        pointer=p.qword(obj+0xc0)
        data=p.read(pointer,256);end=data.find(b'\0')
        if end<0:raise Changed('Unterminated chat edit')
        text=data[:end].decode('ascii')
        after=self.windows.read()
        if ((after.focused,after.keyboard,after.modal)!=(state.focused,state.keyboard,state.modal) or p.qword(obj+0xc0)!=pointer or
                p.read(pointer,end+1)!=data[:end+1]):
            raise Changed('Chat edit changed during observation')
        return text

    def open(self):
        self.check();state=self.windows.read()
        if state.modal:raise Changed('Cannot open chat over a modal')
        try:return self.edit()
        except Changed:pass
        # A single Enter opens chat. Verify its effect before typing anything.
        self.inputs.release();self.inputs.tap('Return')
        until=time.monotonic()+2
        while time.monotonic()<until:
            try:return self.edit()
            except Changed:time.sleep(.025)
        raise Changed('Chat did not open; no text sent')

    def send_frame(self,frame):
        if not FRAME.fullmatch(frame):raise ValueError('A valid Party protocol frame is required')
        text='/p '+frame
        if len(text)>65:raise ValueError('Party frame exceeds the verified short-message bound')
        identity=self.client.read().identity
        previous=self.open()
        draft=self.store.chat_draft(identity)
        if draft:
            # A restart never submits an old frame. Only an exact prefix of
            # the durable controller-owned draft may be removed automatically.
            if previous:
                if not draft['text'].startswith(previous):
                    raise Changed('Unsent text differs from the controller draft; preserve it')
                self.inputs.tap('End')
                expected=previous
                while expected:
                    if self.edit()!=expected:
                        raise Changed('Controller draft was edited during cleanup; preserve remaining text')
                    self.inputs.tap('BackSpace',.015);expected=expected[:-1]
                    until=time.monotonic()+1
                    while time.monotonic()<until and self.edit()!=expected:time.sleep(.02)
                    if self.edit()!=expected:raise Changed('Draft backspace result did not verify')
                if self.edit():raise Changed('Controller draft cleanup did not verify')
            self.store.clear_chat(identity)
            previous=self.edit()
        if previous:
            # Preserve user text. Never clear or submit unknown chat content.
            raise Changed('Chat contains unsent user text; no protocol input sent')
        self.store.prepare_chat(identity,text)
        self.type_checked(text)
        until=time.monotonic()+2
        while time.monotonic()<until and self.edit()!=text:time.sleep(.02)
        if self.edit()!=text:
            raise Changed('Chat text readback differs; message not submitted')
        self.check();self.store.submit_chat(identity);self.inputs.tap('Return')
        # A normal server echo is checked by the Party reader/ack layer. This
        # method never repeats an Enter when submission may have occurred.
        return text

    def type_checked(self,text):
        """Verify each character, retrying only a settled unchanged edit.

        The game samples input on frames. Very short key presses can disappear;
        a faster stream must never become an unchecked corrupted chat command.
        """
        prefix=''
        for character in text:
            expected=prefix+character
            for attempt in range(3):
                if self.edit()!=prefix:raise Changed('Chat changed outside the verified typing sequence')
                try:self.inputs.hold(text_keys(character),.04)
                finally:self.inputs.release()
                until=time.monotonic()+.5
                while time.monotonic()<until:
                    actual=self.edit()
                    if actual==expected:break
                    if actual!=prefix:raise Changed('Unexpected chat text; no submission sent')
                    time.sleep(.01)
                else:
                    if attempt==2:raise Changed('Chat character made no progress after three attempts')
                    continue
                break
            prefix=expected
