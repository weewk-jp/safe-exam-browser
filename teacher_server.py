"""
teacher_server.py - live dashboard for the teacher.

Receives events from the exam browsers and shows:
  - which students are online
  - number of warnings per student
  - a live feed of recent events

Install:  pip install flask
Run:      python teacher_server.py
Open:     http://127.0.0.1:5000

The API key must match "api_key" in config.json. Set it via the
EXAM_API_KEY environment variable in real use.
"""

import os
import json
import time
import threading
from pathlib import Path

from flask import Flask, request, jsonify, render_template_string, abort

API_KEY = os.environ.get("EXAM_API_KEY", "change-me")
ONLINE_TIMEOUT = 30            # seconds without any message -> "offline"
EVENTS_FILE = Path("events.jsonl")

app = Flask(__name__)
lock = threading.Lock()
students = {}                  # name -> {"last_seen", "warnings", "events"}
feed = []                      # newest events across all students


@app.post("/api/event")
def receive_event():
    if request.headers.get("X-API-Key") != API_KEY:
        abort(401)

    data = request.get_json(silent=True) or {}
    name = str(data.get("student", "unknown"))[:64]
    level = str(data.get("level", "info"))[:16]
    message = str(data.get("message", ""))[:300]
    now = time.time()

    with lock:
        info = students.setdefault(name, {"last_seen": now, "warnings": 0, "events": []})
        info["last_seen"] = now

        # Heartbeats only update "last_seen" and are not stored.
        if message != "heartbeat":
            if level == "warning":
                info["warnings"] += 1
            entry = {"time": now, "student": name, "level": level, "message": message}
            info["events"] = (info["events"] + [entry])[-200:]
            feed.append(entry)
            del feed[:-100]
            with EVENTS_FILE.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    return jsonify(ok=True)


PAGE = """
<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <meta http-equiv="refresh" content="3">
  <title>SecureExam - Teacher dashboard</title>
  <style>
    body { font-family: Segoe UI, Arial, sans-serif; background:#11111b; color:#cdd6f4; margin:24px; }
    h1 { margin-top:0; } h2 { margin-top:32px; }
    table { border-collapse:collapse; width:100%; }
    th, td { padding:8px 12px; border-bottom:1px solid #313244; text-align:left; }
    .online { color:#a6e3a1; } .offline { color:#6c7086; }
    .warning { color:#f9e2af; } .error { color:#f38ba8; }
    .bad { color:#f38ba8; font-weight:bold; }
  </style>
</head>
<body>
  <h1>SecureExam - Teacher dashboard</h1>

  <h2>Students</h2>
  <table>
    <tr><th>Student</th><th>Status</th><th>Warnings</th><th>Last event</th></tr>
    {% for s in rows %}
    <tr>
      <td>{{ s.name }}</td>
      <td class="{{ 'online' if s.online else 'offline' }}">{{ 'online' if s.online else 'offline' }}</td>
      <td class="{{ 'bad' if s.warnings >= 5 else '' }}">{{ s.warnings }}</td>
      <td>{{ s.last }}</td>
    </tr>
    {% else %}
    <tr><td colspan="4">No students connected yet.</td></tr>
    {% endfor %}
  </table>

  <h2>Live feed</h2>
  <table>
    <tr><th>Time</th><th>Student</th><th>Level</th><th>Message</th></tr>
    {% for e in events %}
    <tr>
      <td>{{ e.time }}</td><td>{{ e.student }}</td>
      <td class="{{ e.level }}">{{ e.level }}</td><td>{{ e.message }}</td>
    </tr>
    {% endfor %}
  </table>
</body>
</html>
"""


@app.get("/")
def dashboard():
    now = time.time()
    with lock:
        rows = []
        for name, info in students.items():
            last = info["events"][-1]["message"] if info["events"] else "-"
            rows.append({
                "name": name,
                "online": now - info["last_seen"] < ONLINE_TIMEOUT,
                "warnings": info["warnings"],
                "last": last,
            })
        rows.sort(key=lambda r: r["warnings"], reverse=True)
        events = [
            {**e, "time": time.strftime("%H:%M:%S", time.localtime(e["time"]))}
            for e in reversed(feed[-50:])
        ]
    return render_template_string(PAGE, rows=rows, events=events)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)