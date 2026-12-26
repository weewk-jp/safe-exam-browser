"""
win_hook.py - low-level keyboard hook for Windows (WH_KEYBOARD_LL).

A user-mode hook can swallow keys such as the Windows key, Alt+Tab,
Alt+Esc, Alt+F4 and Ctrl+Esc before the OS processes them.

Limitation: Ctrl+Alt+Del is handled by the kernel (Secure Attention
Sequence) and can NOT be blocked from user mode. Real lockdown browsers
solve this with group policies, a custom desktop, or a kernel driver.

On non-Windows systems this module does nothing.
"""

import sys
import threading


class KeyboardHook:
    def __init__(self, on_block):
        """
        on_block: callable(str) invoked from the hook thread when a key
                  combination is blocked. Do NOT touch Qt widgets in it.
        """
        self.on_block = on_block
        self._thread = None
        self._thread_id = None
        self._ready = threading.Event()

    def start(self) -> bool:
        if sys.platform != "win32":
            return False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._ready.wait(2)
        return True

    def stop(self):
        if sys.platform != "win32" or self._thread_id is None:
            return
        import ctypes
        WM_QUIT = 0x0012
        # Wake up the message loop in the hook thread so it can exit.
        ctypes.WinDLL("user32").PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)

    # ------------------------------------------------------------------
    def _run(self):
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        WH_KEYBOARD_LL = 13
        HC_ACTION = 0
        WM_KEYDOWN = 0x0100
        WM_SYSKEYDOWN = 0x0104
        LLKHF_ALTDOWN = 0x20

        VK_TAB, VK_ESCAPE, VK_F4 = 0x09, 0x1B, 0x73
        VK_LWIN, VK_RWIN, VK_CONTROL = 0x5B, 0x5C, 0x11

        class KBDLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [
                ("vkCode", wintypes.DWORD),
                ("scanCode", wintypes.DWORD),
                ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t),
            ]

        HOOKPROC = ctypes.WINFUNCTYPE(
            ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM
        )

        user32.SetWindowsHookExW.argtypes = [
            ctypes.c_int, HOOKPROC, wintypes.HANDLE, wintypes.DWORD
        ]
        user32.SetWindowsHookExW.restype = wintypes.HANDLE
        user32.CallNextHookEx.argtypes = [
            wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM
        ]
        user32.CallNextHookEx.restype = ctypes.c_ssize_t
        user32.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]
        kernel32.GetModuleHandleW.restype = wintypes.HANDLE

        def classify(vk, flags):
            """Return a readable name if the key combo must be blocked."""
            alt = bool(flags & LLKHF_ALTDOWN)
            ctrl = bool(user32.GetAsyncKeyState(VK_CONTROL) & 0x8000)
            if vk in (VK_LWIN, VK_RWIN):
                return "Windows key"
            if alt and vk == VK_TAB:
                return "Alt+Tab"
            if alt and vk == VK_ESCAPE:
                return "Alt+Esc"
            if alt and vk == VK_F4:
                return "Alt+F4"
            if ctrl and vk == VK_ESCAPE:
                return "Ctrl+Esc"
            return None

        def hook_proc(n_code, w_param, l_param):
            if n_code == HC_ACTION:
                kb = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                name = classify(kb.vkCode, kb.flags)
                if name:
                    # Report only on key-down to avoid duplicate log entries,
                    # but swallow both key-down and key-up events.
                    if w_param in (WM_KEYDOWN, WM_SYSKEYDOWN):
                        try:
                            self.on_block(name)
                        except Exception:
                            pass
                    return 1  # non-zero = the key is swallowed
            return user32.CallNextHookEx(None, n_code, w_param, l_param)

        # Keep a reference so the callback is not garbage-collected.
        self._callback = HOOKPROC(hook_proc)

        hook = user32.SetWindowsHookExW(
            WH_KEYBOARD_LL, self._callback, kernel32.GetModuleHandleW(None), 0
        )
        self._thread_id = kernel32.GetCurrentThreadId()
        self._ready.set()
        if not hook:
            return

        # Low-level hooks require a message loop in the installing thread.
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        user32.UnhookWindowsHookEx(hook)