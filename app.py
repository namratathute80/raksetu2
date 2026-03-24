"""
╔══════════════════════════════════════════════════════╗
║  RaktSetu v4 – Smart Emergency Blood Network         ║
║  Glassmorphism UI · Full Feature Set · Hackathon     ║
╚══════════════════════════════════════════════════════╝
"""
from flask import Flask, render_template, request, jsonify, session, redirect
from database import init_db, get_db
from datetime import datetime, timedelta
import math, hashlib, qrcode, io, base64, os, urllib.parse

try:
    import requests as req_lib
    HAS_REQUESTS = True
except ImportError:
    HAS_REQUESTS = False

app = Flask(__name__)
app.secret_key = "raktsetu_v4_glass_2024"

# ══════════════════════════════════════════
# UTILITIES
# ══════════════════════════════════════════

def haversine(lat1, lon1, lat2, lon2):
    """Distance in km between two coordinates."""
    R = 6371
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat/2)**2 + math.cos(math.radians(lat1)) * \
        math.cos(math.radians(lat2)) * math.sin(dlon/2)**2
    return round(R * 2 * math.atan2(math.sqrt(a), math.sqrt(1-a)), 2)

def is_eligible(ld):
    """True if 90+ days since last donation."""
    if not ld: return True
    return (datetime.now() - datetime.strptime(ld, "%Y-%m-%d")).days >= 90

def days_left(ld):
    if not ld: return 0
    return max(0, 90 - (datetime.now() - datetime.strptime(ld, "%Y-%m-%d")).days)

def h256(v): return hashlib.sha256(v.encode()).hexdigest()

def reliability_score(donor):
    """
    Reliability Score /5:
      Eligibility  → +2.0
      Availability → +1.0
      Proximity    → +1.0 (≤5km)
      Not flagged  → +1.0
    """
    s = 0.0
    if is_eligible(donor.get("last_donation")): s += 2.0
    if donor.get("is_available"):               s += 1.0
    if donor.get("_dist", 999) <= 5:            s += 1.0
    if not donor.get("flagged"):                s += 1.0
    return round(min(s, 5.0), 1)

def smart_score(donor, lat, lon):
    """
    Composite match score 0-100:
      Distance score  → max 40 pts
      Eligibility     → 25 pts
      Availability    → 20 pts
      Reliability     → 15 pts
    """
    d = haversine(lat, lon, donor["latitude"], donor["longitude"])
    donor["_dist"] = d
    return round(
        max(0, 40 - d*2) +
        (25 if is_eligible(donor.get("last_donation")) else 0) +
        (20 if donor.get("is_available") else 0) +
        reliability_score(donor) * 3
    , 1), round(d, 1)

# Blood compatibility map
COMPAT = {
    "O-":  ["O-"],
    "O+":  ["O-","O+"],
    "A-":  ["O-","A-"],
    "A+":  ["O-","O+","A-","A+"],
    "B-":  ["O-","B-"],
    "B+":  ["O-","O+","B-","B+"],
    "AB-": ["O-","A-","B-","AB-"],
    "AB+": ["O-","O+","A-","A+","B-","B+","AB-","AB+"],
}

def eta_minutes(dist_km):
    return max(5, int(dist_km * 4 + 5))

# ══════════════════════════════════════════
# AUTH
# ══════════════════════════════════════════

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/register", methods=["GET","POST"])
def register():
    if request.method == "GET": return render_template("register.html")
    d = request.get_json()
    name    = d.get("name","").strip()
    email   = d.get("email","").strip().lower()
    pwd     = d.get("password","")
    aadhaar = d.get("aadhaar","").strip()
    if not aadhaar.isdigit() or len(aadhaar) != 12:
        return jsonify({"success":False,"message":"Aadhaar must be exactly 12 digits."})
    if len(pwd) < 6:
        return jsonify({"success":False,"message":"Password must be at least 6 characters."})
    db = get_db()
    if db.execute("SELECT id FROM users WHERE aadhaar_hash=?",(h256(aadhaar),)).fetchone():
        return jsonify({"success":False,"message":"⚠ Aadhaar already registered — duplicate detected."})
    if db.execute("SELECT id FROM users WHERE email=?",(email,)).fetchone():
        return jsonify({"success":False,"message":"Email already registered."})
    db.execute("INSERT INTO users(name,email,password_hash,aadhaar_hash)VALUES(?,?,?,?)",
               (name,email,h256(pwd),h256(aadhaar)))
    db.commit()
    return jsonify({"success":True,"message":"Account created!"})

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method == "GET": return render_template("login.html")
    d = request.get_json()
    db   = get_db()
    user = db.execute("SELECT * FROM users WHERE email=? AND password_hash=?",
                      (d["email"].strip().lower(), h256(d["password"]))).fetchone()
    if not user:
        return jsonify({"success":False,"message":"Invalid email or password."})
    session["user_id"]   = user["id"]
    session["user_name"] = user["name"]
    return jsonify({"success":True,"redirect":"/dashboard"})

@app.route("/logout")
def logout():
    session.clear(); return redirect("/")

# ══════════════════════════════════════════
# PAGES
# ══════════════════════════════════════════

@app.route("/dashboard")
def dashboard():
    if "user_id" not in session: return redirect("/login")
    return render_template("dashboard.html", user_name=session["user_name"])

@app.route("/find-donors")
def find_donors_page():
    if "user_id" not in session: return redirect("/login")
    return render_template("find_donors.html")

@app.route("/emergency")
def emergency_page():
    if "user_id" not in session: return redirect("/login")
    return render_template("emergency.html")

@app.route("/donor/profile")
def donor_profile_page():
    if "user_id" not in session: return redirect("/login")
    return render_template("donor_profile.html")

@app.route("/map")
def map_page():
    if "user_id" not in session: return redirect("/login")
    return render_template("map.html")

# ══════════════════════════════════════════
# DONOR API
# ══════════════════════════════════════════

@app.route("/api/donor/save", methods=["POST"])
def api_donor_save():
    if "user_id" not in session: return jsonify({"success":False})
    d   = request.get_json()
    uid = session["user_id"]
    bg  = d.get("blood_group")
    city= d.get("city","").strip()
    phone=d.get("phone","").strip()
    dh  = d.get("disease_history","").strip()
    ld  = d.get("last_donation") or None
    lat = float(d.get("latitude", 18.4088))
    lon = float(d.get("longitude",76.5604))
    avail=1 if d.get("is_available") else 0
    flagged = 0
    if ld:
        days_ago = (datetime.now()-datetime.strptime(ld,"%Y-%m-%d")).days
        if days_ago < 30: flagged = 1
    db = get_db()
    if db.execute("SELECT id FROM donors WHERE user_id=?",(uid,)).fetchone():
        db.execute("""UPDATE donors SET blood_group=?,city=?,phone=?,disease_history=?,
                      last_donation=?,latitude=?,longitude=?,is_available=?,flagged=?
                      WHERE user_id=?""",
                   (bg,city,phone,dh,ld,lat,lon,avail,flagged,uid))
    else:
        db.execute("""INSERT INTO donors(user_id,blood_group,city,phone,disease_history,
                      last_donation,latitude,longitude,is_available,flagged)
                      VALUES(?,?,?,?,?,?,?,?,?,?)""",
                   (uid,bg,city,phone,dh,ld,lat,lon,avail,flagged))
    db.commit()
    db.execute("INSERT INTO activity_log(activity)VALUES(?)",
               (f"Profile updated: {session['user_name']} ({bg})",))
    db.commit()
    return jsonify({"success":True,"message":"Profile saved!","flagged":bool(flagged)})

@app.route("/api/donor/profile")
def api_donor_profile():
    if "user_id" not in session: return jsonify({"success":False})
    db = get_db()
    row = db.execute(
        "SELECT d.*,u.name FROM donors d JOIN users u ON d.user_id=u.id WHERE d.user_id=?",
        (session["user_id"],)).fetchone()
    if not row: return jsonify({"success":False})
    dct = dict(row)
    dct["eligible"]    = is_eligible(dct.get("last_donation"))
    dct["days_left"]   = days_left(dct.get("last_donation"))
    dct["reliability"] = reliability_score(dct)
    return jsonify({"success":True,"donor":dct})

@app.route("/api/donor/toggle", methods=["POST"])
def api_toggle():
    if "user_id" not in session: return jsonify({"success":False})
    db = get_db()
    row = db.execute("SELECT is_available FROM donors WHERE user_id=?",(session["user_id"],)).fetchone()
    if not row: return jsonify({"success":False,"message":"No donor profile found."})
    nv = 0 if row["is_available"] else 1
    db.execute("UPDATE donors SET is_available=? WHERE user_id=?",(nv,session["user_id"]))
    db.commit()
    return jsonify({"success":True,"is_available":bool(nv)})

# ══════════════════════════════════════════
# DASHBOARD STATS
# ══════════════════════════════════════════

@app.route("/api/dashboard-stats")
def api_stats():
    if "user_id" not in session: return jsonify({"success":False})
    db = get_db()
    total    = db.execute("SELECT COUNT(*) FROM donors").fetchone()[0]
    active   = db.execute("SELECT COUNT(*) FROM donors WHERE is_available=1").fetchone()[0]
    emr      = db.execute("SELECT COUNT(*) FROM emergency_requests").fetchone()[0]
    verified = db.execute("SELECT COUNT(*) FROM donors WHERE flagged=0").fetchone()[0]
    acts = db.execute(
        "SELECT activity,created_at FROM activity_log ORDER BY created_at DESC LIMIT 6"
    ).fetchall()
    return jsonify({
        "total":total,"active":active,"emr":emr,"verified":verified,
        "activities":[{"text":r["activity"],"time":r["created_at"]} for r in acts]
    })

# ══════════════════════════════════════════
# SMART MATCH
# ══════════════════════════════════════════

@app.route("/api/match", methods=["POST"])
def api_match():
    d   = request.get_json()
    bg  = d.get("blood_group")
    lat = float(d.get("lat", 18.4088))
    lon = float(d.get("lon", 76.5604))
    compatible = COMPAT.get(bg, [bg])
    ph  = ",".join("?"*len(compatible))
    db  = get_db()
    rows = db.execute(
        f"SELECT d.*,u.name FROM donors d JOIN users u ON d.user_id=u.id WHERE d.blood_group IN ({ph}) AND d.flagged=0",
        compatible).fetchall()
    results = []
    uid = session.get("user_id")
    for row in rows:
        dct = dict(row)
        sc, dist = smart_score(dct, lat, lon)
        dct["score"]       = sc
        dct["distance"]    = dist
        dct["eligible"]    = is_eligible(dct.get("last_donation"))
        dct["days_left"]   = days_left(dct.get("last_donation"))
        dct["reliability"] = reliability_score(dct)
        dct["eta"]         = eta_minutes(dist)
        dct.pop("phone", None)          # Privacy: never expose phone publicly
        # Check if the current user already sent a pending request
        if uid:
            existing = get_db().execute(
                "SELECT status FROM blood_requests WHERE requester_id=? AND donor_id=? AND status='pending'",
                (uid, dct["user_id"])).fetchone()
            dct["request_sent"] = bool(existing)
        else:
            dct["request_sent"] = False
        results.append(dct)
        results.append(dct)
    results.sort(key=lambda x: x["score"], reverse=True)
    if results: results[0]["best"] = True
    return jsonify({"success":True,"donors":results[:20],"compat":compatible})

# ══════════════════════════════════════════
# EMERGENCY BROADCAST
# ══════════════════════════════════════════

@app.route("/api/emergency/broadcast", methods=["POST"])
def api_broadcast():
    if "user_id" not in session: return jsonify({"success":False})
    d       = request.get_json()
    bg      = d.get("blood_group")
    lat     = float(d.get("lat", 18.4088))
    lon     = float(d.get("lon", 76.5604))
    hosp    = d.get("hospital","").strip()
    patient = d.get("patient","").strip()
    units   = int(d.get("units",1))
    radius  = float(d.get("radius",50))
    golden  = bool(d.get("golden"))
    compat  = COMPAT.get(bg,[bg])
    ph      = ",".join("?"*len(compat))
    db      = get_db()
    rows    = db.execute(
        f"SELECT d.*,u.name FROM donors d JOIN users u ON d.user_id=u.id WHERE d.blood_group IN ({ph}) AND d.is_available=1 AND d.flagged=0",
        compat).fetchall()
    nearby = []
    for row in rows:
        dct  = dict(row)
        dist = haversine(lat, lon, dct["latitude"], dct["longitude"])
        if dist <= radius:
            dct["distance"]    = round(dist,1)
            dct["eta"]         = eta_minutes(dist)
            dct["reliability"] = reliability_score(dct)
            nearby.append(dct)
    nearby.sort(key=lambda x: x["eta"] if golden else x["distance"])
    db.execute("""INSERT INTO emergency_requests(user_id,blood_group,hospital,patient_name,units_needed,donors_notified,latitude,longitude)
                  VALUES(?,?,?,?,?,?,?,?)""",
               (session["user_id"],bg,hosp,patient,units,len(nearby),lat,lon))
    db.commit()
    db.execute("INSERT INTO activity_log(activity)VALUES(?)",
               (f"{'⚡ GOLDEN' if golden else '🚨 BROADCAST'}: {bg} needed at {hosp or 'unknown'}",))
    db.commit()
    return jsonify({
        "success":True,"count":len(nearby),"top":nearby[:3],
        "channels":{"sms":len(nearby),"notif":len(nearby),"call":min(3,len(nearby)),"wa":len(nearby)}
    })

@app.route("/api/emergency/retry", methods=["POST"])
def api_retry():
    if "user_id" not in session: return jsonify({"success":False})
    d      = request.get_json()
    attempt= int(d.get("attempt",2))
    radius = {2:100,3:200}.get(attempt,200)
    bg     = d.get("blood_group")
    lat    = float(d.get("lat",18.4088))
    lon    = float(d.get("lon",76.5604))
    compat = COMPAT.get(bg,[bg])
    ph     = ",".join("?"*len(compat))
    db     = get_db()
    rows   = db.execute(
        f"SELECT d.*,u.name FROM donors d JOIN users u ON d.user_id=u.id WHERE d.blood_group IN ({ph}) AND d.is_available=1 AND d.flagged=0",
        compat).fetchall()
    nearby = [dict(r) for r in rows if haversine(lat,lon,r["latitude"],r["longitude"]) <= radius]
    msgs   = {2:"Expanding to 100km... Retrying...",3:"🚨 Emergency — all donors in 200km notified!"}
    return jsonify({"success":True,"count":len(nearby),"radius":radius,"message":msgs.get(attempt,"Searching...")})

# ══════════════════════════════════════════
# REAL MAP — Overpass API
# ══════════════════════════════════════════

@app.route("/api/hospitals-realtime")
def api_hospitals():
    lat    = float(request.args.get("lat", 18.4088))
    lon    = float(request.args.get("lon", 76.5604))
    radius = int(request.args.get("radius", 10000))
    if not HAS_REQUESTS:
        return jsonify({"success":False,"error":"requests library not installed","results":[]})
    query = f"""[out:json][timeout:25];
    (node["amenity"="hospital"](around:{radius},{lat},{lon});
     way["amenity"="hospital"](around:{radius},{lat},{lon});
     node["amenity"="blood_bank"](around:{radius},{lat},{lon});
     way["amenity"="blood_bank"](around:{radius},{lat},{lon});
     node["healthcare"="blood_bank"](around:{radius},{lat},{lon});
     node["healthcare"="hospital"](around:{radius},{lat},{lon}););
    out center;"""
    try:
        resp = req_lib.post("https://overpass-api.de/api/interpreter", data=query, timeout=20)
        data = resp.json()
        results = []
        for el in data.get("elements",[]):
            tags = el.get("tags",{})
            name = tags.get("name") or tags.get("name:en")
            if not name: continue
            if el["type"]=="node":
                elat,elon = el.get("lat"),el.get("lon")
            else:
                c = el.get("center",{})
                elat,elon = c.get("lat"),c.get("lon")
            if not elat or not elon: continue
            amenity  = tags.get("amenity","")
            health   = tags.get("healthcare","")
            is_blood = amenity=="blood_bank" or health=="blood_bank" or "blood" in name.lower()
            results.append({
                "name":    name,
                "lat":     elat,"lon":elon,
                "type":    "blood_bank" if is_blood else "hospital",
                "phone":   tags.get("phone") or tags.get("contact:phone",""),
                "address": tags.get("addr:full") or tags.get("addr:street",""),
                "distance":haversine(lat,lon,elat,elon),
                "emergency":tags.get("emergency")=="yes",
            })
        results.sort(key=lambda x: x["distance"])
        return jsonify({"success":True,"results":results,"source":"OpenStreetMap"})
    except Exception as e:
        return jsonify({"success":False,"error":str(e),"results":[]})

# ══════════════════════════════════════════
# WHATSAPP
# ══════════════════════════════════════════

@app.route("/api/wa-link", methods=["POST"])
def api_wa():
    d     = request.get_json()
    phone = d.get("phone","").replace(" ","").replace("-","").replace("+","")
    bg    = d.get("blood_group","")
    hosp  = d.get("hospital","the hospital")
    if not phone.startswith("91"): phone = "91"+phone
    msg   = (f"Hello! I found your contact on RaktSetu Emergency Blood Network. "
             f"We urgently need {bg} blood at {hosp}. Can you donate? Please respond ASAP. 🙏🩸")
    return jsonify({"success":True,"link":f"https://wa.me/{phone}?text={urllib.parse.quote(msg)}"})

# ══════════════════════════════════════════
# QR CODE
# ══════════════════════════════════════════

@app.route("/api/donor/qr")
def api_qr():
    if "user_id" not in session: return jsonify({"success":False})
    db  = get_db()
    row = db.execute(
        "SELECT d.*,u.name FROM donors d JOIN users u ON d.user_id=u.id WHERE d.user_id=?",
        (session["user_id"],)).fetchone()
    if not row: return jsonify({"success":False,"message":"Create a donor profile first."})
    d   = dict(row)
    qrd = (f"RaktSetu Verified Donor\nName:{d['name']}\n"
           f"Blood:{d['blood_group']}\nCity:{d['city']}\n"
           f"Phone:{d['phone']}\nAvailable:{'Yes' if d['is_available'] else 'No'}")
    img = qrcode.make(qrd)
    buf = io.BytesIO(); img.save(buf,"PNG")
    return jsonify({"success":True,"qr":base64.b64encode(buf.getvalue()).decode()})

# ══════════════════════════════════════════
# AI CHAT
# ══════════════════════════════════════════

KB = {
    "o- donate":   "O− is the Universal Donor — can donate to all 8 blood groups.",
    "ab+ receive": "AB+ is the Universal Recipient — can receive from all groups.",
    "donation gap":"The minimum safe gap between whole blood donations is 90 days (3 months).",
    "eligible":    "Requirements: Age 18–65, weight ≥45kg, haemoglobin ≥12.5g/dL, 90-day gap, no recent illness.",
    "how long":    "Red blood cells last 42 days. Platelets: 5 days. Plasma: 1 year (frozen).",
    "b+ receive":  "B+ can receive from: B+, B−, O+, O−.",
    "a+ receive":  "A+ can receive from: A+, A−, O+, O−.",
    "golden hour": "Golden Hour Mode prioritises speed — shows the 3 fastest nearby donors with ETA.",
    "side effect": "Common: slight dizziness or bruising at the site. Rest and hydrate after donation.",
    "aadhaar":     "Aadhaar is stored as a SHA-256 hash only — the raw 12-digit number is never saved.",
    "default":     "Ask me about: blood compatibility, donation gaps, eligibility, Golden Hour, side effects. Try: 'Who can O− donate to?'"
}

@app.route("/api/chat", methods=["POST"])
def api_chat():
    q = request.get_json().get("message","").lower()
    for k,v in KB.items():
        if k!="default" and any(w in q for w in k.split()):
            return jsonify({"reply":v})
    return jsonify({"reply":KB["default"]})

# ══════════════════════════════════════════
# BLOOD REQUEST SYSTEM  (NEW in v5)
# ══════════════════════════════════════════

@app.route("/api/request/send", methods=["POST"])
def api_request_send():
    if "user_id" not in session:
        return jsonify({"success": False, "message": "Login required."})
    d            = request.get_json()
    donor_uid    = int(d.get("donor_id", 0))
    blood_group  = d.get("blood_group", "")
    message      = d.get("message", "").strip()[:300]
    requester_id = session["user_id"]
    if not donor_uid:
        return jsonify({"success": False, "message": "donor_id required."})
    if donor_uid == requester_id:
        return jsonify({"success": False, "message": "Cannot request from yourself."})
    db = get_db()
    existing = db.execute(
        "SELECT id FROM blood_requests WHERE requester_id=? AND donor_id=? AND status='pending'",
        (requester_id, donor_uid)).fetchone()
    if existing:
        return jsonify({"success": False, "message": "Request already sent — waiting for response."})
    db.execute(
        "INSERT INTO blood_requests(requester_id,donor_id,blood_group,message) VALUES(?,?,?,?)",
        (requester_id, donor_uid, blood_group, message))
    db.commit()
    db.execute("INSERT INTO activity_log(activity)VALUES(?)",
               ("Blood request: {} for {}".format(session['user_name'], blood_group),))
    db.commit()
    return jsonify({"success": True, "message": "Request sent! The donor will be notified."})


@app.route("/api/request/inbox")
def api_request_inbox():
    if "user_id" not in session:
        return jsonify({"success": False})
    db   = get_db()
    rows = db.execute(
        "SELECT br.id, br.blood_group, br.message, br.status, br.created_at,"
        " u.name AS requester_name"
        " FROM blood_requests br JOIN users u ON br.requester_id = u.id"
        " WHERE br.donor_id = ? ORDER BY br.created_at DESC LIMIT 30",
        (session["user_id"],)).fetchall()
    return jsonify({"success": True, "requests": [dict(r) for r in rows]})


@app.route("/api/request/sent")
def api_request_sent():
    if "user_id" not in session:
        return jsonify({"success": False})
    db   = get_db()
    rows = db.execute(
        "SELECT br.id, br.blood_group, br.message, br.status, br.created_at,"
        " u.name AS donor_name"
        " FROM blood_requests br JOIN users u ON br.donor_id = u.id"
        " WHERE br.requester_id = ? ORDER BY br.created_at DESC LIMIT 30",
        (session["user_id"],)).fetchall()
    return jsonify({"success": True, "requests": [dict(r) for r in rows]})


@app.route("/api/request/respond", methods=["POST"])
def api_request_respond():
    if "user_id" not in session:
        return jsonify({"success": False})
    d      = request.get_json()
    req_id = d.get("request_id")
    action = d.get("action")
    if action not in ("accepted", "rejected"):
        return jsonify({"success": False, "message": "Invalid action."})
    db  = get_db()
    row = db.execute(
        "SELECT * FROM blood_requests WHERE id=? AND donor_id=?",
        (req_id, session["user_id"])).fetchone()
    if not row:
        return jsonify({"success": False, "message": "Request not found."})
    db.execute("UPDATE blood_requests SET status=? WHERE id=?", (action, req_id))
    db.commit()
    phone = None
    if action == "accepted":
        donor = db.execute(
            "SELECT phone FROM donors WHERE user_id=?", (session["user_id"],)).fetchone()
        if donor:
            phone = donor["phone"]
        db.execute("INSERT INTO activity_log(activity)VALUES(?)",
                   ("Request accepted by donor #{}".format(session['user_id']),))
        db.commit()
    return jsonify({"success": True, "status": action, "phone": phone})


# ══════════════════════════════════════════
# DONOR LOCATIONS API  (Leaflet map)
# ══════════════════════════════════════════

@app.route("/api/donor-locations")
def api_donor_locations():
    if "user_id" not in session:
        return jsonify({"success": False})
    db   = get_db()
    rows = db.execute(
        "SELECT d.user_id, d.blood_group, d.city, d.is_available,"
        " ROUND(d.latitude,2) AS lat, ROUND(d.longitude,2) AS lon"
        " FROM donors d WHERE d.flagged=0").fetchall()
    return jsonify({"success": True, "donors": [dict(r) for r in rows]})


@app.route("/requests")
def requests_page():
    if "user_id" not in session: return redirect("/login")
    return render_template("requests.html")

# ══════════════════════════════════════════
# RUN
# ══════════════════════════════════════════

if __name__ == "__main__":
    init_db()
    app.run(debug=True, port=5000)
