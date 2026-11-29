# Live WiFi motion + smart alarm. Run: ./run.sh  ->  http://<mac-ip>:8777
# Optional: ALERT_TO="+15551234567" ./run.sh   (iMessage the alarm via Messages.app)
# No Mac? DEMO=1 python3 server.py  (simulated WiFi + Bluetooth, example house, any OS)
import json, math, os, random, re, statistics, subprocess, threading, time
from collections import deque
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs

HERE = Path(__file__).parent
DEMO = bool(os.environ.get("DEMO"))
DATA = HERE / "demo-data" if DEMO else HERE   # demo never touches your real data files
DATA.mkdir(exist_ok=True)
PHONES_FILE = DATA / "phones.json"
THR = 3            # dB swing that counts as motion (calibration knob)
SUSTAIN = 30       # motion samples (of last 100 = 10 s) needed to trigger the alarm
AWAY_AFTER = 600   # ponytail: iPhones nap their WiFi, so "away" = unseen 10 min. Bluetooth presence if too laggy.
COOLDOWN = 300     # seconds between alerts
ALERT_TO = os.environ.get("ALERT_TO")

state = {"rssi": 0, "noise": 0, "swing": 0, "motion": False, "alarms": []}
phones = json.loads(PHONES_FILE.read_text()) if PHONES_FILE.exists() else []
last_alert = [0.0]
ble = {}   # bluetooth id -> {name, kind, rssi (smoothed), seen}
HIST_FILE = DATA / "history.json"
hist = json.loads(HIST_FILE.read_text()) if HIST_FILE.exists() else {"minutes": {}, "events": []}

def event(text):
    hist["events"].insert(0, {"t": time.time(), "text": text}); del hist["events"][100:]

def save_hist():
    cutoff = int(time.time() // 60) - 1440
    hist["minutes"] = {k: v for k, v in hist["minutes"].items() if int(k) > cutoff}
    HIST_FILE.write_text(json.dumps(hist))

CAL_FILE = DATA / "calib.json"
calib = json.loads(CAL_FILE.read_text()) if CAL_FILE.exists() else {}   # device name -> dBm measured at 1 m
FP_FILE = DATA / "rooms.json"
fp = json.loads(FP_FILE.read_text()) if FP_FILE.exists() else {}   # room -> {device name: [mean dBm, spread]}
HOUSE_FILE = HERE / ("house.json" if (HERE / "house.json").exists() and not DEMO else "house.example.json")

# ---- demo: fake sensors that feed the same code paths as the real ones
DEMO_BLE = [   # id, name, kind, type, rssi centre, wander
    ("demo-phone", "Sam's iPhone", "Apple device", "Phone", -61, 11), ("demo-watch", "Sam's Watch", "Watch", "Watch", -63, 11),
    ("demo-buds", "", "AirPods", "Headphones", -70, 3), ("demo-tv", "Living Room TV", "Other", "TV/speaker", -78, 1),
    ("demo-tag", "", "Find My", "Tracker", -84, 2),
]

def demo_wifi():   # still = +-1 dB; someone crosses the beam for 6 s of every 20
    while True:
        swing = random.choice([-5, -3, 3, 5]) if time.time() % 20 < 6 and random.random() < 0.6 else 0
        yield f"{-52 + random.randint(-1, 1) + swing} -95\n"; time.sleep(0.1)

def demo_ble():   # Sam walks between the living room and bedroom 2 every 40 s
    while True:
        for i, name, kind, typ, mid, wander in DEMO_BLE:
            r = mid + wander * math.sin(time.time() * math.pi / 20) + random.uniform(-1.5, 1.5)
            yield json.dumps({"id": i, "rssi": round(r), "name": name, "kind": kind, "type": typ}) + "\n"
        time.sleep(0.1)

if DEMO and not fp:   # pretend both rooms were already learned
    fp = {"Living room": {"Sam's iPhone": [-50, 3], "Sam's Watch": [-52, 3]}, "Bedroom 2": {"Sam's iPhone": [-72, 3], "Sam's Watch": [-74, 3]}}
if DEMO and not hist["events"]:   # a plausible last 24 h for the timeline
    m0 = int(time.time() // 60)
    hist["minutes"] = {str(m0 - i): random.randint(0, 40) for i in range(1440) if 7 <= time.localtime((m0 - i) * 60).tm_hour <= 23 and random.random() < 0.3}
    hist["events"] = [{"t": time.time() - 3600 * h, "text": t} for h, t in ((1, "Sam arrived home"), (5, "Sam left"), (9, "Sam arrived home"))]

def locate():   # best-matching learned room for each named device heard now
    now, out = time.time(), []
    heard = {v["name"]: v for v in list(ble.values()) if v["name"] and now - v["seen"] < 15}
    for name, v in heard.items():
        rows = [(room, d[name]) for room, d in fp.items() if name in d]
        if len(rows) < 2: continue
        if max(m for _, (m, _s) in rows) - min(m for _, (m, _s) in rows) < 6: continue   # never moved while learning (e.g. a TV)
        score = lambda r: abs(v["rssi"] - r[1][0]) / max(r[1][1], 3)
        ranked = sorted(rows, key=score)
        close = abs(v["rssi"] - ranked[1][1][0]) - abs(v["rssi"] - ranked[0][1][0]) < 3
        out.append({"name": name, "type": v["type"], "room": ranked[0][0], "alt": ranked[1][0] if close else None})
    return out

def dist(rssi, name=""):   # ponytail: path-loss guess (n=2.5); uncalibrated devices assume -59 dBm at 1 m
    return round(10 ** ((calib.get(name, -59) - rssi) / 25), 1)

def save():
    PHONES_FILE.write_text(json.dumps([{k: p[k] for k in ("name", "mac", "ip", "ble") if k in p} for p in phones], indent=1))

def norm(mac): return ":".join(x.zfill(2) for x in mac.lower().split(":"))

def arp():  # mac -> ip
    out = subprocess.run(["arp", "-an"], capture_output=True, text=True).stdout
    return {norm(m): ip for ip, m in re.findall(r"\(([\d.]+)\) at ([0-9a-f:]+)", out)}

def ping(ip, wait=1000):
    return subprocess.run(["ping", "-c1", f"-W{wait}", ip], capture_output=True).returncode == 0

def wearing(p):   # linked Bluetooth wearable (e.g. WHOOP) seen in the last minute
    return bool(p.get("ble")) and any(v["name"] == p["ble"] and time.time() - v["seen"] < 60 for v in list(ble.values()))

def requester(ip):   # registered phone that made this request, matched by MAC
    ping(ip, 500)
    mac = next((m for m, i in arp().items() if i == ip), None)
    return mac, next((p for p in phones if p["mac"] == mac), None)

def is_home(p): return time.time() - p.get("seen", 0) < AWAY_AFTER
def armed(): return bool(phones) and not any(is_home(p) for p in phones)

def alert(test=False):
    now = time.time()
    if not test and (not armed() or now - last_alert[0] < COOLDOWN): return
    if not test: last_alert[0] = now
    msg = f"{'TEST: ' if test else ''}WiFi alarm: motion at home and no family phone is home ({time.strftime('%-I:%M %p')})"
    state["alarms"].insert(0, time.strftime("%a %-I:%M:%S %p") + (" (test)" if test else ""))
    del state["alarms"][20:]
    event("🚨 Test alert" if test else "🚨 Alarm: motion with nobody home")
    subprocess.run(["osascript", "-e", "on run a", "-e",
                    'display notification (item 1 of a) with title "WiFi Alarm" sound name "Sosumi"', "-e", "end run", msg])
    if ALERT_TO:
        subprocess.run(["osascript", "-e", "on run a", "-e",
                        'tell application "Messages" to send (item 1 of a) to participant (item 2 of a) of (1st account whose service type = iMessage)',
                        "-e", "end run", msg, ALERT_TO])

def reader():
    win, recent = deque(maxlen=20), deque(maxlen=100)
    lines = demo_wifi() if DEMO else subprocess.Popen([str(HERE / "stream")], stdout=subprocess.PIPE, text=True).stdout
    for line in lines:
        r, n = map(int, line.split())
        win.append(r)
        swing = max(win) - min(win)
        recent.append(swing >= THR)
        state.update(rssi=r, noise=n, swing=swing, motion=swing >= THR)
        if swing >= THR:
            k = str(int(time.time() // 60)); hist["minutes"][k] = hist["minutes"].get(k, 0) + 1
        if sum(recent) >= SUSTAIN:
            recent.clear(); alert()

def presence():
    last_sweep = 0
    while True:
        for p in phones:
            if ping(p["ip"]) or wearing(p): p["seen"] = time.time()
            home = is_home(p)
            if "was" in p and p["was"] != home: event(f"{p['name']} {'arrived home' if home else 'left'}")
            p["was"] = home
        for k in [k for k, v in list(ble.items()) if time.time() - v["seen"] > 60]: ble.pop(k, None)
        save_hist()
        stale = [p for p in phones if time.time() - p.get("seen", 0) > 120]
        if stale and time.time() - last_sweep > 300:   # IP may have changed: sweep, re-find by MAC
            net = stale[0]["ip"].rsplit(".", 1)[0]
            procs = [subprocess.Popen(["ping", "-c1", "-W500", f"{net}.{i}"], stdout=subprocess.DEVNULL) for i in range(1, 255)]
            for x in procs: x.wait()
            table, last_sweep = arp(), time.time()
            for p in stale:
                if p["mac"] in table and table[p["mac"]] != p["ip"]: p["ip"] = table[p["mac"]]; save()
        time.sleep(20)

def ble_reader():
    lines = demo_ble() if DEMO else subprocess.Popen([str(HERE / "ble")], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True).stdout
    for line in lines:
        try: d = json.loads(line)
        except ValueError: continue
        e = ble.get(d["id"])
        if e: e.update(rssi=e["rssi"] * 0.8 + d["rssi"] * 0.2, seen=time.time(), name=d["name"] or e["name"], kind=d["kind"] or e["kind"], type=d.get("type") or e["type"])
        else: ble[d["id"]] = {"rssi": d["rssi"], "name": d["name"], "kind": d["kind"], "type": d.get("type", ""), "seen": time.time()}

PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><title>WiFi Motion</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{--bg:#0e1116;--card:#171b22;--ink:#e8ecf1;--dim:#8b95a3;--line:#4da3ff;--hot:#ff5d5d;--ok:#3ecf8e}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.4 -apple-system,system-ui,sans-serif;padding:24px 16px}
.wrap{max-width:900px;margin:auto}h1{font-size:18px;font-weight:600;margin:0 0 16px;color:var(--dim)}
.row{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;margin-bottom:12px}
.card{background:var(--card);border-radius:14px;padding:16px}.lbl{color:var(--dim);font-size:12px;text-transform:uppercase;letter-spacing:.06em}
.big{font-size:40px;font-weight:700;font-variant-numeric:tabular-nums}
#status,#armed{font-size:34px;font-weight:800;transition:color .15s}.still{color:var(--ok)}.moving{color:var(--hot)}
canvas{width:100%;height:240px;display:block}input[type=range]{width:100%}
.hint{color:var(--dim);font-size:13px;margin-top:12px}a{color:var(--line)}
.ph{display:flex;justify-content:space-between;padding:8px 0;border-bottom:1px solid #232a35}
.dot{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:8px}
button,input[type=text]{background:#232a35;color:var(--ink);border:0;border-radius:10px;padding:10px 12px;font:inherit}
button{font-weight:600}.reg{display:flex;gap:8px;margin-top:12px;flex-wrap:wrap}.reg input{flex:1;min-width:120px}
</style></head><body><div class="wrap">
<h1>Setup · <a href="/">← Command center</a></h1>
<div class="row">
 <div class="card"><div class="lbl">Motion</div><div id="status" class="still">STILL</div></div>
 <div class="card"><div class="lbl">Alarm</div><div id="armed" class="still">OFF</div><div id="armedWhy" class="hint" style="margin:4px 0 0"></div></div>
 <div class="card"><div class="lbl">Signal</div><div class="big"><span id="rssi">–</span><small style="font-size:16px"> dBm</small></div></div>
 <div class="card"><div class="lbl">Swing, last 2 s</div><div class="big"><span id="swing">0</span><small style="font-size:16px"> dB</small></div></div>
</div>
<div class="card"><div class="lbl">Last 30 seconds</div><canvas id="c"></canvas></div>
<div class="row" style="margin-top:12px">
 <div class="card"><div class="lbl">Who's home</div><div id="phones"></div>
  <div class="reg"><input id="nm" type="text" placeholder="Name this phone (e.g. Sam)"><button id="regb">Register this phone</button></div>
  <p class="hint">Open this page on each family phone and tap Register. Set the phone's Wi-Fi “Private Address” to Fixed for this network.</p></div>
 <div class="card"><div class="lbl">Alarm log</div><div id="log" class="hint" style="margin-top:6px">No alarms yet.</div>
  <div class="reg"><button id="testb">Send test alert</button></div>
  <p class="hint">Arms itself when every registered phone has been gone 10 min. Fires on 3+ s of motion within 10 s.</p></div>
</div>
</div><script>
const N=300, hist=[], c=document.getElementById('c'), x=c.getContext('2d'), $=id=>document.getElementById(id);
function draw(moving){
  const w=c.width=c.clientWidth*devicePixelRatio, h=c.height=c.clientHeight*devicePixelRatio;
  if(hist.length<2) return;
  const lo=Math.min(...hist)-3, hi=Math.max(...hist)+3, y=v=>h-(v-lo)/(hi-lo)*h;
  x.strokeStyle='#2a313c'; x.fillStyle='#8b95a3'; x.font=`${11*devicePixelRatio}px system-ui`;
  for(let v=Math.ceil(lo);v<=hi;v+=Math.max(1,Math.round((hi-lo)/6))){x.beginPath();x.moveTo(0,y(v));x.lineTo(w,y(v));x.stroke();x.fillText(v+' dBm',4,y(v)-3)}
  x.strokeStyle=moving?'#ff5d5d':'#4da3ff'; x.lineWidth=2.5*devicePixelRatio; x.beginPath();
  hist.forEach((v,i)=>{const px=w-(hist.length-1-i)*w/(N-1); i?x.lineTo(px,y(v)):x.moveTo(px,y(v))}); x.stroke();
}
const ago=s=>s<90?'just now':s<3600?Math.round(s/60)+' min ago':Math.round(s/3600)+' h ago';
let lastPh='';
async function tick(){
  try{
    const d=await (await fetch('/now')).json();
    hist.push(d.rssi); if(hist.length>N) hist.shift();
    $('rssi').textContent=d.rssi; $('swing').textContent=d.swing;
    $('status').textContent=d.motion?'MOTION':'STILL'; $('status').className=d.motion?'moving':'still';
    $('armed').textContent=d.armed?'ARMED':'OFF'; $('armed').className=d.armed?'moving':'still';
    $('armedWhy').textContent=!d.phones.length?'Register a phone to enable':d.armed?'Nobody home':'Someone is home';
    const ph=JSON.stringify(d.phones);
    if(ph!==lastPh){ lastPh=ph;
      $('phones').innerHTML=d.phones.length?d.phones.map(p=>`<div class="ph"><span><span class="dot" style="background:${p.home?'#3ecf8e':'#4a5361'}"></span>${p.name}</span><span class="hint" style="margin:0">${p.home?'home':'away'} · seen ${ago(p.ago)}</span></div>`).join(''):'<p class="hint">No phones yet.</p>';
    }
    $('log').innerHTML=d.alarms.length?d.alarms.map(a=>'🚨 '+a).join('<br>'):'No alarms yet.';
    draw(d.motion);
  }catch(e){$('status').textContent='OFFLINE'}
}
$('regb').onclick=async()=>{const n=$('nm').value.trim(); if(!n) return $('nm').focus();
  const r=await (await fetch('/register?name='+encodeURIComponent(n))).json(); $('regb').textContent=r.ok?'Registered ✓':r.error;};
$('testb').onclick=async()=>{await fetch('/test-alert'); $('testb').textContent='Sent ✓';};
setInterval(tick,100);
</script></body></html>"""

class H(BaseHTTPRequestHandler):
    def send(self, body, ctype="application/json"):
        self.send_response(200); self.send_header("Content-Type", ctype); self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        u = urlparse(self.path); q = parse_qs(u.query)
        if u.path == "/now":
            now = time.time()
            near = sorted((v | {"id": k} for k, v in list(ble.items()) if now - v["seen"] < 30), key=lambda v: -v["rssi"])[:15]
            self.send(json.dumps({**state, "armed": armed(),
                "phones": [{"name": p["name"], "home": is_home(p), "ago": int(now - p.get("seen", 0)), "ble": p.get("ble")} for p in phones],
                "located": locate(), "learned": list(fp),
                "ble": [{"id": v["id"][:8], "name": v["name"], "kind": v["kind"], "type": v["type"], "rssi": round(v["rssi"]), "dist": dist(v["rssi"], v["name"]), "cal": v["name"] in calib} for v in near]}))
        elif u.path == "/history":
            m0 = int(time.time() // 60) - 1439
            self.send(json.dumps({"now": time.time(), "events": hist["events"][:30],
                                  "minutes": [hist["minutes"].get(str(m0 + i), 0) for i in range(1440)]}))
        elif u.path == "/register":
            ip, name = self.client_address[0], q.get("name", [""])[0].strip()[:30]
            mac, old = requester(ip)
            if not name or not mac: return self.send(json.dumps({"ok": False, "error": "Couldn't identify this phone"}))
            phones[:] = [p for p in phones if p["mac"] != mac] + [{"name": name, "mac": mac, "ip": ip, "seen": time.time()} | ({"ble": old["ble"]} if old and old.get("ble") else {})]
            event(f"{name} registered"); save(); self.send(json.dumps({"ok": True}))
        elif u.path == "/link":
            mac, me = requester(self.client_address[0]); name = q.get("ble", [""])[0][:60]
            if not me: return self.send(json.dumps({"ok": False, "error": "Register this phone first"}))
            if me.get("ble") == name: me.pop("ble")
            else: me["ble"] = name
            save(); self.send(json.dumps({"ok": True, "linked": me.get("ble")}))
        elif u.path == "/forget":
            phones[:] = [p for p in phones if p["name"] != q.get("name", [""])[0]]; save(); self.send('{"ok":true}')
        elif u.path == "/calibrate":   # device held 1 m from the Mac mini: average its signal for 6 s
            name, vals = q.get("ble", [""])[0], []
            for i in range(24):
                v = next((v for v in list(ble.values()) if v["name"] == name and time.time() - v["seen"] < 3), None)
                if v and i >= 8: vals.append(v["rssi"])   # skip the first 2 s while it settles
                time.sleep(0.25)
            if len(vals) < 8: return self.send(json.dumps({"ok": False, "error": f"Couldn't hear {name} well enough, try again"}))
            calib[name] = round(sum(vals) / len(vals)); CAL_FILE.write_text(json.dumps(calib, indent=1))
            self.send(json.dumps({"ok": True, "ref": calib[name]}))
        elif u.path == "/learn":   # stand in a room with your devices for 20 s
            room, samples = q.get("room", [""])[0][:40], {}
            if not room: return self.send(json.dumps({"ok": False, "error": "Pick a room"}))
            for _ in range(80):
                now = time.time()
                for v in list(ble.values()):
                    if v["name"] and now - v["seen"] < 2: samples.setdefault(v["name"], []).append(v["rssi"])
                time.sleep(0.25)
            fp[room] = {n: [round(statistics.mean(x), 1), round(statistics.pstdev(x), 1)] for n, x in samples.items() if len(x) >= 20}
            FP_FILE.write_text(json.dumps(fp, indent=1))
            self.send(json.dumps({"ok": True, "devices": list(fp[room])}))
        elif u.path == "/unlearn":
            fp.clear(); FP_FILE.write_text("{}"); self.send('{"ok":true}')
        elif u.path == "/test-alert":
            alert(test=True); self.send('{"ok":true}')
        elif u.path == "/house":
            self.send(HOUSE_FILE.read_text())
        elif u.path == "/simple":
            self.send(PAGE, "text/html")
        else:
            self.send((HERE / "map3d.html").read_text(), "text/html")

    def log_message(self, *a): pass

if __name__ == "__main__":
    assert norm("4:a:1b:2c:3d:e") == "04:0a:1b:2c:3d:0e"   # arp drops leading zeros
    print(f"Home Radar{' (DEMO)' if DEMO else ''} on http://localhost:8777")
    threading.Thread(target=reader, daemon=True).start()
    threading.Thread(target=presence, daemon=True).start()
    threading.Thread(target=ble_reader, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", 8777), H).serve_forever()
