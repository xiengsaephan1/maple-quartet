# Owner-authorized source port. See docs/OWNER-REUSE.md and owner-source.json.
"""Window-addressed X11 key transport; never changes keyboard focus."""
import ctypes

class XKeyEvent(ctypes.Structure):
    _fields_ = [('type', ctypes.c_int), ('serial', ctypes.c_ulong), ('send_event', ctypes.c_int), ('display', ctypes.c_void_p), ('window', ctypes.c_ulong), ('root', ctypes.c_ulong), ('subwindow', ctypes.c_ulong), ('time', ctypes.c_ulong), ('x', ctypes.c_int), ('y', ctypes.c_int), ('x_root', ctypes.c_int), ('y_root', ctypes.c_int), ('state', ctypes.c_uint), ('keycode', ctypes.c_uint), ('same_screen', ctypes.c_int)]

class XEvent(ctypes.Union):
    _fields_ = [('xkey', XKeyEvent), ('pad', ctypes.c_long * 24)]

class XWindowAttributes(ctypes.Structure):
    _fields_ = [('x', ctypes.c_int), ('y', ctypes.c_int), ('width', ctypes.c_int), ('height', ctypes.c_int), ('border_width', ctypes.c_int), ('depth', ctypes.c_int), ('visual', ctypes.c_void_p), ('root', ctypes.c_ulong), ('window_class', ctypes.c_int), ('bit_gravity', ctypes.c_int), ('win_gravity', ctypes.c_int), ('backing_store', ctypes.c_int), ('backing_planes', ctypes.c_ulong), ('backing_pixel', ctypes.c_ulong), ('save_under', ctypes.c_int), ('colormap', ctypes.c_ulong), ('map_installed', ctypes.c_int), ('map_state', ctypes.c_int), ('all_event_masks', ctypes.c_long), ('your_event_mask', ctypes.c_long), ('do_not_propagate_mask', ctypes.c_long), ('override_redirect', ctypes.c_int), ('screen', ctypes.c_void_p)]

def title(x, display, window):
    fetch = getattr(x, '_msc_fetch_name', None)
    if fetch is None:
        fetch = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_char_p))(('XFetchName', x))
        x._msc_fetch_name = fetch
        x._msc_free_name = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p)(('XFree', x))
    raw = ctypes.c_char_p()
    try:
        if not fetch(display, window, ctypes.byref(raw)):
            return ''
        return raw.value.decode(errors='replace') if raw.value else ''
    finally:
        if ctypes.cast(raw, ctypes.c_void_p).value:
            x._msc_free_name(ctypes.cast(raw, ctypes.c_void_p))

def configure(x):
    x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    x.XDefaultRootWindow.restype = ctypes.c_ulong
    x.XQueryTree.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)), ctypes.POINTER(ctypes.c_uint)]
    x.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long, ctypes.POINTER(XEvent)]
    x.XSendEvent.restype = ctypes.c_int
    x.XGetWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(XWindowAttributes)]
    x.XGetWindowAttributes.restype = ctypes.c_int

def keyboard_window(x, display, window):
    """Find the keyboard receiver inside the trusted game's window tree."""
    configure(x)
    pending = [(window, 0)]
    seen = set()
    candidates = []
    while pending and len(seen) < 256:
        (child, depth) = pending.pop()
        if child in seen:
            continue
        seen.add(child)
        attributes = XWindowAttributes()
        if x.XGetWindowAttributes(display, child, ctypes.byref(attributes)):
            mask = attributes.all_event_masks & 3
            if mask:
                candidates.append((attributes.map_state, mask == 3, depth, child))
        (root, parent) = (ctypes.c_ulong(), ctypes.c_ulong())
        children = ctypes.POINTER(ctypes.c_ulong)()
        count = ctypes.c_uint()
        try:
            if x.XQueryTree(display, child, ctypes.byref(root), ctypes.byref(parent), ctypes.byref(children), ctypes.byref(count)):
                pending.extend(((children[i], depth + 1) for i in range(count.value)))
        finally:
            if children:
                x.XFree(children)
    return max(candidates)[3] if candidates else window

def find_game_window(x, display):
    configure(x)
    pending = [x.XDefaultRootWindow(display)]
    seen = set()
    found = []
    while pending:
        window = pending.pop()
        if window in seen:
            continue
        seen.add(window)
        if title(x, display, window).strip().casefold() == 'maplestory':
            found.append(window)
        (root, parent) = (ctypes.c_ulong(), ctypes.c_ulong())
        children = ctypes.POINTER(ctypes.c_ulong)()
        count = ctypes.c_uint()
        if x.XQueryTree(display, window, ctypes.byref(root), ctypes.byref(parent), ctypes.byref(children), ctypes.byref(count)):
            pending.extend((children[i] for i in range(count.value)))
        if children:
            x.XFree(children)
    if len(found) != 1:
        raise RuntimeError('Cannot identify one MapleStory window for background input.')
    return found[0]

def send_key(x, display, window, keycode, down, state=0):
    event = XEvent()
    event.xkey = XKeyEvent(type=2 if down else 3, serial=0, send_event=1, display=display, window=window, root=x.XDefaultRootWindow(display), subwindow=0, time=0, x=1, y=1, x_root=1, y_root=1, state=state, keycode=keycode, same_screen=1)
    if not x.XSendEvent(display, window, 0, 1 if down else 2, ctypes.byref(event)):
        raise RuntimeError('Game-window keyboard event was rejected.')
    x.XFlush(display)
