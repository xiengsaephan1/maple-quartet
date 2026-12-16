import unittest
from quartet.windows import Windows,WindowState
from quartet.memory import Changed


class Process:
    def __init__(self,parent):self.parent=parent
    def qword(self,address):return self.parent


class Client:
    def __init__(self,parent):self.process=Process(parent)


class WindowFocusTests(unittest.TestCase):
    def reader(self,focused=1000,keyboard=2008,hover=3008,modal=1000,parent=1000):
        w=Windows(Client(parent));w.read=lambda:WindowState(500,focused,keyboard,hover,modal)
        return w

    def test_keyboard_owned_by_modal_edit_not_hovered_shop_button(self):
        self.reader().require_modal(1000,2000)

    def test_wrong_keyboard_focus_never_authorizes_confirmation(self):
        with self.assertRaises(Changed):self.reader(keyboard=3008).require_modal(1000,2000)

    def test_edit_from_other_window_and_changed_modal_fail_closed(self):
        with self.assertRaises(Changed):self.reader(parent=6000).require_modal(1000,2000)
        with self.assertRaises(Changed):self.reader(modal=6000).require_modal(1000,2000)


if __name__=='__main__':unittest.main()
