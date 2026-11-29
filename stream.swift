import CoreWLAN
import Foundation
setbuf(stdout, nil)
let w = CWWiFiClient.shared().interface()!
while true { print(w.rssiValue(), w.noiseMeasurement()); usleep(100_000) }
