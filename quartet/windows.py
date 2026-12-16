"""Direct current-build UI-manager observations; no UI methods are invoked."""
from dataclasses import dataclass
from .memory import Changed

MANAGER_ROOT=0x38f8438
MANAGER_TYPE=0x3310a10


@dataclass(frozen=True)
class WindowState:
    manager: int
    focused: int
    handler: int
    modal: int


class Windows:
    def __init__(self,client):
        self.client=client

    def read(self):
        p=self.client.process;roots=self.client.roots()
        manager=p.qword(p.base+MANAGER_ROOT)
        if manager<65536 or p.qword(manager)!=p.base+MANAGER_TYPE:
            raise Changed('UI manager is unavailable or unsupported')
        focused,handler,modal=(p.qword(manager+offset) for offset in (0x250,0x270,0x430))
        state=WindowState(manager,focused,handler,modal)
        if (self.client.roots()!=roots or p.qword(p.base+MANAGER_ROOT)!=manager or
                any(p.qword(manager+off)!=value for off,value in zip((0x250,0x270,0x430),(focused,handler,modal)))):
            raise Changed('UI focus/modal state changed during read')
        return state

    def require_modal(self,obj):
        state=self.read()
        if state.modal!=obj or state.focused!=obj or state.handler!=obj+8:
            raise Changed('Expected modal does not own keyboard focus')
        return state
