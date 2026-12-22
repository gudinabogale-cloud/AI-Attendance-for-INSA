"""
INSA AI Face-Recognition Attendance System
==========================================
Clean rewrite — no legacy bugs.
"""
import csv, hashlib, json, os, secrets, threading, time, smtplib, queue
from datetime import datetime, timedelta, date
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
import cv2, face_recognition, numpy as np
from flask import Flask, Response, jsonify, render_template, request, send_file, make_response

# ── Voice engine (runs in its own thread to avoid blocking) ──
_voice_q = queue.Queue()

def _voice_worker():
    try:
        import pyttsx3
        engine = pyttsx3.init()
        engine.setProperty('rate', 160)
        while True:
            msg = _voice_q.get()
            if msg is None: break
            try:
                engine.say(msg)
                engine.runAndWait()
            except Exception:
                pass
    except Exception:
        pass  # voice unavailable — degrade gracefully

threading.Thread(target=_voice_worker, daemon=True, name="voice").start()

def speak(msg):
    """Non-blocking voice notification."""
    try:
        _voice_q.put_nowait(msg)
    except Exception:
        pass

# ── paths ────────────────────────────────────────────────────
BASE        = Path(__file__).parent
DATASET     = BASE / "dataset"
ATTENDANCE  = BASE / "attendance"
TRAINER     = BASE / "trainer"
USERS_FILE  = BASE / "users.json"
ADMIN_FILE  = BASE / "admin.json"
SECRET_FILE = BASE / "secret.key"
ATT_CSV     = ATTENDANCE / "attendance.csv"
PROFILE_PICS = BASE / "static" / "profile_pics"

for d in (DATASET, ATTENDANCE, TRAINER, PROFILE_PICS):
    d.mkdir(parents=True, exist_ok=True)

# ── Email config (stored in email_config.json) ───────────────
EMAIL_CFG_FILE = BASE / "email_config.json"

def read_email_cfg():
    if EMAIL_CFG_FILE.exists():
        return json.loads(EMAIL_CFG_FILE.read_text(encoding="utf-8"))
    return {"smtp_host":"smtp.gmail.com","smtp_port":587,"sender_email":"",
            "sender_password":"","enabled":False}

def save_email_cfg(cfg):
    EMAIL_CFG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")

def send_email(to_addr: str, subject: str, html_body: str) -> tuple:
    """Send HTML email. Returns (True, '') on success, (False, error_msg) on failure."""
    cfg = read_email_cfg()
    if not cfg.get("enabled"):
        return False, "Email notifications are disabled. Enable in Admin > Settings > Email Settings."
    if not cfg.get("sender_email"):
        return False, "Sender email not configured. Set it in Admin > Settings > Email Settings."
    if not cfg.get("sender_password"):
        return False, "Email password not configured. Set it in Admin > Settings > Email Settings."
    try:
        msg = MIMEMultipart("alternative")
        msg["From"]    = cfg["sender_email"]
        msg["To"]      = to_addr
        msg["Subject"] = subject
        msg.attach(MIMEText(html_body, "html"))
        with smtplib.SMTP(cfg.get("smtp_host","smtp.gmail.com"),
                          int(cfg.get("smtp_port",587)), timeout=20) as s:
            s.ehlo()
            s.starttls()
            s.ehlo()
            s.login(cfg["sender_email"], cfg["sender_password"])
            s.sendmail(cfg["sender_email"], to_addr, msg.as_string())
        print(f"[EMAIL] Sent to {to_addr}: {subject}")
        return True, ""
    except smtplib.SMTPAuthenticationError:
        msg2 = "Authentication failed. For Gmail: use an App Password (not your login password). Google Account → Security → App Passwords."
        print(f"[EMAIL] Auth error: {msg2}")
        return False, msg2
    except smtplib.SMTPException as e:
        print(f"[EMAIL] SMTP error: {e}")
        return False, f"SMTP error: {str(e)}"
    except Exception as e:
        print(f"[EMAIL] Error: {e}")
        return False, str(e)

def send_registration_email(name: str, roll: str, dept: str, email: str):
    """Welcome email sent right after registration."""
    if not email: return
    html = f"""
    <div style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto;background:#f8fafc;padding:30px;border-radius:12px">
      <div style="background:linear-gradient(135deg,#1e3a8a,#3b82f6);padding:24px;border-radius:10px;text-align:center;margin-bottom:24px">
        <h1 style="color:#fff;margin:0;font-size:24px">Welcome to INSA Attendance System</h1>
        <p style="color:rgba(255,255,255,.8);margin:8px 0 0">Information Network Security Administration</p>
      </div>
      <h2 style="color:#1e293b">Hello {name}! 👋</h2>
      <p style="color:#475569">Your account has been successfully registered.</p>
      <div style="background:#fff;border-radius:10px;padding:20px;border:1px solid #e2e8f0;margin:20px 0">
        <table style="width:100%;border-collapse:collapse;font-size:14px">
          <tr><td style="padding:8px 0;color:#64748b">Full Name</td><td style="font-weight:700;color:#1e293b">{name}</td></tr>
          <tr><td style="padding:8px 0;color:#64748b">Employee ID</td><td style="font-weight:700;color:#1e293b">{roll}</td></tr>
          <tr><td style="padding:8px 0;color:#64748b">Department</td><td style="font-weight:700;color:#1e293b">{dept or '—'}</td></tr>
          <tr><td style="padding:8px 0;color:#64748b">Registered On</td><td style="font-weight:700;color:#1e293b">{datetime.now().strftime('%d %B %Y at %H:%M')}</td></tr>
        </table>
      </div>
      <div style="background:#dcfce7;border-radius:8px;padding:14px;border-left:4px solid #22c55e">
        <b style="color:#15803d">✅ You can now:</b>
        <ul style="color:#166534;margin:8px 0;padding-left:20px">
          <li>Go to <b>http://localhost:5000</b> and login</li>
          <li>Click <b>Take Attendance</b> and look at the camera</li>
          <li>Your face will be recognized automatically</li>
        </ul>
      </div>
      <p style="color:#94a3b8;font-size:12px;margin-top:24px;text-align:center">INSA AI Attendance System · Jimma Institute of Technology</p>
    </div>"""
    threading.Thread(
        target=lambda: send_email(email, f"Welcome to INSA Attendance — {name}", html),
        daemon=True
    ).start()

def send_weekly_report_email(name: str, email: str):
    """Send weekly attendance report to employee."""
    if not email: return
    today    = date.today()
    # Find last Monday
    mon = today - timedelta(days=today.weekday())
    week_days = [mon + timedelta(days=i) for i in range(7)]
    recs = get_records(name=name)
    present_dates = {r["Date"] for r in recs}
    rows_html = ""
    present_wk = absent_wk = bonus_wk = 0
    for d in week_days:
        ds     = d.strftime("%Y-%m-%d")
        dow    = d.weekday()   # 0=Mon … 6=Sun
        label  = d.strftime("%A, %d %b")
        if dow >= 5:  # weekend
            if ds in present_dates:
                status = "⭐ Bonus"
                color  = "#fef9c3"; tc = "#a16207"
                bonus_wk += 1
            else:
                status = "🏖️ Weekend"
                color  = "#f1f5f9"; tc = "#94a3b8"
        else:
            if ds in present_dates:
                status = "✅ Present"
                color  = "#dcfce7"; tc = "#15803d"
                present_wk += 1
            elif d > today:
                status = "⏳ Future"
                color  = "#f1f5f9"; tc = "#94a3b8"
            else:
                status = "❌ Absent"
                color  = "#fee2e2"; tc = "#b91c1c"
                absent_wk += 1
        rows_html += f'<tr><td style="padding:8px 12px;color:#1e293b">{label}</td><td style="padding:8px 12px;background:{color};color:{tc};font-weight:700;border-radius:6px">{status}</td></tr>'
    work_days = 5
    rate = round(present_wk / work_days * 100) if work_days else 0
    html = f"""
    <div style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto;background:#f8fafc;padding:30px;border-radius:12px">
      <div style="background:linear-gradient(135deg,#1e3a8a,#3b82f6);padding:24px;border-radius:10px;text-align:center;margin-bottom:24px">
        <h1 style="color:#fff;margin:0;font-size:22px">Weekly Attendance Report</h1>
        <p style="color:rgba(255,255,255,.8);margin:8px 0 0">{mon.strftime('%d %b')} — {(mon+timedelta(6)).strftime('%d %b %Y')}</p>
      </div>
      <h2 style="color:#1e293b">Hi {name},</h2>
      <p style="color:#475569">Here is your attendance summary for the week:</p>
      <div style="display:grid;grid-template-columns:1fr 1fr 1fr 1fr;gap:12px;margin:20px 0;text-align:center">
        <div style="background:#dcfce7;border-radius:8px;padding:14px"><div style="font-size:28px;font-weight:900;color:#15803d">{present_wk}</div><div style="font-size:12px;color:#166534">Present</div></div>
        <div style="background:#fee2e2;border-radius:8px;padding:14px"><div style="font-size:28px;font-weight:900;color:#b91c1c">{absent_wk}</div><div style="font-size:12px;color:#991b1b">Absent</div></div>
        <div style="background:#fef9c3;border-radius:8px;padding:14px"><div style="font-size:28px;font-weight:900;color:#a16207">{bonus_wk}</div><div style="font-size:12px;color:#92400e">Bonus Days</div></div>
        <div style="background:#dbeafe;border-radius:8px;padding:14px"><div style="font-size:28px;font-weight:900;color:#1d4ed8">{rate}%</div><div style="font-size:12px;color:#1e40af">Rate</div></div>
      </div>
      <table style="width:100%;border-collapse:collapse;font-size:14px;border-radius:8px;overflow:hidden">
        <thead><tr style="background:#1e3a8a"><th style="padding:10px 12px;color:#fff;text-align:left">Day</th><th style="padding:10px 12px;color:#fff;text-align:left">Status</th></tr></thead>
        <tbody>{rows_html}</tbody>
      </table>
      <p style="color:#94a3b8;font-size:12px;margin-top:24px;text-align:center">INSA AI Attendance · This report is auto-generated every Saturday</p>
    </div>"""
    threading.Thread(
        target=lambda: send_email(email, f"Weekly Report — {name} — w/c {mon.strftime('%d %b %Y')}", html),
        daemon=True
    ).start()

# ── Weekly report scheduler (runs every Saturday 08:00) ──────
def _weekly_scheduler():
    while True:
        now = datetime.now()
        # Saturday = weekday 5
        days_to_sat = (5 - now.weekday()) % 7
        if days_to_sat == 0 and now.hour >= 8:
            days_to_sat = 7  # already past trigger today, wait for next week
        target = now.replace(hour=8, minute=0, second=0, microsecond=0) + timedelta(days=days_to_sat)
        wait   = (target - datetime.now()).total_seconds()
        time.sleep(max(60, wait))
        # Send to all users with email
        for u in read_users():
            if u.get("email"):
                send_weekly_report_email(u["name"], u["email"])

threading.Thread(target=_weekly_scheduler, daemon=True, name="weekly_email").start()

# ── Flask ────────────────────────────────────────────────────
app = Flask(__name__)
if SECRET_FILE.exists():
    app.secret_key = SECRET_FILE.read_bytes()
else:
    app.secret_key = secrets.token_bytes(32)
    SECRET_FILE.write_bytes(app.secret_key)

# ── Admin setup ──────────────────────────────────────────────
def _hash(pw): return hashlib.sha256(pw.encode()).hexdigest()

if not ADMIN_FILE.exists():
    ADMIN_FILE.write_text(
        json.dumps({"username":"admin","password_hash":_hash("admin123")}, indent=2))

# ── Sessions ─────────────────────────────────────────────────
_sessions = {}
_sess_lock = threading.Lock()

def new_token(name, role):
    tok = secrets.token_hex(32)
    with _sess_lock:
        _sessions[tok] = {"name":name,"role":role,"exp":datetime.now()+timedelta(hours=10)}
    return tok

def get_sess(tok):
    with _sess_lock:
        s = _sessions.get(tok)
    return s if s and datetime.now() < s["exp"] else None

def auth(r=None):
    h = request.headers.get("Authorization","")
    if not h.startswith("Bearer "): return None
    s = get_sess(h[7:])
    if not s: return None
    if r and s["role"] != r: return None
    return s

def unauth(): return jsonify({"success":False,"message":"Unauthorized"}), 401

# ── Users ────────────────────────────────────────────────────
def read_users():
    return json.loads(USERS_FILE.read_text(encoding="utf-8")) if USERS_FILE.exists() else []

def write_users(u):
    USERS_FILE.write_text(json.dumps(u, indent=2, ensure_ascii=False))

def find_user(name=None, roll=None):
    for u in read_users():
        if name and u.get("name") == name: return u
        if roll and u.get("roll") == roll: return u
    return None

# ── Attendance CSV (single file) ─────────────────────────────
_att_lock = threading.Lock()
ATT_FIELDS = ["Name","Roll","Department","Date","Time","Status"]

def _ensure_header():
    if not ATT_CSV.exists():
        with ATT_CSV.open("w", newline="", encoding="utf-8-sig") as f:
            csv.DictWriter(f, fieldnames=ATT_FIELDS).writeheader()

def mark_attendance(name, roll=""):
    _ensure_header()
    u = find_user(name=name) or {}
    dept = u.get("department", u.get("sector",""))
    today  = datetime.now().strftime("%Y-%m-%d")
    time_  = datetime.now().strftime("%H:%M:%S")
    # Determine if weekday or weekend (bonus)
    dow    = datetime.now().weekday()  # 0=Mon, 6=Sun
    status = "Bonus" if dow >= 5 else "Present"
    with _att_lock:
        with ATT_CSV.open("a", newline="", encoding="utf-8-sig") as f:
            csv.DictWriter(f, fieldnames=ATT_FIELDS).writerow({
                "Name":name, "Roll":roll, "Department":dept,
                "Date":today, "Time":time_, "Status":status
            })
    # Voice notification
    speak(f"Welcome, {name}. Attendance marked successfully.")

def get_records(start="", end="", name="", dept=""):
    _ensure_header()
    rows = []
    with _att_lock:
        with ATT_CSV.open(encoding="utf-8-sig", errors="replace") as f:
            for r in csv.DictReader(f):
                if start and r.get("Date","") < start: continue
                if end   and r.get("Date","") > end:   continue
                if name  and r.get("Name","") != name: continue
                if dept  and r.get("Department","") != dept: continue
                rows.append(r)
    return rows

def already_today(name):
    today = datetime.now().strftime("%Y-%m-%d")
    return bool(get_records(start=today, end=today, name=name))

def roll_for(name):
    u = find_user(name=name)
    return u.get("roll","") if u else ""

# ── AI Model ─────────────────────────────────────────────────
THRESHOLD = 0.52
_model_lock = threading.Lock()
_encodings = []
_names = []

def load_model():
    global _encodings, _names
    p = TRAINER / "encodings.npy"
    if not p.exists():
        # Also check old path
        p2 = BASE / "encodings.npy"
        if p2.exists():
            import shutil; shutil.copy(p2, p)
        else:
            return 0
    data = np.load(str(p), allow_pickle=True).item()
    with _model_lock:
        _encodings = list(data.get("encodings", []))
        _names     = list(data.get("names", []))
    return len(_encodings)

def recognize(frame):
    small = cv2.resize(frame, (0,0), fx=0.5, fy=0.5)
    rgb   = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
    locs  = face_recognition.face_locations(rgb, model="hog")
    encs  = face_recognition.face_encodings(rgb, locs)
    with _model_lock:
        enc_snap  = list(_encodings)
        name_snap = list(_names)
    out = []
    for enc, (t,r,b,l) in zip(encs, locs):
        name, conf = "Unknown", 0.0
        if enc_snap:
            dists = face_recognition.face_distance(enc_snap, enc)
            best  = int(np.argmin(dists))
            if dists[best] <= THRESHOLD:
                name = name_snap[best]
                conf = round((1 - float(dists[best])) * 100, 1)
        out.append({"name":name,"conf":conf,"box":[t*2,r*2,b*2,l*2]})
    return out

# ── Camera ───────────────────────────────────────────────────
_frame_lock = threading.Lock()
_latest_jpg = None
_cam_ok     = False
_state_lock = threading.Lock()
_last_recs  = []
_att_active = False
_pending    = {}
_marked_today = set()
_cap_lock   = threading.Lock()
_cap_name   = None
_cap_target = 0
_cap_count  = 0
_self_lock  = threading.Lock()
_self_name  = None
_self_hits  = 0
_self_done  = False
_clients    = 0
_cli_lock   = threading.Lock()

def open_cam():
    for idx in [0,1,2]:
        try:
            cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
            if cap.isOpened():
                ok,fr = cap.read()
                if ok and fr is not None:
                    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
                    return cap
            cap.release()
        except: pass
    for idx in [0,1,2]:
        try:
            cap = cv2.VideoCapture(idx)
            if cap.isOpened():
                ok,fr = cap.read()
                if ok and fr is not None:
                    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
                    return cap
            cap.release()
        except: pass
    return None

def cam_thread():
    global _latest_jpg, _cam_ok, _last_recs, _att_active, _pending, _marked_today
    global _cap_name, _cap_count, _self_name, _self_hits, _self_done, _clients
    cap = None
    last_rec = 0.0
    recs = []
    while True:
        if cap is None:
            cap = open_cam()
            if cap is None: _cam_ok = False; time.sleep(5); continue
            _cam_ok = True
        ok, frame = cap.read()
        if not ok or frame is None:
            cap.release(); cap = None; _cam_ok = False; time.sleep(2); continue

        now = time.time()
        if now - last_rec >= 2.0 and _encodings:
            last_rec = now
            recs = recognize(frame)
            with _state_lock: _last_recs = recs

            # auto-mark (admin mode)
            with _state_lock:
                if _att_active:
                    for r in recs:
                        if r["name"] == "Unknown": continue
                        n = r["name"]
                        _pending[n] = _pending.get(n,0)+1
                        if _pending[n] >= 3 and n not in _marked_today:
                            _marked_today.add(n)
                            mark_attendance(n, roll_for(n))

            # self-attendance
            with _self_lock:
                sn = _self_name
            if sn:
                if any(r["name"] == sn for r in recs):
                    with _self_lock:
                        _self_hits += 1
                        if _self_hits >= 3 and not _self_done:
                            _self_done = True
                            mark_attendance(sn, roll_for(sn))
                else:
                    with _self_lock: _self_hits = 0

        # capture for registration
        with _cap_lock:
            cn, ct, cc = _cap_name, _cap_target, _cap_count
        if cn and cc < ct:
            rgb_f = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            locs  = face_recognition.face_locations(rgb_f, model="hog")
            if locs:
                t,ri,b,l = max(locs, key=lambda x:(x[2]-x[0])*(x[1]-x[3]))
                pad = 20
                crop = frame[max(0,t-pad):b+pad, max(0,l-pad):ri+pad]
                sd = DATASET/cn; sd.mkdir(exist_ok=True)
                n  = len(list(sd.glob("*.jpg")))+1
                cv2.imwrite(str(sd/f"{n}.jpg"), crop)
                with _cap_lock:
                    _cap_count += 1
                    if _cap_count >= ct: _cap_name = None

        # draw + encode only when stream has clients
        with _cli_lock: has_clients = _clients > 0
        if has_clients:
            for r in recs:
                t,ri,b,l = r["box"]
                col = (0,220,100) if r["name"]!="Unknown" else (0,60,230)
                cv2.rectangle(frame,(l,t),(ri,b),col,2)
                lbl = f"{r['name']} {r['conf']}%" if r["name"]!="Unknown" else "Unknown"
                cv2.rectangle(frame,(l,b),(ri,b+26),col,-1)
                cv2.putText(frame,lbl,(l+4,b+19),cv2.FONT_HERSHEY_SIMPLEX,0.62,(255,255,255),2)
            _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY,80])
            with _frame_lock: _latest_jpg = buf.tobytes()
        time.sleep(0.033)

def mjpeg():
    global _clients
    with _cli_lock: _clients += 1
    try:
        while True:
            with _frame_lock: jpg = _latest_jpg
            if jpg:
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpg + b"\r\n"
            time.sleep(0.04)
    finally:
        with _cli_lock: _clients = max(0, _clients-1)

# ── SECTORS ──────────────────────────────────────────────────
SECTORS = [
    {"id":"hr",         "name":"Human Resources"},
    {"id":"finance",    "name":"Finance & Budget"},
    {"id":"ict",        "name":"ICT & Systems"},
    {"id":"security",   "name":"Information Security"},
    {"id":"legal",      "name":"Legal & Compliance"},
    {"id":"operations", "name":"Operations & Logistics"},
    {"id":"planning",   "name":"Planning & Strategy"},
    {"id":"audit",      "name":"Internal Audit"},
    {"id":"pr",         "name":"Public Relations"},
    {"id":"training",   "name":"Training & Development"},
    {"id":"it_support", "name":"IT Support"},
    {"id":"management", "name":"Management & Executive"},
]

# ════════════════════════════════════════════════════════════
# ROUTES
# ════════════════════════════════════════════════════════════
@app.route("/")
def index(): return render_template("index.html")

@app.route("/video_feed")
def video_feed():
    return Response(mjpeg(), mimetype="multipart/x-mixed-replace; boundary=frame")

@app.route("/api/sectors")
def api_sectors(): return jsonify(SECTORS)

# ── Auth ─────────────────────────────────────────────────────
@app.route("/api/login", methods=["POST"])
def api_login():
    d = request.get_json(silent=True) or {}
    if d.get("username"):
        adm = json.loads(ADMIN_FILE.read_text())
        if d["username"]==adm["username"] and _hash(d.get("password",""))==adm["password_hash"]:
            return jsonify({"success":True,"role":"admin","name":"Administrator","token":new_token("admin","admin")})
        return jsonify({"success":False,"message":"Wrong username or password"}), 401
    name = (d.get("name") or "").strip()
    roll = (d.get("roll") or "").strip()
    if not name or not roll:
        return jsonify({"success":False,"message":"Name and ID required"}), 400
    u = find_user(name=name)
    if not u: return jsonify({"success":False,"message":"Name not found. Ask admin to register you."}), 404
    if u.get("roll","").strip() != roll:
        return jsonify({"success":False,"message":"ID number does not match."}), 401
    return jsonify({"success":True,"role":u.get("role","employee"),"name":name,"token":new_token(name,u.get("role","employee"))})

@app.route("/api/register", methods=["POST"])
def api_register():
    d = request.get_json(silent=True) or {}
    name = (d.get("name") or "").strip()
    roll = (d.get("roll") or "").strip()
    if not name or not roll:
        return jsonify({"success":False,"message":"Name and ID required"}), 400
    users = read_users()
    if any(u["name"]==name for u in users):
        return jsonify({"success":False,"message":f"'{name}' already registered. Please login."}), 400
    if any(u.get("roll","").strip()==roll for u in users):
        return jsonify({"success":False,"message":f"ID '{roll}' already in use."}), 400
    users.append({"name":name,"roll":roll,"role":d.get("role","employee"),
                  "department":d.get("department",d.get("sector","")),"sector":d.get("sector",""),
                  "phone":d.get("phone",""),"source":"self-registered"})
    write_users(users)
    # Voice welcome + registration email
    speak(f"Welcome {name}. Your account has been created. Please look at the camera to capture your face.")
    send_registration_email(name, roll, d.get("department",d.get("sector","")), d.get("email",""))
    return jsonify({"success":True,"message":f"Welcome {name}!","token":new_token(name,d.get("role","employee")),"role":d.get("role","employee"),"name":name})

@app.route("/api/logout", methods=["POST"])
def api_logout():
    h = request.headers.get("Authorization","")
    if h.startswith("Bearer "):
        with _sess_lock: _sessions.pop(h[7:], None)
    return jsonify({"success":True})

@app.route("/api/check-auth")
def api_check_auth():
    s = auth()
    if not s: return jsonify({"ok":False}), 401
    return jsonify({"ok":True,"name":s["name"],"role":s["role"]})

# ── Status ───────────────────────────────────────────────────
@app.route("/api/status")
def api_status():
    s = auth()
    if not s: return unauth()
    with _state_lock: recs = list(_last_recs); active = _att_active
    with _cap_lock:
        cap_info = {"name":_cap_name,"count":_cap_count,"target":_cap_target} if _cap_name else None
    with _self_lock:
        self_info = {"name":_self_name,"hits":_self_hits,"done":_self_done} if _self_name else None
    today = datetime.now().strftime("%Y-%m-%d")
    marked = [r["Name"] for r in get_records(start=today,end=today)]
    return jsonify({"camera":_cam_ok,"model":len(_encodings)>0,"faces":len(_encodings),
                    "people":len(set(_names)),"active":active,"recognized":recs,
                    "marked_today":sorted(set(marked)),"capture":cap_info,"self_att":self_info})

# ── Student routes ───────────────────────────────────────────
@app.route("/api/my/profile")
def my_profile():
    s = auth()
    if not s: return unauth()
    u = dict(find_user(name=s["name"]) or {})
    d = DATASET/s["name"]
    u["images"] = len(list(d.glob("*.jpg"))) if d.exists() else 0
    recs = get_records(name=s["name"])
    days = sorted({r["Date"] for r in recs})
    u["present_days"] = len(days)
    u["total_days"]   = len(days)
    u["rate"]         = round(len(days)/len(days)*100,1) if days else 0
    u["marked_today"] = already_today(s["name"])
    return jsonify(u)

@app.route("/api/my/profile", methods=["PUT"])
def my_profile_update():
    s = auth()
    if not s: return unauth()
    d = request.get_json(silent=True) or {}
    users = read_users()
    for u in users:
        if u["name"] == s["name"]:
            for f in ("department","sector","phone","email","bio"):
                if f in d: u[f] = str(d[f])[:200]
            break
    write_users(users)
    return jsonify({"success":True})

@app.route("/api/my/attendance")
def my_attendance():
    s = auth()
    if not s: return unauth()
    recs = get_records(name=s["name"])
    present_set = {r["Date"] for r in recs}
    bonus_set   = {r["Date"] for r in recs if r.get("Status","Present") == "Bonus"}

    # Build full calendar — always show from 1st of previous month → today
    today = date.today()
    # Start from 1st of previous month for context
    if today.month == 1:
        start = date(today.year - 1, 12, 1)
    else:
        start = date(today.year, today.month - 1, 1)
    summary = {}
    pres = absent = bonus = 0
    cur = start
    while cur <= today:
        ds  = cur.strftime("%Y-%m-%d")
        dow = cur.weekday()
        if dow >= 5:                        # Saturday / Sunday
            if ds in present_set:
                summary[ds] = "bonus"; bonus += 1
            else:
                summary[ds] = "weekend"
        else:                               # Monday – Friday
            if ds in present_set:
                summary[ds] = "present"; pres += 1
            else:
                summary[ds] = "absent"; absent += 1
        cur += timedelta(days=1)

    work_days = pres + absent
    rate = round(pres / work_days * 100, 1) if work_days else 0
    u = find_user(name=s["name"]) or {}
    return jsonify({"records":recs,"daily":summary,"present":pres,"absent":absent,
                    "bonus":bonus,"total":work_days,"rate":rate,
                    "marked_today":already_today(s["name"]),
                    "roll":u.get("roll",""), "email":u.get("email","")})

@app.route("/api/my/photo")
def my_photo():
    s = auth()
    if not s: return unauth()
    # custom uploaded pic
    cp = PROFILE_PICS/f"{s['name']}.jpg"
    if cp.exists(): return send_file(str(cp), mimetype="image/jpeg")
    # face dataset
    d = DATASET/s["name"]
    if d.exists():
        imgs = sorted(d.glob("*.jpg"))
        if imgs: return send_file(str(imgs[0]), mimetype="image/jpeg")
    # SVG avatar
    ini = "".join(w[0].upper() for w in s["name"].split()[:2])
    cols=["#1d4ed8","#059669","#7c3aed","#b45309","#dc2626"]
    col=cols[sum(ord(c) for c in s["name"])%len(cols)]
    svg=f'<svg width="120" height="120" xmlns="http://www.w3.org/2000/svg"><circle cx="60" cy="60" r="60" fill="{col}"/><text x="60" y="78" text-anchor="middle" font-size="40" font-weight="bold" fill="white" font-family="Segoe UI,sans-serif">{ini}</text></svg>'
    r = make_response(svg); r.headers["Content-Type"]="image/svg+xml"; return r

@app.route("/api/my/photo", methods=["POST"])
def my_photo_upload():
    s = auth()
    if not s: return unauth()
    if "photo" not in request.files:
        return jsonify({"success":False,"message":"No file"}), 400
    f = request.files["photo"]
    if not f.filename: return jsonify({"success":False,"message":"Empty"}), 400
    try:
        from PIL import Image as PI
        img = PI.open(f.stream).convert("RGB")
        img.thumbnail((400,400))
        img.save(str(PROFILE_PICS/f"{s['name']}.jpg"), "JPEG", quality=90)
    except Exception as e:
        return jsonify({"success":False,"message":str(e)}), 500
    return jsonify({"success":True})

@app.route("/api/my/take-attendance", methods=["POST"])
def my_take_att():
    s = auth()
    if not s: return unauth()
    if not _cam_ok: return jsonify({"success":False,"message":"Camera not available"}), 503
    if not _encodings: return jsonify({"success":False,"message":"Model not loaded"}), 503
    if already_today(s["name"]): return jsonify({"success":False,"already":True,"message":"Already marked today"})
    global _self_name, _self_hits, _self_done
    with _self_lock:
        _self_name=s["name"]; _self_hits=0; _self_done=False
    return jsonify({"success":True})

@app.route("/api/my/att-status")
def my_att_status():
    s = auth()
    if not s: return unauth()
    with _self_lock:
        watching=_self_name==s["name"]; hits=_self_hits; done=_self_done
    with _state_lock: recs=list(_last_recs)
    names_now=[r["name"] for r in recs]
    return jsonify({"watching":watching,"hits":hits,"done":done,
                    "self_in_frame":s["name"] in names_now,
                    "other_in_frame":any(n!=s["name"] and n!="Unknown" for n in names_now),
                    "marked_today":already_today(s["name"]),"recs":recs})

@app.route("/api/my/cancel-att", methods=["POST"])
def my_cancel_att():
    s = auth()
    if not s: return unauth()
    global _self_name, _self_hits, _self_done
    with _self_lock:
        if _self_name==s["name"]: _self_name=None; _self_hits=0; _self_done=False
    return jsonify({"success":True})

# ── Public (no auth) ─────────────────────────────────────────
@app.route("/api/public/scan")
def pub_scan():
    with _state_lock: recs=list(_last_recs)
    faces=[]
    for r in recs:
        u=find_user(name=r["name"]) or {}
        faces.append({"name":r["name"],"conf":r["conf"],"roll":u.get("roll",""),
                      "dept":u.get("department",u.get("sector","")),"already":already_today(r["name"])})
    return jsonify({"faces":faces,"camera":_cam_ok,"model":len(_encodings)>0})

@app.route("/api/public/mark", methods=["POST"])
def pub_mark():
    d = request.get_json(silent=True) or {}
    name = (d.get("name") or "").strip()
    if not name: return jsonify({"success":False}), 400
    if not find_user(name=name): return jsonify({"success":False,"message":"Not registered — please register first"}), 404
    if already_today(name): return jsonify({"success":False,"already":True,"message":f"{name} already marked today"})
    mark_attendance(name, roll_for(name))
    recs=get_records(name=name); pres=len(recs); total=len({r["Date"] for r in get_records()})
    return jsonify({"success":True,"message":f"Attendance marked for {name}","present":pres,"rate":round(pres/total*100,1) if total else 0})

# ── Admin routes ─────────────────────────────────────────────
@app.route("/api/admin/users", methods=["GET","POST"])
def admin_users():
    s = auth("admin")
    if not s: return unauth()
    if request.method=="GET":
        users = read_users()
        for u in users:
            dd=DATASET/u["name"]; u["images"]=len(list(dd.glob("*.jpg"))) if dd.exists() else 0
            u["present_today"]=already_today(u["name"])
        return jsonify(users)
    d=request.get_json(silent=True) or {}
    name=(d.get("name") or "").strip()
    if not name: return jsonify({"success":False,"message":"Name required"}), 400
    users=read_users()
    if any(u["name"]==name for u in users): return jsonify({"success":False,"message":"Already exists"}), 400
    users.append({"name":name,"roll":d.get("roll",""),"role":d.get("role","employee"),
                  "department":d.get("department",d.get("sector","")),"sector":d.get("sector",""),"source":"admin"})
    write_users(users)
    return jsonify({"success":True})

@app.route("/api/admin/users/<path:name>", methods=["DELETE"])
def admin_del_user(name):
    s = auth("admin")
    if not s: return unauth()
    global _encodings, _names
    pairs=[(e,n) for e,n in zip(_encodings,_names) if n!=name]
    with _model_lock:
        if pairs: _encodings,_names=map(list,zip(*pairs))
        else: _encodings=[]; _names=[]
    write_users([u for u in read_users() if u["name"]!=name])
    dd=DATASET/name
    if dd.exists():
        for p in dd.glob("*.jpg"): p.unlink()
    return jsonify({"success":True})

@app.route("/api/admin/capture/<path:name>", methods=["POST"])
def admin_capture(name):
    s = auth("admin")
    if not s: return unauth()
    if not _cam_ok: return jsonify({"success":False,"message":"Camera not available"}), 503
    global _cap_name,_cap_target,_cap_count
    tgt=int((request.get_json(silent=True) or {}).get("count",20))
    with _cap_lock: _cap_name=name; _cap_target=tgt; _cap_count=0
    return jsonify({"success":True,"target":tgt})

@app.route("/api/admin/attendance")
def admin_attendance():
    s = auth("admin")
    if not s: return unauth()
    start=request.args.get("start",""); end=request.args.get("end","")
    name=request.args.get("name",""); dept=request.args.get("dept","")
    recs=get_records(start=start,end=end,name=name,dept=dept)
    today=datetime.now().strftime("%Y-%m-%d")
    users=read_users(); total=len(users)
    today_names=set(r["Name"] for r in get_records(start=today,end=today))
    return jsonify({"records":recs,"total_users":total,"present_today":len(today_names),
                    "absent_today":total-len(today_names),"days":len({r["Date"] for r in get_records()})})

@app.route("/api/admin/toggle", methods=["POST"])
def admin_toggle():
    s = auth("admin")
    if not s: return unauth()
    global _att_active, _pending, _marked_today
    with _state_lock:
        _att_active = not _att_active
        if _att_active:
            today=datetime.now().strftime("%Y-%m-%d")
            _marked_today=set(r["Name"] for r in get_records(start=today,end=today))
            _pending={}
    return jsonify({"active":_att_active})

@app.route("/api/admin/export")
def admin_export():
    # Accept token in header or ?token= param
    tok=request.args.get("token","")
    s = get_sess(tok) if tok else auth()
    if not s or s["role"]!="admin": return unauth()
    start=request.args.get("start",""); end=request.args.get("end","")
    name=request.args.get("name",""); dept=request.args.get("dept","")
    recs=get_records(start=start,end=end,name=name,dept=dept)
    out=BASE/"export.csv"
    with out.open("w",newline="",encoding="utf-8-sig") as f:
        w=csv.DictWriter(f,fieldnames=ATT_FIELDS,extrasaction="ignore"); w.writeheader(); w.writerows(recs)
    return send_file(str(out),mimetype="text/csv",as_attachment=True,
                     download_name=f"attendance_{datetime.now():%Y-%m-%d}.csv")

@app.route("/api/admin/train", methods=["POST"])
def admin_train():
    s = auth("admin")
    if not s: return unauth()
    global _encodings, _names
    encs, names = [], []
    for sdir in sorted(DATASET.iterdir()):
        if not sdir.is_dir(): continue
        for imgp in sdir.glob("*.jpg"):
            try:
                img   = face_recognition.load_image_file(str(imgp))
                boxes = face_recognition.face_locations(img, model="hog")
                if not boxes: continue
                for enc in face_recognition.face_encodings(img, boxes[:1]):
                    encs.append(enc); names.append(sdir.name)
            except: pass
    if not encs:
        return jsonify({"success":False,"message":"No face images found"}), 400
    with _model_lock:
        _encodings = encs; _names = names
    np.save(str(TRAINER/"encodings.npy"), {"encodings":encs,"names":names})
    return jsonify({"success":True,"message":f"Trained on {len(encs)} images of {len(set(names))} people"})

@app.route("/api/admin/settings", methods=["POST"])
def admin_settings():
    s = auth("admin")
    if not s: return unauth()
    d=request.get_json(silent=True) or {}
    adm=json.loads(ADMIN_FILE.read_text())
    if _hash(d.get("old_password","")) != adm["password_hash"]:
        return jsonify({"success":False,"message":"Current password incorrect"}), 400
    new=d.get("new_password","")
    if len(new)<6: return jsonify({"success":False,"message":"Min 6 characters"}), 400
    adm["password_hash"]=_hash(new)
    ADMIN_FILE.write_text(json.dumps(adm,indent=2))
    return jsonify({"success":True})

# ════════════════════════════════════════════════════════════
# NEW ROUTES — Email config, weekly report, chart data
# ════════════════════════════════════════════════════════════

@app.route("/api/admin/email-config", methods=["GET","POST"])
def admin_email_config():
    s = auth("admin")
    if not s: return unauth()
    if request.method == "GET":
        cfg = read_email_cfg()
        cfg.pop("sender_password", None)   # never expose password
        return jsonify(cfg)
    data = request.get_json(silent=True) or {}
    cfg  = read_email_cfg()
    for f in ("smtp_host","smtp_port","sender_email","enabled"):
        if f in data: cfg[f] = data[f]
    if "sender_password" in data and data["sender_password"]:
        cfg["sender_password"] = data["sender_password"]
    save_email_cfg(cfg)
    return jsonify({"success":True})

@app.route("/api/admin/send-weekly", methods=["POST"])
def admin_send_weekly():
    """Manually trigger weekly report for all users (or one user)."""
    s = auth("admin")
    if not s: return unauth()
    data  = request.get_json(silent=True) or {}
    name  = data.get("name","")
    users = read_users()
    sent  = []
    for u in users:
        if name and u["name"] != name: continue
        if u.get("email"):
            send_weekly_report_email(u["name"], u["email"])
            sent.append(u["name"])
    return jsonify({"success":True,"sent":sent,"count":len(sent)})

@app.route("/api/admin/chart-data")
def admin_chart_data():
    """Return aggregated data for charts with optional filters."""
    s = auth("admin")
    if not s: return unauth()
    start = request.args.get("start","")
    end   = request.args.get("end","")
    name  = request.args.get("name","")
    dept  = request.args.get("dept","")
    recs  = get_records(start=start, end=end, name=name, dept=dept)
    users = read_users()

    # Daily attendance count
    daily = {}
    for r in recs:
        d = r.get("Date","")
        if d: daily[d] = daily.get(d, 0) + 1

    # Per-person summary
    person_map = {}
    for r in recs:
        nm = r.get("Name","")
        if nm not in person_map: person_map[nm] = {"present":0,"bonus":0}
        st = r.get("Status","Present")
        if st == "Bonus": person_map[nm]["bonus"] += 1
        else: person_map[nm]["present"] += 1

    # Department summary (today)
    today  = datetime.now().strftime("%Y-%m-%d")
    t_recs = get_records(start=today, end=today)
    t_names = {r["Name"] for r in t_recs}
    dept_map = {}
    for u in users:
        d2 = u.get("department", u.get("sector","Other")) or "Other"
        if d2 not in dept_map: dept_map[d2] = {"total":0,"present":0}
        dept_map[d2]["total"] += 1
        if u["name"] in t_names: dept_map[d2]["present"] += 1

    # Weekday distribution (Mon-Fri + Bonus Sat/Sun)
    weekday_counts = {d:0 for d in ["Mon","Tue","Wed","Thu","Fri","Sat","Sun"]}
    days_abbr = ["Mon","Tue","Wed","Thu","Fri","Sat","Sun"]
    for r in recs:
        try:
            dt = datetime.strptime(r["Date"], "%Y-%m-%d")
            weekday_counts[days_abbr[dt.weekday()]] += 1
        except: pass

    return jsonify({
        "daily"       : [{"date":k,"count":v} for k,v in sorted(daily.items())],
        "per_person"  : [{"name":k,"present":v["present"],"bonus":v["bonus"]} for k,v in sorted(person_map.items(), key=lambda x:-x[1]["present"])[:20]],
        "departments" : [{"dept":k,"total":v["total"],"present":v["present"]} for k,v in sorted(dept_map.items())],
        "weekdays"    : [{"day":k,"count":v} for k,v in weekday_counts.items()],
        "total_records": len(recs),
    })

@app.route("/api/admin/test-email", methods=["POST"])
def admin_test_email():
    s = auth("admin")
    if not s: return unauth()
    data  = request.get_json(silent=True) or {}
    to    = data.get("to","").strip()
    if not to:
        return jsonify({"success":False,"message":"Provide a recipient email address"}), 400
    html  = f"""<div style="font-family:Arial,sans-serif;padding:20px">
    <h2 style="color:#1e3a8a">✅ INSA Attendance — Test Email</h2>
    <p>This is a test email from your INSA AI Attendance System.</p>
    <p>If you received this, your email configuration is working correctly!</p>
    <p style="color:#64748b;font-size:12px">Sent at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
    </div>"""
    ok, err = send_email(to, "INSA Attendance — Email Test", html)
    if ok:
        return jsonify({"success":True,"message":f"Test email sent to {to}"})
    else:
        return jsonify({"success":False,"message":err}), 500


@app.route("/api/my/weekly-report", methods=["POST"])
def my_weekly_report():
    """Student can request their own weekly report email."""
    s = auth()
    if not s: return unauth()
    u = find_user(name=s["name"]) or {}
    email = u.get("email","")
    if not email:
        return jsonify({"success":False,"message":"No email address on your account. Update it in Edit Profile."}), 400
    cfg = read_email_cfg()
    if not cfg.get("enabled"):
        return jsonify({"success":False,"message":"Email is not enabled. Ask admin to configure email settings."}), 503
    send_weekly_report_email(s["name"], email)
    return jsonify({"success":True,"message":f"Weekly report will be sent to {email}"})


# ── Startup ──────────────────────────────────────────────────
if __name__ == "__main__":
    n = load_model()
    print(f"[AI] {n} encodings, {len(set(_names))} people")
    threading.Thread(target=cam_thread, daemon=True, name="cam").start()
    print("[SRV] http://localhost:5000  admin/admin123")
    app.run(host="0.0.0.0", port=5000, debug=False, threaded=True)
