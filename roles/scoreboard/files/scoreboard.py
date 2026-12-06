#!/usr/bin/env python3
"""Scoreboard and flag sheet for the OSCP mock lab (Python 3 standard library only).

Data layout (--data, default /var/lib/scoreboard):
  incoming/attempt.json   dropped by Ansible after every flag run (a new attempt)
  current/attempt.json    the attempt being played
  current/state.json      exam timer and captured flags
  history/<attempt id>/   earlier attempts, kept for comparison

An attempt file holds no flags. Each flag appears only as a salted SHA-256 (to
recognise a submission) and an XOR-sealed description whose key is derived from the
flag itself, so what a flag tests can only be read once it has been captured. The
per-topic totals are shown only after the exam ends, and never per box.
"""
import argparse
import base64
import hashlib
import html
import json
import os
import re
import shutil
import sys
import threading
import time
from collections import Counter
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ID_DOMAIN = b"oscp-mock-id|"     # must match filter_plugins/oscp_flags.py
KEY_DOMAIN = b"oscp-mock-key|"

PRIORITY_LABEL = {
    "low": "Low priority",
    "review": "Review",
    "focus": "Focus",
    "none": "Not measured",
}
PRIORITY_ORDER = ["focus", "review", "low", "none"]

RULES = [
    "Treat it like the real exam: 23 hours 45 minutes, 70 points to pass.",
    "The AD set is assumed breach: start from the credentials shown above.",
    "Metasploit (exploit/auxiliary/post modules, meterpreter) on one target only.",
    "No automated exploitation tools (sqlmap, SQLiPy, auto-exploiters) and no AI assistants.",
    "Only the hosts listed here are in scope (not the scoreboard, the router at .1 or the Proxmox host).",
    "Submit the contents of local.txt / proof.txt and every MOCK{...} string you find:",
    "the MOCK flags are worth 0 points but they are how the flag sheet knows which techniques you used.",
]


# --------------------------------------------------------------------------- crypto ---
def normalise(text):
    """Return the 32-hex core of a submitted flag, or None."""
    s = (text or "").strip().lower()
    m = re.fullmatch(r"mock\{([0-9a-f]{32})\}", s) or re.fullmatch(r"([0-9a-f]{32})", s)
    return m.group(1) if m else None


def flag_hash(core):
    return hashlib.sha256(ID_DOMAIN + core.encode()).hexdigest()


def _keystream(key, length):
    out = bytearray()
    counter = 0
    while len(out) < length:
        out.extend(hashlib.sha256(key + counter.to_bytes(4, "big")).digest())
        counter += 1
    return bytes(out[:length])


def unseal(core, sealed):
    data = base64.b64decode(sealed)
    key = hashlib.sha256(KEY_DOMAIN + core.encode()).digest()
    return json.loads(bytes(a ^ b for a, b in zip(data, _keystream(key, len(data)))).decode())


# ---------------------------------------------------------------------------- utils ---
def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return default


def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, sort_keys=True)
    os.replace(tmp, path)


def safe_id(value):
    return re.sub(r"[^a-z0-9-]", "", str(value or "").lower())[:40] or "attempt"


def utc(ts):
    if ts is None:
        return "-"
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def hm(seconds):
    s = int(max(0, seconds))
    return "%dh %02dm" % (s // 3600, (s % 3600) // 60)


def esc(value):
    return html.escape(str(value), quote=True)


# ---------------------------------------------------------------------------- model ---
def timing(attempt, state, now):
    duration = int(attempt.get("duration_minutes", 1425)) * 60
    started = state.get("started")
    ended = state.get("ended")
    deadline = started + duration if started else None
    if not started:
        phase = "waiting"
    elif ended or now >= deadline:
        phase = "ended"
    else:
        phase = "running"
    end_at = ended if ended else (deadline if phase == "ended" else None)
    return {
        "phase": phase,
        "started": started,
        "deadline": deadline,
        "ended_at": end_at,
        "used": (min(end_at or now, deadline) - started) if started else 0,
        "left": max(0, deadline - now) if phase == "running" else 0,
        "duration": duration,
    }


def topic_index(attempt):
    names, areas = {}, []
    for area in attempt.get("syllabus", {}).get("areas", []):
        areas.append(area)
        for topic in area.get("topics", []):
            names[topic["id"]] = topic["name"]
    return names, areas


def topic_names(attempt, ids):
    names, _ = topic_index(attempt)
    return [names.get(t, t) for t in ids]


def classify(n_exam, got_exam, got_late, n_prac, got_prac, untouched_prac):
    """n_prac counts only practice boxes you captured something on; untouched_prac
    says whether the topic also sits on a practice box you never touched."""
    if n_exam:
        if got_exam >= n_exam:
            return "Demonstrated in the exam set", "low"
        if got_exam:
            return "Demonstrated %d of %d times in the exam set" % (got_exam, n_exam), "review"
        if got_late or got_prac:
            return "Only demonstrated after the time limit or in the practice range", "review"
        return "Missed in the exam set", "focus"
    if n_prac:
        if got_prac >= n_prac:
            return "Demonstrated in the practice range", "low"
        if got_prac:
            return "Partly demonstrated in the practice range", "review"
        return "Not demonstrated on a practice box you worked on", "focus"
    if untouched_prac:
        return "Only on a practice box you did not attempt", "none"
    return "Not assessed by this mock", "none"


def analyse(attempt, state, now):
    """Everything the dashboard and the flag sheet show."""
    t = timing(attempt, state, now)
    records = attempt.get("records", [])
    caps = state.get("captures", {})
    names, areas = topic_index(attempt)

    boxes = sorted(attempt.get("boxes", []),
                   key=lambda b: (b.get("set") != "exam", int(b.get("order", 99)), b["name"]))
    per_box = {b["name"]: {"max": 0, "points": 0, "flags": [], "m_got": 0, "m_total": 0}
               for b in boxes}
    got = {"exam": Counter(), "late": Counter(), "extended": Counter()}
    score = 0
    late_points = 0
    timeline = []

    for rec in records:
        box = per_box.setdefault(rec["box"], {"max": 0, "points": 0, "flags": [],
                                               "m_got": 0, "m_total": 0})
        points = int(rec.get("points", 0))
        box["max"] += points
        cap = caps.get(rec["hash"])
        if rec["kind"] == "milestone":
            box["m_total"] += 1
            box["m_got"] += 1 if cap else 0
        else:
            status = "missing"
            if cap:
                status = "late" if (cap.get("late") and rec["set"] == "exam") else "ok"
            box["flags"].append({"kind": rec["kind"], "points": points, "status": status})
        if not cap:
            continue
        if rec["set"] == "exam":
            if cap.get("late"):
                late_points += points
                bucket = "late"
            else:
                score += points
                box["points"] += points
                bucket = "exam"
        else:
            bucket = "extended"
        for topic in cap.get("topics", []):
            got[bucket][topic] += 1
        timeline.append({
            "at": cap["at"],
            "elapsed": (cap["at"] - t["started"]) if t["started"] else 0,
            "box": rec["box"],
            "kind": rec["kind"],
            "set": rec["set"],
            "points": points,
            "late": bool(cap.get("late")) and rec["set"] == "exam",
            "topics": [names.get(x, x) for x in cap.get("topics", [])],
            "note": cap.get("note", ""),
        })
    timeline.sort(key=lambda e: e["at"])

    assessed = attempt.get("assessed", {})
    n_exam_all = assessed.get("exam", {})
    # Practice boxes count only once you have captured something on them.
    attempted = {r["box"] for r in records if r["set"] == "extended" and caps.get(r["hash"])}
    n_prac_all, untouched = Counter(), set()
    for box, counts in assessed.get("extended", {}).items():
        if box in attempted:
            n_prac_all.update({k: int(v) for k, v in counts.items()})
        else:
            untouched.update(counts)
    practice_attempted = bool(attempted)

    area_rows = []
    for area in areas:
        rows = []
        for topic in area.get("topics", []):
            tid = topic["id"]
            status, priority = classify(int(n_exam_all.get(tid, 0)), got["exam"][tid],
                                        got["late"][tid], n_prac_all[tid],
                                        got["extended"][tid], tid in untouched)
            rows.append({"id": tid, "name": topic["name"], "status": status,
                         "priority": priority})
        measured = {r["priority"] for r in rows if r["priority"] != "none"}
        verdict = next((p for p in PRIORITY_ORDER if p in measured), "none")
        area_rows.append({"id": area["id"], "name": area["name"], "verdict": verdict,
                          "topics": rows})

    pass_mark = int(attempt.get("pass_mark", 70))
    exam_max = sum(int(r.get("points", 0)) for r in records if r["set"] == "exam")
    return {
        "timing": t,
        "boxes": boxes,
        "per_box": per_box,
        "score": score,
        "late_points": late_points,
        "exam_max": exam_max,
        "pass_mark": pass_mark,
        "passed": score >= pass_mark,
        "timeline": timeline,
        "areas": area_rows,
        "practice_attempted": practice_attempted,
        "milestones_submitted": sum(b["m_got"] for b in per_box.values()),
    }


class Board:
    def __init__(self, data_dir):
        self.data = data_dir
        self.lock = threading.Lock()
        for sub in ("incoming", "current", "history"):
            os.makedirs(self._path(sub), exist_ok=True)
        self._install_incoming()
        self.attempt = load_json(self._path("current", "attempt.json"))
        self.state = load_json(self._path("current", "state.json"))
        if self.attempt and not self.state:
            self.state = self._fresh_state(self.attempt)
            save_json(self._path("current", "state.json"), self.state)

    def _path(self, *parts):
        return os.path.join(self.data, *parts)

    @staticmethod
    def _fresh_state(attempt):
        return {"attempt": attempt.get("id"), "started": None, "ended": None, "captures": {}}

    def _install_incoming(self):
        new = self._path("incoming", "attempt.json")
        if not os.path.exists(new):
            return
        attempt = load_json(new)
        current = load_json(self._path("current", "attempt.json"))
        if current:
            dest = self._path("history", safe_id(current.get("id")))
            if os.path.exists(dest):
                dest += "-%d" % int(time.time())
            shutil.move(self._path("current"), dest)
            os.makedirs(self._path("current"))
        os.replace(new, self._path("current", "attempt.json"))
        save_json(self._path("current", "state.json"), self._fresh_state(attempt))

    def _save(self):
        save_json(self._path("current", "state.json"), self.state)

    def snapshot(self):
        with self.lock:
            if not self.attempt:
                return None, None
            return json.loads(json.dumps(self.attempt)), json.loads(json.dumps(self.state))

    def start(self):
        with self.lock:
            if self.attempt and not self.state.get("started"):
                self.state["started"] = time.time()
                self._save()

    def end(self):
        with self.lock:
            if not self.attempt:
                return
            t = timing(self.attempt, self.state, time.time())
            if t["phase"] == "running":
                self.state["ended"] = time.time()
                self._save()

    def submit(self, text):
        """Return (level, message) where level is ok / info / error."""
        core = normalise(text)
        if not core:
            return "error", "That does not look like a flag (32 hex characters, or MOCK{...})."
        with self.lock:
            if not self.attempt:
                return "error", "No attempt is loaded yet."
            now = time.time()
            t = timing(self.attempt, self.state, now)
            if t["phase"] == "waiting":
                return "error", "Start the exam before submitting flags."
            digest = flag_hash(core)
            rec = next((r for r in self.attempt["records"] if r["hash"] == digest), None)
            if rec is None:
                return "error", "Not a valid flag for this attempt."
            label = "%s %s" % (rec["box"], rec["kind"])
            if digest in self.state["captures"]:
                return "info", "Already submitted: %s." % label
            payload = unseal(core, rec["sealed"])
            late = t["phase"] == "ended"
            self.state["captures"][digest] = {
                "at": now,
                "late": late,
                "id": payload.get("id"),
                "topics": payload.get("topics", []),
                "note": payload.get("note", ""),
            }
            self._save()
        points = int(rec.get("points", 0))
        if rec["set"] != "exam":
            extra = "practice range, not scored"
        elif late:
            extra = "after the time limit: not counted toward the score"
        else:
            extra = "+%d points" % points
        topics = ", ".join(topic_names(self.attempt, payload.get("topics", [])))
        return "ok", "Accepted: %s (%s). Demonstrates: %s." % (label, extra, topics or "-")

    def history(self):
        out = []
        root = self._path("history")
        for name in sorted(os.listdir(root)):
            attempt = load_json(os.path.join(root, name, "attempt.json"))
            state = load_json(os.path.join(root, name, "state.json"))
            if not attempt or not state:
                continue
            out.append((name, attempt, state))
        out.sort(key=lambda item: item[1].get("created", ""), reverse=True)
        return out

    def archived(self, name):
        if not re.fullmatch(r"[a-z0-9-]{1,60}", name or ""):
            return None, None
        folder = self._path("history", name)
        attempt = load_json(os.path.join(folder, "attempt.json"))
        state = load_json(os.path.join(folder, "state.json"))
        return attempt, state


# ------------------------------------------------------------------------ rendering ---
CSS = """
body{margin:0;font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;background:#f4f5f7;color:#1f2328}
header{background:#1f2937;color:#fff;padding:14px 32px;display:flex;justify-content:space-between;align-items:center}
header a{color:#cbd5e1;margin-left:18px;text-decoration:none}
header .title{font-weight:600;font-size:18px}
main{max-width:1080px;margin:24px auto;padding:0 20px}
section{background:#fff;border:1px solid #d8dee4;border-radius:8px;padding:18px 22px;margin-bottom:18px}
h1{font-size:22px;margin:0 0 10px}h2{font-size:17px;margin:0 0 12px}h3{font-size:15px;margin:16px 0 8px}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:7px 8px;border-bottom:1px solid #eaeef2;vertical-align:top}
th{font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:#57606a}
code{background:#f6f8fa;padding:1px 5px;border-radius:4px}
.muted{color:#57606a;font-size:13px}.big{font-size:28px;font-weight:700}
.row{display:flex;gap:18px;flex-wrap:wrap}.row>div{flex:1;min-width:220px}
.msg{padding:10px 14px;border-radius:6px;margin-bottom:14px}
.ok{background:#dafbe1;border:1px solid #4ac26b}.info{background:#ddf4ff;border:1px solid #54aeff}.error{background:#ffebe9;border:1px solid #ff8182}
.pill{display:inline-block;padding:1px 8px;border-radius:10px;font-size:12px;margin:1px 2px;border:1px solid #d0d7de;background:#f6f8fa}
.p-ok{background:#dafbe1;border-color:#4ac26b}.p-late{background:#fff8c5;border-color:#d4a72c}.p-missing{color:#57606a}
.v-low{background:#dafbe1;border-color:#4ac26b}.v-review{background:#fff8c5;border-color:#d4a72c}
.v-focus{background:#ffebe9;border-color:#ff8182}.v-none{background:#f6f8fa;color:#57606a}
input[type=text]{padding:8px;width:420px;max-width:100%;font-family:ui-monospace,monospace}
button{padding:8px 16px;border-radius:6px;border:1px solid #1f883d;background:#1f883d;color:#fff;cursor:pointer}
button.secondary{background:#fff;color:#cf222e;border-color:#cf222e}
ul.tight{margin:6px 0;padding-left:20px}
"""

COUNTDOWN_JS = """
<script>
(function(){var el=document.getElementById('countdown');if(!el)return;var d=+el.dataset.deadline*1000,r=0;
function f(n){return String(n).padStart(2,'0')}
function tick(){var s=Math.max(0,Math.floor((d-Date.now())/1000));
el.textContent=Math.floor(s/3600)+'h '+f(Math.floor(s%3600/60))+'m '+f(s%60)+'s';
if(s===0&&!r){r=1;setTimeout(function(){location.reload()},3000);}}
tick();setInterval(tick,1000);})();
</script>
"""


def layout(title, body):
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>%s</title><style>%s</style></head><body>"
        "<header><div class='title'>OSCP mock exam</div><nav>"
        "<a href='/'>Exam</a><a href='/report'>Flag sheet</a><a href='/history'>Past attempts</a>"
        "</nav></header><main>%s</main>%s</body></html>"
    ) % (esc(title), CSS, body, COUNTDOWN_JS)


def flag_pills(info):
    out = []
    for flag in info["flags"]:
        cls = {"ok": "p-ok", "late": "p-late"}.get(flag["status"], "p-missing")
        mark = {"ok": "&#10003;", "late": "&#10003; late"}.get(flag["status"], "&ndash;")
        pts = " %d" % flag["points"] if flag["points"] else ""
        out.append("<span class='pill %s'>%s%s %s</span>" % (cls, esc(flag["kind"]), pts, mark))
    return " ".join(out) or "<span class='muted'>&ndash;</span>"


def box_table(attempt, result, which, show_totals):
    rows = []
    for box in result["boxes"]:
        if box.get("set") != which:
            continue
        info = result["per_box"].get(box["name"], {"flags": [], "m_got": 0, "m_total": 0,
                                                   "points": 0, "max": 0})
        group = {"ad": "AD set", "standalone": "Standalone", "extended": "Practice"}.get(
            box.get("group"), box.get("group", ""))
        milestones = ("%d of %d" % (info["m_got"], info["m_total"])) if show_totals \
            else str(info["m_got"])
        points = ("%d / %d" % (info["points"], info["max"])) if which == "exam" else "-"
        rows.append(
            "<tr><td><b>%s</b><div class='muted'>%s &middot; %s</div></td><td>%s</td>"
            "<td>%s</td><td>%s</td><td>%s</td></tr>" % (
                esc(box["name"]), esc(group), esc(box.get("os", "")),
                "<br>".join("<code>%s</code>" % esc(ip) for ip in box.get("ips", [])),
                flag_pills(info), esc(milestones), esc(points)))
    if not rows:
        return "<p class='muted'>None.</p>"
    return ("<table><tr><th>Box</th><th>Address</th><th>Flags</th><th>MOCK flags</th>"
            "<th>Points</th></tr>%s</table>" % "".join(rows))


def render_dashboard(board, message=None):
    attempt, state = board.snapshot()
    if not attempt:
        return layout("Scoreboard", "<section><h1>No attempt loaded</h1><p>Run the flag step "
                                    "(<code>make build</code> or <code>make reroll</code>).</p></section>")
    result = analyse(attempt, state, time.time())
    t = result["timing"]
    parts = []
    if message:
        parts.append("<div class='msg %s'>%s</div>" % (esc(message[0]), esc(message[1])))

    if t["phase"] == "waiting":
        timer = ("<h2>Ready when you are</h2><p>The clock runs for %s once you start. "
                 "You cannot pause it.</p><form method='post' action='/start'>"
                 "<button type='submit'>Start the exam</button></form>" % hm(t["duration"]))
    elif t["phase"] == "running":
        timer = ("<h2>Time left</h2><div class='big' id='countdown' data-deadline='%d'>%s</div>"
                 "<p class='muted'>Ends %s</p>"
                 "<form method='post' action='/end'><input type='text' name='confirm' "
                 "placeholder='type END to finish early' style='width:220px'> "
                 "<button class='secondary' type='submit'>Finish now</button></form>"
                 % (int(t["deadline"]), hm(t["left"]), utc(t["deadline"])))
    else:
        timer = ("<h2>Exam over</h2><p>Time used: %s. Your <a href='/report'>flag sheet</a> "
                 "is ready. You can keep submitting flags: they are recorded as late and help "
                 "the flag sheet, but do not change the score.</p>" % hm(t["used"]))

    verdict = ""
    if t["phase"] == "ended":
        verdict = "<p><b>%s</b></p>" % ("PASS" if result["passed"] else "Below the pass mark")
    score = ("<h2>Score</h2><div class='big'>%d <span class='muted'>/ %d</span></div>"
             "<p class='muted'>Pass mark %d. MOCK flags submitted: %d.</p>%s"
             % (result["score"], result["exam_max"], result["pass_mark"],
                result["milestones_submitted"], verdict))
    parts.append("<section class='row'><div>%s</div><div>%s</div></section>" % (timer, score))

    if t["phase"] != "waiting":
        parts.append(
            "<section><h2>Submit a flag</h2><form method='post' action='/submit'>"
            "<input type='text' name='flag' autocomplete='off' autofocus "
            "placeholder='contents of local.txt / proof.txt, or MOCK{...}'> "
            "<button type='submit'>Submit</button></form></section>")

    ad = attempt.get("ad_start") or {}
    ad_note = ""
    if ad:
        ad_note = ("<p>AD set (assumed breach): domain <code>%s</code>, user <code>%s</code>, "
                   "password <code>%s</code>.</p>" % (esc(ad.get("domain", "")),
                                                      esc(ad.get("user", "")),
                                                      esc(ad.get("password", ""))))
    show_totals = t["phase"] == "ended"
    parts.append("<section><h2>Exam set</h2>%s%s</section>"
                 % (ad_note, box_table(attempt, result, "exam", show_totals)))
    parts.append("<section><h2>Practice range</h2><p class='muted'>Not scored. Use it after the exam "
                 "to measure topics the exam set does not cover.</p>%s</section>"
                 % box_table(attempt, result, "extended", show_totals))

    if result["timeline"]:
        items = "".join(
            "<tr><td>%s</td><td>%s</td><td>%s%s</td><td>%s</td></tr>" % (
                hm(e["elapsed"]), esc(e["box"]), esc(e["kind"]),
                " <span class='pill p-late'>late</span>" if e["late"] else "",
                esc(", ".join(e["topics"])))
            for e in result["timeline"])
        parts.append("<section><h2>Captured</h2><table><tr><th>After</th><th>Box</th>"
                     "<th>Flag</th><th>Demonstrates</th></tr>%s</table></section>" % items)

    parts.append("<section><h2>Rules (self-enforced)</h2><ul class='tight'>%s</ul>"
                 "<p class='muted'>Attempt %s, flags generated %s.</p></section>"
                 % ("".join("<li>%s</li>" % esc(r) for r in RULES), esc(attempt.get("id")),
                    esc(attempt.get("created", ""))))
    return layout("OSCP mock exam", "".join(parts))


def topics_by_priority(result, priority):
    """[(area name, [topic rows])] for one priority, in syllabus order."""
    out = []
    for area in result["areas"]:
        rows = [r for r in area["topics"] if r["priority"] == priority]
        if rows:
            out.append((area["name"], rows))
    return out


def area_summary(result):
    rows = []
    for area in result["areas"]:
        counts = {p: 0 for p in PRIORITY_ORDER}
        for r in area["topics"]:
            counts[r["priority"]] += 1
        rows.append((area, counts))
    return rows


SHEET_SECTIONS = [
    ("low", "Low priority: you don't need to focus too hard on these",
     "You demonstrated each of these every time this mock measured it."),
    ("review", "Review",
     "Demonstrated, but not every time, only after the time limit, or only in the "
     "practice range."),
    ("focus", "Focus", "Measured and not demonstrated."),
    ("none", "Not measured",
     "No evidence either way: this attempt had nothing for these. Study them from the "
     "syllabus as normal."),
]


def render_sheet_html(attempt, state, result, archived=False):
    t = result["timing"]
    out = []
    title = "Flag sheet" + (" (archived attempt)" if archived else "")
    out.append("<section><h1>%s</h1><div class='row'><div><div class='big'>%d / %d</div>"
               "<p>%s (pass mark %d).</p></div><div><p>Started %s<br>Time used %s<br>"
               "Late points (not counted): %d</p></div></div></section>" % (
                   esc(title), result["score"], result["exam_max"],
                   "PASS" if result["passed"] else "Below the pass mark", result["pass_mark"],
                   utc(t["started"]), hm(t["used"]), result["late_points"]))

    for key, heading, blurb in SHEET_SECTIONS:
        groups = topics_by_priority(result, key)
        body = []
        for area_name, rows in groups:
            items = "".join(
                "<li>%s%s</li>" % (esc(r["name"]), "" if key == "none" else
                                   " <span class='muted'>(%s)</span>" % esc(r["status"]))
                for r in rows)
            body.append("<h3>%s</h3><ul class='tight'>%s</ul>" % (esc(area_name), items))
        out.append("<section><h2><span class='pill v-%s'>%s</span> %s</h2>"
                   "<p class='muted'>%s</p>%s</section>" % (
                       key, PRIORITY_LABEL[key], esc(heading), esc(blurb),
                       "".join(body) or "<p class='muted'>None.</p>"))

    rows = []
    for area, counts in area_summary(result):
        rows.append("<tr><td>%s</td>%s<td><span class='pill v-%s'>%s</span></td></tr>" % (
            esc(area["name"]), "".join("<td>%d</td>" % counts[p] for p in
                                       ("low", "review", "focus", "none")),
            area["verdict"], PRIORITY_LABEL[area["verdict"]]))
    out.append("<section><h2>By area</h2><p class='muted'>Topic counts per label. An area's "
               "label is its weakest measured topic.</p><table><tr><th>Area</th>"
               "<th>Low</th><th>Review</th><th>Focus</th><th>Not measured</th>"
               "<th>Area label</th></tr>%s</table></section>" % "".join(rows))

    out.append("<section><h2>Boxes</h2>%s<h3>Practice range</h3>%s</section>" % (
        box_table(attempt, result, "exam", True), box_table(attempt, result, "extended", True)))

    if result["timeline"]:
        items = "".join(
            "<tr><td>%s</td><td>%s</td><td>%s%s</td><td>%s</td><td>%s</td></tr>" % (
                hm(e["elapsed"]), esc(e["box"]), esc(e["kind"]),
                " <span class='pill p-late'>late</span>" if e["late"] else "",
                e["points"] if e["set"] == "exam" else "-", esc(e["note"]))
            for e in result["timeline"])
        out.append("<section><h2>Timeline</h2><table><tr><th>After</th><th>Box</th><th>Flag</th>"
                   "<th>Points</th><th>What it showed</th></tr>%s</table></section>" % items)

    link = "" if archived else " <a href='/report.md'>Download as Markdown</a>"
    out.append("<section class='muted'>Attempt %s, flags generated %s.%s</section>"
               % (esc(attempt.get("id")), esc(attempt.get("created", "")), link))
    return layout(title, "".join(out))


def render_sheet_markdown(attempt, state, result):
    t = result["timing"]
    lines = [
        "# OSCP mock exam - flag sheet",
        "",
        "Attempt `%s` (flags generated %s)" % (attempt.get("id"), attempt.get("created", "")),
        "",
        "- Score: **%d / %d** (pass mark %d): **%s**" % (
            result["score"], result["exam_max"], result["pass_mark"],
            "PASS" if result["passed"] else "below the pass mark"),
        "- Started %s, time used %s" % (utc(t["started"]), hm(t["used"])),
        "- Late points (not counted): %d" % result["late_points"],
    ]
    for key, heading, blurb in SHEET_SECTIONS:
        lines += ["", "## %s" % heading, "", "_%s_" % blurb, ""]
        groups = topics_by_priority(result, key)
        if not groups:
            lines.append("None.")
        for area_name, rows in groups:
            lines.append("**%s**" % area_name)
            for r in rows:
                lines.append("- %s" % r["name"] if key == "none" else
                             "- %s (%s)" % (r["name"], r["status"]))
            lines.append("")
    lines += ["", "## By area", "", "| Area | Low | Review | Focus | Not measured | Area label |",
              "|---|---|---|---|---|---|"]
    for area, counts in area_summary(result):
        lines.append("| %s | %d | %d | %d | %d | %s |" % (
            area["name"], counts["low"], counts["review"], counts["focus"], counts["none"],
            PRIORITY_LABEL[area["verdict"]]))
    lines += ["", "## Timeline", "", "| After | Box | Flag | Points | What it showed |",
              "|---|---|---|---|---|"]
    for e in result["timeline"]:
        lines.append("| %s | %s | %s%s | %s | %s |" % (
            hm(e["elapsed"]), e["box"], e["kind"], " (late)" if e["late"] else "",
            e["points"] if e["set"] == "exam" else "-", e["note"].replace("|", "/")))
    return "\n".join(lines) + "\n"


def render_history(board):
    rows = []
    for name, attempt, state in board.history():
        result = analyse(attempt, state, time.time())
        rows.append("<tr><td><a href='/history/%s'>%s</a></td><td>%s</td><td>%s</td>"
                    "<td>%d / %d</td><td>%s</td></tr>" % (
                        esc(name), esc(attempt.get("id")), esc(attempt.get("created", "")),
                        utc(state.get("started")), result["score"], result["exam_max"],
                        "PASS" if result["passed"] else "-"))
    body = ("<section><h1>Past attempts</h1>%s</section>" % (
        "<table><tr><th>Attempt</th><th>Generated</th><th>Started</th><th>Score</th>"
        "<th>Result</th></tr>%s</table>" % "".join(rows) if rows else
        "<p class='muted'>None yet. An attempt is archived when new flags are rolled.</p>"))
    return layout("Past attempts", body)


# --------------------------------------------------------------------------- server ---
class Handler(BaseHTTPRequestHandler):
    board = None
    server_version = "scoreboard"
    sys_version = ""

    def log_message(self, fmt, *args):  # quiet
        pass

    def _send(self, code, body, ctype="text/html; charset=utf-8", extra=None):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _redirect(self, where):
        self.send_response(303)
        self.send_header("Location", where)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _form(self):
        length = min(int(self.headers.get("Content-Length") or 0), 8192)
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        return {k: v[0] for k, v in parse_qs(raw).items()}

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path = urlparse(self.path).path
        board = self.board
        if path == "/":
            return self._send(200, render_dashboard(board))
        if path == "/healthz":
            attempt, _ = board.snapshot()
            return self._send(200, json.dumps({"attempt": attempt.get("id") if attempt else None}),
                              "application/json")
        if path in ("/report", "/report.md"):
            attempt, state = board.snapshot()
            if not attempt:
                return self._redirect("/")
            result = analyse(attempt, state, time.time())
            if result["timing"]["phase"] != "ended":
                body = ("<section><h1>Flag sheet</h1><p>The flag sheet opens when the exam "
                        "ends (time runs out, or you finish early on the exam page).</p>"
                        "</section>")
                return self._send(200, layout("Flag sheet", body))
            if path == "/report.md":
                return self._send(200, render_sheet_markdown(attempt, state, result),
                                  "text/markdown; charset=utf-8",
                                  {"Content-Disposition":
                                   "attachment; filename=flag-sheet-%s.md" % safe_id(attempt.get("id"))})
            return self._send(200, render_sheet_html(attempt, state, result))
        if path == "/history":
            return self._send(200, render_history(board))
        match = re.fullmatch(r"/history/([a-z0-9-]{1,60})", path)
        if match:
            attempt, state = board.archived(match.group(1))
            if not attempt or not state:
                return self._send(404, layout("Not found", "<section>Not found.</section>"))
            result = analyse(attempt, state, time.time())
            return self._send(200, render_sheet_html(attempt, state, result, archived=True))
        return self._send(404, layout("Not found", "<section>Not found.</section>"))

    def do_POST(self):
        path = urlparse(self.path).path
        form = self._form()
        if path == "/start":
            self.board.start()
            return self._redirect("/")
        if path == "/end":
            if form.get("confirm", "").strip().upper() == "END":
                self.board.end()
                return self._redirect("/report")
            return self._send(200, render_dashboard(
                self.board, ("error", "Type END in the box to finish the exam early.")))
        if path == "/submit":
            return self._send(200, render_dashboard(self.board, self.board.submit(form.get("flag"))))
        return self._send(404, layout("Not found", "<section>Not found.</section>"))


def serve(data_dir, host, port):
    Handler.board = Board(data_dir)
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    print("scoreboard listening on %s:%d" % (host, port), flush=True)
    httpd.serve_forever()


def main(argv=None):
    parser = argparse.ArgumentParser(description="OSCP mock lab scoreboard")
    parser.add_argument("--data", default="/var/lib/scoreboard")
    sub = parser.add_subparsers(dest="cmd")
    p_serve = sub.add_parser("serve", help="run the web scoreboard")
    p_serve.add_argument("--host", default="0.0.0.0")
    p_serve.add_argument("--port", type=int, default=80)
    p_report = sub.add_parser("report", help="print the current flag sheet as Markdown")
    p_report.add_argument("--force", action="store_true", help="even if the exam is still running")
    args = parser.parse_args(argv)

    if args.cmd == "serve":
        serve(args.data, args.host, args.port)
        return 0
    if args.cmd == "report":
        attempt = load_json(os.path.join(args.data, "current", "attempt.json"))
        state = load_json(os.path.join(args.data, "current", "state.json"))
        if not attempt or not state:
            print("no attempt loaded", file=sys.stderr)
            return 1
        result = analyse(attempt, state, time.time())
        if result["timing"]["phase"] != "ended" and not args.force:
            print("the exam has not ended (use --force)", file=sys.stderr)
            return 1
        sys.stdout.write(render_sheet_markdown(attempt, state, result))
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
