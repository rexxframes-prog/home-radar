// Streams nearby Bluetooth LE devices as JSON lines: {id, rssi, name, kind, type}
// kind = raw source (Apple message type / Other), type = best guess of what the device is.
import CoreBluetooth
import Foundation
setbuf(stdout, nil)

func appleKind(_ t: UInt8) -> String {
    switch t {
    case 0x07: return "AirPods"
    case 0x09: return "AirPlay"
    case 0x05: return "AirDrop"
    case 0x0B: return "Watch"
    case 0x0C: return "Handoff"
    case 0x0E: return "Hotspot"
    case 0x10: return "Apple device"
    case 0x12: return "Find My"
    default:   return "Apple"
    }
}

func classify(name: String, md: [UInt8], services: [String]) -> (kind: String, type: String) {
    let n = name.lowercased()
    let has = { (words: [String]) in words.contains { n.contains($0) } }
    var kind = "", type = ""
    if md.count >= 3 {
        let company = UInt16(md[0]) | UInt16(md[1]) << 8
        if company == 0x004C {
            kind = appleKind(md[2])
            switch md[2] {
            case 0x07: type = "Headphones"
            case 0x09: type = "TV/speaker"
            case 0x0B: type = "Watch"
            case 0x0E: type = "Phone"
            case 0x12:   // Find My: status byte bits 4-5 = device type (per AirGuard research). Best guess.
                let status = md.count > 4 ? md[4] : 0
                type = ["Phone/computer", "Tracker", "Tracker", "Headphones"][Int((status >> 4) & 0x03)]
            default: type = "Phone/computer"
            }
        } else {
            kind = "Other"
            switch company {
            case 0x0006: type = "Computer"       // Microsoft (Windows PC)
            case 0x0075: type = "Samsung device"
            case 0x00E0: type = "Google device"
            case 0x0087: type = "Watch"          // Garmin
            case 0x0171: type = "Amazon device"
            default: break
            }
        }
    }
    if services.contains(where: { ["FEED", "FEEC", "FD5A", "FD84"].contains($0) }) { type = "Tracker" }   // Tile, Galaxy SmartTag
    if services.contains("180D") { type = "Fitness band" }                                             // heart-rate service
    if services.contains("FE2C") && type.isEmpty { type = "Headphones" }                                // Google Fast Pair
    // A name beats everything else.
    if has(["iphone", "pixel", "galaxy s", "phone"]) { type = "Phone" }
    else if has(["ipad", "tab "]) { type = "Tablet" }
    else if has(["macbook", "laptop", "thinkpad"]) { type = "Laptop" }
    else if has(["imac", "mac mini", "mac studio", "desktop", "-pc"]) { type = "Computer" }
    else if has(["watch"]) { type = "Watch" }
    else if has(["airpods", "beats", "buds", "headphone", "bose", "jbl", "wh-", "wf-"]) { type = "Headphones" }
    else if has(["whoop", "fitbit", "oura", "garmin", "polar", "band"]) { type = "Fitness band" }
    else if has(["tile", "airtag", "tag"]) { type = "Tracker" }
    else if has(["tv", "roku", "fire", "sonos", "homepod", "echo"]) { type = "TV/speaker" }
    return (kind, type)
}

final class Scanner: NSObject, CBCentralManagerDelegate {
    var m: CBCentralManager!
    override init() { super.init(); m = CBCentralManager(delegate: self, queue: nil) }
    func centralManagerDidUpdateState(_ c: CBCentralManager) {
        FileHandle.standardError.write("state \(c.state.rawValue)\n".data(using: .utf8)!)
        if c.state == .poweredOn {
            c.scanForPeripherals(withServices: nil, options: [CBCentralManagerScanOptionAllowDuplicatesKey: true])
        }
    }
    func centralManager(_ c: CBCentralManager, didDiscover p: CBPeripheral, advertisementData a: [String: Any], rssi: NSNumber) {
        let r = rssi.intValue
        if r >= 0 { return }   // 127 = no reading
        let name = (a[CBAdvertisementDataLocalNameKey] as? String) ?? p.name ?? ""
        let md = [UInt8]((a[CBAdvertisementDataManufacturerDataKey] as? Data) ?? Data())
        let services = ((a[CBAdvertisementDataServiceUUIDsKey] as? [CBUUID]) ?? []).map { $0.uuidString.uppercased() }
        let (kind, type) = classify(name: name, md: md, services: services)
        let o: [String: Any] = ["id": p.identifier.uuidString, "rssi": r, "name": name, "kind": kind, "type": type]
        print(String(data: try! JSONSerialization.data(withJSONObject: o), encoding: .utf8)!)
    }
}

if CommandLine.arguments.contains("--selftest") {
    assert(classify(name: "WHOOP 4A00000000", md: [], services: []).type == "Fitness band")
    assert(classify(name: "", md: [0x4C, 0x00, 0x12, 0x19, 0x10], services: []).type == "Tracker")    // AirTag
    assert(classify(name: "", md: [0x4C, 0x00, 0x12, 0x19, 0x30], services: []).type == "Headphones")
    assert(classify(name: "", md: [0x4C, 0x00, 0x07, 0x19], services: []).type == "Headphones")
    assert(classify(name: "Sam's iPhone", md: [0x4C, 0x00, 0x10, 0x05], services: []).type == "Phone")
    assert(classify(name: "", md: [0x06, 0x00, 0x01], services: []).type == "Computer")
    print("selftest ok"); exit(0)
}
let scanner = Scanner()
RunLoop.main.run()
