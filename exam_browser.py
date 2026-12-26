"""
SecureExam - a simplified Safe Exam Browser alternative (educational project).

Features
- Kiosk mode: fullscreen, frameless, always on top, window cannot be closed
- Domain whitelist, popups and downloads blocked
- Keyboard shortcut blocking (Qt level + Windows low-level hook)
- Focus-loss detection, clipboard clearing, screenshot protection (Windows)
- Blacklisted / virtual machine process detection
- Exam countdown timer
- Real-time event reporting to the teacher dashboard (teacher_server.py)
- Local log file + password-protected exit

Install:  pip install PyQt6 PyQt6-WebEngine psutil
Run:      python exam_browser.py
Exit:     Ctrl+Shift+Q, then the teacher password from config.json
"""

import sys
import json
import queue
import hashlib
import logging
import threading
import urllib.request
from pathlib import Path

from PyQt6.QtCore import Qt, QUrl, QTimer, QEvent
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QLabel,
    QInputDialog, QLineEdit, QMessageBox,
)
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings

from win_hook import KeyboardHook

try:
    import psutil
except ImportError:  # process checks are optional
    psutil = None


# ----------------------------------------------------------------------
# Configuration
# ----------------------------------------------------------------------
DEFAULT_CONFIG = {
    "start_url": "https://example.com",
    "allowed_domains": ["example.com"],
    "exit_password_sha256": hashlib.sha256(b"teacher123").hexdigest(),
    "exam_duration_minutes": 0,          # 0 = no timer
    "block_clipboard": True,
    "blacklist_processes": [],
    "vm_processes": [],
    "teacher_server_url": "",            # empty = reporting disabled
    "api_key": "change-me",
}


def app_dir() -> Path:
    """Folder of the script, or of the .exe when built with PyInstaller."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    path = app_dir() / "config.json"
    if path.exists():
        with path.open("r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    return cfg


CONFIG = load_config()

logging.basicConfig(
    filename=str(app_dir() / "exam_log.txt"),
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    encoding="utf-8",
)
log = logging.getLogger("secure_exam")


# ----------------------------------------------------------------------
# Reporting to the teacher dashboard
# ----------------------------------------------------------------------
class Reporter:
    """Sends events to the teacher server from a background thread so the
    UI never blocks. Network errors are silently ignored."""

    def __init__(self, url: str, api_key: str):
        self.url = url.rstrip("/") + "/api/event" if url else ""
        self.api_key = api_key
        self.student = "unknown"
        self._queue: "queue.Queue[dict]" = queue.Queue()
        if self.url:
            threading.Thread(target=self._worker, daemon=True).start()

    def send(self, level: str, message: str):
        if self.url:
            self._queue.put(
                {"student": self.student, "level": level, "message": message}
            )

    def _worker(self):
        while True:
            payload = self._queue.get()
            try:
                req = urllib.request.Request(
                    self.url,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={
                        "Content-Type": "application/json",
                        "X-API-Key": self.api_key,
                    },
                    method="POST",
                )
                urllib.request.urlopen(req, timeout=3).close()
            except Exception:
                pass  # teacher server unreachable - keep the exam running


reporter = Reporter(CONFIG["teacher_server_url"], CONFIG["api_key"])


def event(level: str, message: str):
    """Write to the local log AND send to the teacher dashboard."""
    getattr(log, level)(message)
    reporter.send(level, message)


# ----------------------------------------------------------------------
# Web page with a domain whitelist
# ----------------------------------------------------------------------
def is_allowed(host: str, allowed: list) -> bool:
    host = host.lower()
    return any(host == d or host.endswith("." + d) for d in allowed)


class SecurePage(QWebEnginePage):
    def __init__(self, allowed, parent=None):
        super().__init__(parent)
        self.allowed = allowed

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):
        if url.scheme() in ("about", "data", "blob"):
            return True
        if not is_allowed(url.host(), self.allowed):
            event("warning", f"Blocked navigation to: {url.toString()[:150]}")
            return False
        return True

    def createWindow(self, _type):
        # Returning None blocks popups and new tabs.
        event("warning", "Blocked attempt to open a new window")
        return None


# ----------------------------------------------------------------------
# Main window
# ----------------------------------------------------------------------
class ExamBrowser(QMainWindow):
    # Ctrl + <key> combinations that are blocked
    BLOCKED_CTRL = {
        Qt.Key.Key_P, Qt.Key.Key_S, Qt.Key.Key_U, Qt.Key.Key_T, Qt.Key.Key_N,
        Qt.Key.Key_W, Qt.Key.Key_O, Qt.Key.Key_L, Qt.Key.Key_F, Qt.Key.Key_G,
        Qt.Key.Key_R, Qt.Key.Key_Tab,
    }
    BLOCKED_CLIPBOARD = {Qt.Key.Key_C, Qt.Key.Key_V, Qt.Key.Key_X}
    # Keys that are blocked on their own
    BLOCKED_PLAIN = {
        Qt.Key.Key_F1, Qt.Key.Key_F3, Qt.Key.Key_F5, Qt.Key.Key_F6,
        Qt.Key.Key_F11, Qt.Key.Key_F12, Qt.Key.Key_Print, Qt.Key.Key_Meta,
    }

    def __init__(self, student: str):
        super().__init__()
        self.student = student
        self.allow_close = False
        self.reported_procs = set()   # report each suspicious process once
        self.seconds_left = int(CONFIG["exam_duration_minutes"]) * 60

        self.setWindowTitle("SecureExam")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        )

        # --- UI: thin status bar on top + web view below -----------------
        self.status = QLabel()
        self.status.setFixedHeight(28)
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setStyleSheet(
            "background:#1e1e2e; color:#cdd6f4; font:bold 13px 'Segoe UI';"
        )

        self.view = QWebEngineView()
        self.view.setPage(SecurePage(CONFIG["allowed_domains"], self.view))
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        settings = self.view.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, False)
        self.view.page().profile().downloadRequested.connect(self.block_download)
        self.view.setUrl(QUrl(CONFIG["start_url"]))

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.status)
        layout.addWidget(self.view)
        self.setCentralWidget(container)

        self.showFullScreen()
        self.protect_from_screenshots()
        self.update_status()

        # --- Focus tracking (Alt+Tab, notifications, etc.) ----------------
        QApplication.instance().applicationStateChanged.connect(self.on_state_changed)

        # --- Timers --------------------------------------------------------
        self.tick_timer = self.make_timer(1000, self.on_tick)
        self.proc_timer = self.make_timer(5000, self.check_processes)
        self.heartbeat_timer = self.make_timer(10000, lambda: reporter.send("info", "heartbeat"))
        if CONFIG["block_clipboard"]:
            self.clip_timer = self.make_timer(1000, QApplication.clipboard().clear)

        # --- Windows low-level keyboard hook -------------------------------
        self.hook = KeyboardHook(lambda name: event("warning", f"Blocked system shortcut: {name}"))
        self.hook.start()

        event("info", "Exam started")

    # ------------------------------------------------------------------
    def make_timer(self, interval_ms, callback) -> QTimer:
        timer = QTimer(self)
        timer.timeout.connect(callback)
        timer.start(interval_ms)
        return timer

    def update_status(self):
        text = f"Student: {self.student}"
        if CONFIG["exam_duration_minutes"]:
            mins, secs = divmod(max(self.seconds_left, 0), 60)
            text += f"     |     Time left: {mins:02d}:{secs:02d}"
        self.status.setText(text)

    def on_tick(self):
        if not CONFIG["exam_duration_minutes"]:
            return
        self.seconds_left -= 1
        self.update_status()
        if self.seconds_left <= 0:
            QMessageBox.information(self, "Time is up", "The exam has finished.")
            self.finish("Exam finished: time is up")

    def finish(self, reason: str):
        event("info", reason)
        self.allow_close = True
        self.hook.stop()
        QApplication.quit()

    # ------------------------------------------------------------------
    # Protection features
    # ------------------------------------------------------------------
    def protect_from_screenshots(self):
        """Windows 10 (2004+): exclude the window from screenshots / screen recording."""
        if sys.platform != "win32":
            return
        try:
            import ctypes
            WDA_EXCLUDEFROMCAPTURE = 0x00000011
            ctypes.windll.user32.SetWindowDisplayAffinity(
                int(self.winId()), WDA_EXCLUDEFROMCAPTURE
            )
        except Exception as exc:
            event("error", f"Screenshot protection failed: {exc}")

    def block_download(self, download):
        download.cancel()
        event("warning", "Blocked file download")

    def on_state_changed(self, state):
        if state != Qt.ApplicationState.ApplicationActive:
            event("warning", "Window lost focus (possible app switch)")
            QTimer.singleShot(150, self.reclaim_focus)

    def reclaim_focus(self):
        self.showFullScreen()
        self.raise_()
        self.activateWindow()

    def check_processes(self):
        """Report blacklisted apps and virtual machine guest processes (once each)."""
        if psutil is None:
            return
        running = set()
        for proc in psutil.process_iter(["name"]):
            running.add((proc.info["name"] or "").lower().replace(".exe", ""))

        for label, names in (
            ("Blacklisted process", CONFIG["blacklist_processes"]),
            ("Virtual machine indicator", CONFIG["vm_processes"]),
        ):
            for name in names:
                if name in running and (label, name) not in self.reported_procs:
                    self.reported_procs.add((label, name))
                    event("warning", f"{label} detected: {name}")

    # ------------------------------------------------------------------
    # Keyboard filtering (Qt level)
    # ------------------------------------------------------------------
    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.KeyPress and isinstance(ev, QKeyEvent):
            key, mods = ev.key(), ev.modifiers()
            ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
            alt = bool(mods & Qt.KeyboardModifier.AltModifier)
            shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)

            # Teacher exit shortcut
            if ctrl and shift and key == Qt.Key.Key_Q:
                self.ask_exit()
                return True

            blocked = (
                key in self.BLOCKED_PLAIN
                or (ctrl and key in self.BLOCKED_CTRL)
                or (ctrl and shift)
                or (alt and key in (Qt.Key.Key_Tab, Qt.Key.Key_F4,
                                    Qt.Key.Key_Left, Qt.Key.Key_Right))
                or (CONFIG["block_clipboard"] and ctrl and key in self.BLOCKED_CLIPBOARD)
            )
            if blocked:
                log.info("Blocked key: key=%s modifiers=%s", key, int(mods))
                return True
        return super().eventFilter(obj, ev)

    # ------------------------------------------------------------------
    # Exit handling
    # ------------------------------------------------------------------
    def ask_exit(self):
        pwd, ok = QInputDialog.getText(
            self, "Exit", "Teacher password:", QLineEdit.EchoMode.Password
        )
        if not ok:
            return
        if hashlib.sha256(pwd.encode()).hexdigest() == CONFIG["exit_password_sha256"]:
            self.finish("Exam ended by teacher")
        else:
            event("warning", "Wrong exit password entered")
            QMessageBox.warning(self, "Error", "Wrong password")

    def closeEvent(self, ev):
        # Ignore every close request unless the teacher authorised it.
        if self.allow_close:
            ev.accept()
        else:
            ev.ignore()


def main():
    app = QApplication(sys.argv)

    # Ask for the student's identity before entering kiosk mode.
    student, ok = QInputDialog.getText(None, "SecureExam", "Enter your full name / student ID:")
    if not ok or not student.strip():
        sys.exit(0)
    reporter.student = student.strip()[:64]

    window = ExamBrowser(reporter.student)
    app.installEventFilter(window)   # filter keys for the whole application
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()