# SecureExam

A simplified, educational alternative to Safe Exam Browser written in Python.
Students take an online exam in a locked-down browser; the teacher watches
suspicious events in real time on a web dashboard.

> This is a learning project. It raises the bar for cheating but is not a
> replacement for a production lockdown solution (see "Limitations").

## Features

| Area | What it does |
|------|--------------|
| Kiosk mode | Fullscreen, frameless, always on top, window cannot be closed |
| Navigation | Domain whitelist, popups and downloads blocked, no context menu |
| Keyboard | Qt-level filter + Windows low-level hook (Win key, Alt+Tab, Alt+F4, Ctrl+Esc) |
| Clipboard | Copy/paste blocked and clipboard cleared periodically |
| Focus | Focus loss is detected, logged, and focus is reclaimed |
| Screen capture | Window excluded from screenshots / recording (Windows 10 2004+) |
| Processes | Blacklisted apps and virtual machine guest tools are reported |
| Timer | Countdown with automatic exam end |
| Monitoring | Events are sent live to the teacher dashboard (Flask) |
| Exit | Ctrl+Shift+Q + teacher password (stored as SHA-256 hash) |

## Architecture

```
+-------------------+   HTTP POST /api/event    +--------------------+
|  exam_browser.py  | ------------------------> |  teacher_server.py |
|  (PyQt6 + WebKit) |      X-API-Key header     |  (Flask dashboard) |
|   + win_hook.py   |                           |   events.jsonl     |
+-------------------+                           +--------------------+
        ^
        | config.json (whitelist, timer, password hash, server URL)
```

## Setup

```bash
python -m venv venv
venv\Scripts\activate            # Windows
pip install PyQt6 PyQt6-WebEngine psutil flask
```

1. Edit `config.json` (start URL, allowed domains, duration, API key).
2. Start the dashboard: `python teacher_server.py` and open http://127.0.0.1:5000
3. Start the exam browser: `python exam_browser.py`
4. Emergency exit: **Ctrl+Shift+Q**, default password `teacher123`.

### Changing the teacher password

```bash
python -c "import hashlib; print(hashlib.sha256(b'YOUR_PASSWORD').hexdigest())"
```

Paste the result into `exit_password_sha256` in `config.json`.

### Building a Windows .exe

```bash
pip install pyinstaller
pyinstaller --onefile --noconsole --name SecureExam exam_browser.py
```

Copy `config.json` next to `dist/SecureExam.exe`.

## Limitations (threat model)

- Ctrl+Alt+Del cannot be blocked from user mode; real products use group
  policy, a separate desktop, or a kernel driver.
- A second physical device (phone) cannot be detected.
- Virtual machine detection is based on process names and is easy to bypass.
- The config file is not encrypted or signed.

## Ideas for further work

- Signed and encrypted exam configuration files
- Webcam snapshots / proctoring
- Teacher-side remote termination of a session
- Per-exam profiles and a database for results
- Automated tests for the whitelist and config logic

## Why I built this

I spent a year studying in Malaysia, where exams were taken in a secure
exam browser. It made testing fair for everyone, and I never had to think
about whether the person next to me was cheating.

When I came back home, my father told me how exams are often held here, and
I realized that in many places they are not fair. Honest students lose out,
and degrees lose their value. I wanted to help change that.

Existing solutions can be complicated to set up, so I decided to build a
simple but working system that universities could start using without much
effort. That is why SecureExam is lightweight and is configured with a single
file (`config.json`). The teacher dashboard is optional, and the exam
browser works on its own.

I plan to study Computer Science and this project was my first step into
system programming and security.
## What I learned

- **GUI development:** building a kiosk-mode desktop app with PyQt6 and an
  embedded web engine
- **Operating system internals:** how Windows low-level keyboard hooks
  (`WH_KEYBOARD_LL`) work, and why some shortcuts like Ctrl+Alt+Del cannot be
  blocked from user mode
- **Concurrency:** running the hook and the network reporter in background
  threads without freezing the interface
- **Client-server communication:** designing a small HTTP API with Flask and
  authenticating requests with an API key
- **Security thinking:** writing a threat model, storing passwords as hashes
  instead of plain text, and being honest about what the system cannot prevent
- **Software engineering:** configuration files, logging, packaging an .exe
  with PyInstaller, and using Git and GitHub
