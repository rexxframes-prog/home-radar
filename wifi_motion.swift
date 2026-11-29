// WiFi motion detector: watches RSSI swings from your router.
// Usage: swift wifi_motion.swift [seconds=40] [threshold_dB=3]
import CoreWLAN
import Foundation

let args = CommandLine.arguments
let seconds = args.count > 1 ? Double(args[1])! : 40
let threshold = args.count > 2 ? Int(args[2])! : 3   // calibration knob: raise if false alarms
let wifi = CWWiFiClient.shared().interface()!

var window: [Int] = []          // last 2 s at 10 Hz
var motionTicks = 0, ticks = 0
let start = Date()
setbuf(stdout, nil)
print("Baseline still = ±1 dB. Walk between this Mac and the router.\n")

while Date().timeIntervalSince(start) < seconds {
    for _ in 0..<5 { window.append(wifi.rssiValue()); usleep(100_000) }
    if window.count > 20 { window.removeFirst(window.count - 20) }
    let swing = window.max()! - window.min()!
    let moving = swing >= threshold
    ticks += 1; if moving { motionTicks += 1 }
    let t = String(format: "%5.1fs", Date().timeIntervalSince(start))
    let bar = String(repeating: "█", count: min(swing * 3, 40))
    print("\(t)  rssi \(window.last!) dBm  swing \(String(format: "%2d", swing))  \(bar)\(moving ? "  << MOTION" : "")")
}
print("\nMotion in \(motionTicks)/\(ticks) half-second slots.")
