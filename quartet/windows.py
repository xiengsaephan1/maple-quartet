"""Direct current-build UI-manager observations; no UI methods are invoked."""
from dataclasses import dataclass
from .memory import Changed

MANAGER_ROOT=0x38f8438
MANAGER_TYPE=0x3310a10


@dataclass(frozen=True)
class WindowState:
    manager: int
    focused: int
    keyboard: int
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
        focused,keyboard,handler,modal=(p.qword(manager+offset) for offset in (0x250,0x268,0x270,0x430))
        state=WindowState(manager,focused,keyboard,handler,modal)
        if (self.client.roots()!=roots or p.qword(p.base+MANAGER_ROOT)!=manager or
                any(p.qword(manager+off)!=value for off,value in zip((0x250,0x268,0x270,0x430),(focused,keyboard,handler,modal)))):
            raise Changed('UI focus/modal state changed during read')
        return state

    def require_modal(self,obj,edit=None):
        state=self.read()
        # 0x270 follows the mouse handler, which can still point at the shop
        # button underneath a newly opened quantity modal. Keyboard focus is
        # 0x268; require the exact expected edit and its owning window.
        expected=obj+8 if edit is None else edit+8
        if (state.modal!=obj or state.focused!=obj or state.keyboard!=expected or
                edit is not None and self.client.process.qword(edit+0x50)!=obj):
            raise Changed('Expected modal does not own keyboard focus')
        return state
