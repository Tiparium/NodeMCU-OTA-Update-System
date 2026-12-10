import AppKit
import CoreLocation
import CoreWLAN
import Foundation
import Security

// Versioned JSON response is the boundary for future Mac-side Wi-Fi operations.
final class WiFiRequest: NSObject, NSApplicationDelegate, CLLocationManagerDelegate {
    private let responseURL: URL
    private let operation: String
    private let targetSSID: String?
    private let targetInterface: String?
    private let manager = CLLocationManager()
    private var finished = false

    init(operation: String, responseURL: URL, targetSSID: String? = nil, targetInterface: String? = nil) {
        self.operation = operation
        self.responseURL = responseURL
        self.targetSSID = targetSSID
        self.targetInterface = targetInterface
        super.init()
        manager.delegate = self
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.activate(ignoringOtherApps: true)
        DispatchQueue.main.asyncAfter(deadline: .now() + 35) { [weak self] in
            self?.finish(status: "timeout", message: "Location permission was not resolved in time.")
        }
        checkAuthorization()
    }

    func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        checkAuthorization()
    }

    private func checkAuthorization() {
        guard !finished else { return }
        switch manager.authorizationStatus {
        case .notDetermined:
            manager.requestWhenInUseAuthorization()
        case .denied, .restricted:
            finish(status: "permission_denied", message: "Location permission is unavailable or denied.")
        default:
            guard let interface = CWWiFiClient.shared().interface() else {
                finish(status: "no_interface", message: "No Wi-Fi interface is available.")
                return
            }
            if operation == "leave-network" {
                guard let ssid = targetSSID, let device = targetInterface,
                      interface.interfaceName == device else {
                    finish(status: "interface_mismatch")
                    return
                }
                guard let current = interface.ssid() else {
                    finish(status: "already_disconnected")
                    return
                }
                guard current == ssid else {
                    finish(status: "different_network")
                    return
                }
                interface.disassociate()
                finish(status: "disassociation_requested")
            } else if operation == "join-saved" {
                guard let ssid = targetSSID, let device = targetInterface,
                      interface.interfaceName == device else {
                    finish(status: "interface_mismatch", message: "Wi-Fi interface does not match the original interface.")
                    return
                }
                joinSaved(interface: interface, ssid: ssid)
            } else if operation == "scan-networks" {
                do {
                    let found = try interface.scanForNetworks(withSSID: nil)
                    let networks: [[String: Any]] = found.compactMap { network in
                        guard let ssid = network.ssid, !ssid.isEmpty else { return nil }
                        return ["ssid": ssid, "rssi": network.rssiValue]
                    }
                    finish(status: "ok", interface: interface.interfaceName, networks: networks)
                } catch {
                    finish(status: "scan_failed", message: "macOS could not scan for nearby Wi-Fi networks.")
                }
            } else {
                guard let ssid = interface.ssid(), !ssid.isEmpty else {
                    guard interface.powerOn() else {
                        finish(status: "wifi_off", message: "Wi-Fi is turned off.", interface: interface.interfaceName)
                        return
                    }
                    if interface.interfaceMode() == .none {
                        finish(status: "disconnected", interface: interface.interfaceName)
                    } else {
                        finish(status: "ssid_unavailable", message: "macOS did not provide a current network name.", interface: interface.interfaceName)
                    }
                    return
                }
                finish(status: "ok", ssid: ssid, interface: interface.interfaceName)
            }
        }
    }

    private func joinSaved(interface: CWInterface, ssid: String) {
        guard let ssidData = ssid.data(using: .utf8) else {
            finish(status: "invalid_ssid")
            return
        }
        // Match the network-password entry, not an unrelated item with the same name.
        // Query the system keychain first, then the normal search list if absent.
        var systemKeychain: SecKeychain?
        let openStatus = SecKeychainOpen("/Library/Keychains/System.keychain", &systemKeychain)
        var query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrAccount as String: ssid,
            kSecAttrDescription as String: "AirPort network password",
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        guard openStatus == errSecSuccess, let keychain = systemKeychain else {
            finish(status: "keychain_failed", message: "macOS could not open the system keychain.",
                   errorCode: Int(openStatus))
            return
        }
        query[kSecMatchSearchList as String] = [keychain]
        var item: CFTypeRef?
        var lookupStatus = SecItemCopyMatching(query as CFDictionary, &item)
        if lookupStatus == errSecItemNotFound {
            query.removeValue(forKey: kSecMatchSearchList as String)
            lookupStatus = SecItemCopyMatching(query as CFDictionary, &item)
        }
        let savedPassword = (item as? Data).flatMap { String(data: $0, encoding: .utf8) }
        let source: String
        if lookupStatus == errSecSuccess, savedPassword != nil {
            source = "saved"
        } else if lookupStatus == errSecItemNotFound {
            source = "none"
        } else {
            finish(status: "keychain_failed", message: "macOS could not access the saved Wi-Fi credential.",
                   errorCode: Int(lookupStatus))
            return
        }
        do {
            let candidates = try interface.scanForNetworks(withSSID: ssidData)
            guard let network = candidates.filter({ $0.ssid == ssid }).max(by: { $0.rssiValue < $1.rssiValue }) else {
                finish(status: "network_not_found", credential: source)
                return
            }
            try interface.associate(to: network, password: savedPassword)
            finish(status: "ok", credential: source)
        } catch {
            finish(status: "join_failed", credential: source, errorCode: (error as NSError).code)
        }
    }

    private func finish(status: String, message: String? = nil,
                        ssid: String? = nil, interface: String? = nil,
                        networks: [[String: Any]]? = nil, credential: String? = nil,
                        errorCode: Int? = nil) {
        guard !finished else { return }
        finished = true
        var response: [String: Any] = ["version": 1, "operation": operation, "status": status]
        if let message = message { response["message"] = message }
        if let ssid = ssid { response["ssid"] = ssid }
        if let interface = interface { response["interface"] = interface }
        if let networks = networks { response["networks"] = networks }
        if let credential = credential { response["credential"] = credential }
        if let errorCode = errorCode { response["error_code"] = errorCode }
        do {
            let data = try JSONSerialization.data(withJSONObject: response, options: [.sortedKeys])
            try data.write(to: responseURL, options: .atomic)
        } catch {
            fputs("Unable to write helper response.\n", stderr)
        }
        NSApp.terminate(nil)
    }
}

@main
struct WiFiHelper {
    static func main() {
        let args = CommandLine.arguments
        guard (args.count == 4 && ["current-ssid", "scan-networks"].contains(args[1]) ||
               args.count == 6 && ["join-saved", "leave-network"].contains(args[1])), args[2] == "--response" else {
            fputs("Usage: MobileNetWiFiHelper OPERATION --response PATH\n", stderr)
            exit(2)
        }
        let delegate = WiFiRequest(operation: args[1], responseURL: URL(fileURLWithPath: args[3]),
                                   targetSSID: args.count == 6 ? args[4] : nil,
                                   targetInterface: args.count == 6 ? args[5] : nil)
        let app = NSApplication.shared
        app.setActivationPolicy(.accessory)
        app.delegate = delegate
        app.run()
        withExtendedLifetime(delegate) {}
    }
}
