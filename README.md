# Home Radar

**Motion detection with the WiFi you already have. No cameras, no extra hardware, no cloud.**

Your WiFi signal shifts when a person walks through it. Home Radar reads the signal between your router and a Mac ten times a second and turns it into a motion sensor, a smart alarm that arms itself when everyone leaves, and a live 3D map of your home.

![Home Radar: a holographic 3D map of a home with WiFi signal flowing from router to Mac](docs/demo.webp)

## Try it in 30 seconds

**Any computer (demo mode, simulated sensors):**

```sh
DEMO=1 python3 server.py
# open http://localhost:8777
```

**On a Mac, for real:**

```sh
./run.sh            # builds two small Swift readers, starts the server
# open http://localhost:8777, or http://<your-mac-ip>:8777 on your phone
```

Add `?cinema` to the URL for a full-screen 3D view with no panels, made for demos and screen recordings.

Just want to see the effect? Run `swift wifi_motion.swift`, then walk between your Mac and your router.

Python 3.9+ and nothing else: no pip installs. The 3D view uses three.js from a CDN.

## How it works

| Piece | What it does |
|---|---|
| **Motion** | `stream.swift` reads the WiFi signal strength (RSSI) through CoreWLAN at 10 Hz. A still room moves about ±1 dB. A body crossing the path between router and Mac absorbs and reflects the signal, so a swing of 3 dB or more within 2 s counts as motion. |
| **Alarm** | 3+ seconds of motion inside 10 seconds while nobody is home sends a macOS notification, plus an iMessage if `ALERT_TO` is set. |
| **Who's home** | Each phone registers once from its own browser. The server finds its MAC address via ARP and pings it every 20 s. iPhones put WiFi to sleep, so you can link a Bluetooth watch or band as a second signal. Everyone unseen for 10 minutes = armed. |
| **Bluetooth radar** | `ble.swift` scans with CoreBluetooth and guesses what each device is (phone, watch, AirPods, tracker, TV) from Apple Continuity and manufacturer IDs. Distance uses the standard path-loss formula, which you can calibrate by holding a device 1 m away. |
| **Room fingerprints** | Stand in a room for 20 seconds and it records how strongly the Mac hears each of your devices. Later it matches the live signal to the closest learned room and drops a dot on the 3D map. |

## Honest limits

- **One receiver gives distance, not direction.** The rings around the Mac are distance estimates.
- **RSSI is coarse.** Research-grade WiFi sensing uses channel state information (CSI) from special network cards or ESP32 boards. This works with a stock Mac, so it mostly sees motion on or near the router-to-Mac path.
- **Pets, fans and doors can trigger it.** `THR` and `SUSTAIN` at the top of `server.py` are the tuning knobs.
- **The real sensors are macOS only.** Demo mode runs anywhere. macOS asks for Bluetooth permission the first time.

## Your home stays yours

- Everything runs on your own network. Nothing goes to a cloud.
- Your floor plan (`house.json`), phones, learned rooms, history and calibration are all in `.gitignore`.
- **The server has no login.** Keep it on your home network and never forward port 8777 to the internet.

## Your own floor plan

Copy `house.example.json` to `house.json` and edit it. Measurements are in metres:

```json
{
  "name": "home",
  "rooms":  [["Kitchen", "live", x0, z0, x1, z1]],
  "walls":  [[x0, z0, x1, z1]],
  "exits":  [[x0, z0, x1, z1]],
  "router": [x, z],
  "mac":    [x, z]
}
```

Room types set the colour: `bed`, `bath`, `live`, `entry`, `hall`, `garage`. Leave gaps in walls for doorways. You can also drag the router and Mac into place on the map with the 📡 and 🖥 buttons.

---

Built with [Claude Code](https://claude.com/claude-code) by Alejandro Rey · [Rex Frames](https://rexframes.net)
