import XCTest
@testable import WolManager

final class ValidationTests: XCTestCase {

    func testValidMacs() {
        XCTAssertTrue(Validation.isValidMac("AA:BB:CC:DD:EE:FF"))
        XCTAssertTrue(Validation.isValidMac("aa-bb-cc-dd-ee-ff"))
        XCTAssertTrue(Validation.isValidMac(" 01:23:45:67:89:ab "))
        XCTAssertFalse(Validation.isValidMac("AA:BB:CC:DD:EE"))
        XCTAssertFalse(Validation.isValidMac("GG:BB:CC:DD:EE:FF"))
        XCTAssertFalse(Validation.isValidMac(""))
    }

    func testValidIpv4() {
        XCTAssertTrue(Validation.isValidIpv4("192.168.1.1"))
        XCTAssertTrue(Validation.isValidIpv4("255.255.255.255"))
        XCTAssertTrue(Validation.isValidIpv4("0.0.0.0"))
        XCTAssertFalse(Validation.isValidIpv4("256.1.1.1"))
        XCTAssertFalse(Validation.isValidIpv4("192.168.1"))
        XCTAssertFalse(Validation.isValidIpv4("192.168.1.1.1"))
    }

    func testIpOrHostname() {
        XCTAssertTrue(Validation.isValidIpOrHostname("")) // optional
        XCTAssertTrue(Validation.isValidIpOrHostname("192.168.1.10"))
        XCTAssertTrue(Validation.isValidIpOrHostname("buero-pc"))
        XCTAssertTrue(Validation.isValidIpOrHostname("pc.lan.local"))
        XCTAssertFalse(Validation.isValidIpOrHostname("-bad"))
        XCTAssertFalse(Validation.isValidIpOrHostname("bad-"))
    }

    func testPorts() {
        XCTAssertTrue(Validation.isValidPort(1))
        XCTAssertTrue(Validation.isValidPort(65535))
        XCTAssertFalse(Validation.isValidPort(0))
        XCTAssertFalse(Validation.isValidPort(65536))
    }

    func testNormalizeMac() {
        XCTAssertEqual(Validation.normalizeMac("aa-bb-cc-dd-ee-ff"), "AA:BB:CC:DD:EE:FF")
        XCTAssertEqual(Validation.normalizeMac(" aa bb cc dd ee ff "), "AA:BB:CC:DD:EE:FF")
    }
}

/*
 * Merge-Planung "Von Host laden" — Parallellaunch zu DeviceMergeTest.kt.
 * Klasse in dieser Datei, damit kein zusätzlicher pbxproj-Eintrag nötig ist.
 */
final class DeviceMergeTests: XCTestCase {

    private func existingDevices() -> [Device] {
        [
            Device(id: "m1", name: "Gaming-PC", mac: "AA:BB:CC:DD:EE:FF", ip: "192.168.2.40",
                   username: "admin", enabled: true, watchProcesses: ["llama-server.exe:8080"]),
            Device(id: "m2", name: "NAS", mac: "11:22:33:44:55:66", ip: "192.168.2.9",
                   enabled: false),
        ]
    }

    func testParseSkipsInvalidAndCapsName() {
        let arr: [[String: Any]] = [
            ["name": "", "mac": "AA:BB:CC:DD:EE:FF"],   // kein Name → skip
            ["name": "Ohne MAC"],                        // keine MAC → skip
            ["name": "Kaputt", "mac": "XX:YY"],          // MAC-Format → skip
            ["name": String(repeating: "x", count: 80), "mac": "11:22:33:44:55:66"],
        ]
        let (entries, skipped) = DeviceMerge.parse(arr)
        XCTAssertEqual(skipped, 3)
        XCTAssertEqual(entries.count, 1)
        XCTAssertEqual(entries[0].name.count, DeviceMerge.maxNameChars)
    }

    func testMatchMacThenIpThenName() {
        let existing = existingDevices()
        let byMac = IncomingDevice(name: "umbenannt", mac: "aa-bb-cc-dd-ee-ff", ip: "10.0.0.5",
                                   username: "", enabled: true, watch: [], batches: [], allowBatch: nil)
        XCTAssertEqual(DeviceMerge.matchOf(byMac, existing)?.id, "m1")
        let byIp = IncomingDevice(name: "neu", mac: "99:88:77:66:55:44", ip: "192.168.2.9",
                                  username: "", enabled: true, watch: [], batches: [], allowBatch: nil)
        XCTAssertEqual(DeviceMerge.matchOf(byIp, existing)?.id, "m2")
        let byName = IncomingDevice(name: "NAS", mac: "99:88:77:66:55:44", ip: "",
                                    username: "", enabled: true, watch: [], batches: [], allowBatch: nil)
        XCTAssertEqual(DeviceMerge.matchOf(byName, existing)?.id, "m2")
    }

    func testPlanActions() {
        let existing = existingDevices()
        let same = IncomingDevice(name: "Gaming-PC", mac: "AA:BB:CC:DD:EE:FF", ip: "192.168.2.40",
                                  username: "admin", enabled: true,
                                  watch: ["llama-server.exe:8080"], batches: [], allowBatch: nil)
        let changed = IncomingDevice(name: "Gaming-PC", mac: "AA:BB:CC:DD:EE:FF", ip: "192.168.2.41",
                                     username: "admin", enabled: true, watch: [], batches: [], allowBatch: nil)
        let neu = IncomingDevice(name: "Studio", mac: "74:D3:1F:9A:00:22", ip: "192.168.2.62",
                                 username: "", enabled: true, watch: [], batches: [], allowBatch: nil)
        let plan = DeviceMerge.plan([same, changed, neu], existing)
        XCTAssertEqual(plan.map { $0.action }, [.unchanged, .update, .new])
        XCTAssertEqual(plan[0].matchedId, "m1")
        XCTAssertNil(plan[2].matchedId)
    }

    func testBatchContentWithoutIdsCountsAsSame() {
        let d = Device(id: "m1", name: "Gaming-PC", mac: "AA:BB:CC:DD:EE:FF", ip: "192.168.2.40",
                       username: "admin", enabled: true,
                       batches: [BatchDef(id: "b-local", name: "Update", script: "winget upgrade", timeout: 120)],
                       watchProcesses: ["llama-server.exe:8080"])
        let inc = IncomingDevice(name: "Gaming-PC", mac: "AA:BB:CC:DD:EE:FF", ip: "192.168.2.40",
                                 username: "admin", enabled: true, watch: ["llama-server.exe:8080"],
                                 batches: [BatchDef(id: "b-import", name: "Update", script: "winget upgrade", timeout: 120)],
                                 allowBatch: nil)
        XCTAssertFalse(DeviceMerge.differs(inc, d))
    }

    func testApplyKeepsSecretsAndEmptyListsMeanKeep() {
        let base = Device(id: "m1", name: "alt", mac: "AA:BB:CC:DD:EE:FF", ip: "192.168.2.40",
                          username: "admin", password: "geheim", apiKey: "key-1",
                          batches: [BatchDef(id: "b1", name: "B", script: "s", timeout: 30)],
                          watchProcesses: ["proc:1"])
        let inc = IncomingDevice(name: "neu", mac: "aa:bb:cc:dd:ee:ff", ip: "192.168.2.45",
                                 username: "admin2", enabled: false, watch: [], batches: [], allowBatch: nil)
        let merged = DeviceMerge.apply(inc, base)
        XCTAssertEqual(merged.name, "neu")
        XCTAssertEqual(merged.mac, "AA:BB:CC:DD:EE:FF")
        XCTAssertEqual(merged.ip, "192.168.2.45")
        XCTAssertEqual(merged.username, "admin2")
        XCTAssertFalse(merged.enabled)
        XCTAssertEqual(merged.password, "geheim")        // Secrets überleben das Merge
        XCTAssertEqual(merged.apiKey, "key-1")
        XCTAssertEqual(merged.watchProcesses, ["proc:1"]) // leere Incoming-Liste = behalten
        XCTAssertEqual(merged.batches.count, 1)
        XCTAssertEqual(merged.id, "m1")
    }

    func testApplyNewDeviceHasNoSecrets() {
        let inc = IncomingDevice(name: "Studio", mac: "74:D3:1F:9A:00:22", ip: "192.168.2.62",
                                 username: "", enabled: true, watch: ["srv:8080"], batches: [], allowBatch: true)
        let dev = DeviceMerge.apply(inc, nil)
        XCTAssertEqual(dev.id, "")
        XCTAssertEqual(dev.password, "")
        XCTAssertEqual(dev.apiKey, "")
        XCTAssertTrue(dev.allowBatch)
        XCTAssertEqual(dev.watchProcesses, ["srv:8080"])
    }

    func testWatchDedupCapAndBatchDefaults() {
        let arr: [[String: Any]] = [[
            "name": "Cap-PC", "mac": "AA:BB:CC:DD:EE:FF",
            "watch_processes": (0...10).map { "p\($0 % 4):\($0)" } + ["p0:0"],
            "batches": [["name": "ohne script", "script": "  "], ["name": "ok", "script": "echo"]],
        ]]
        let (entries, skipped) = DeviceMerge.parse(arr)
        XCTAssertEqual(skipped, 0)
        XCTAssertEqual(entries.count, 1)
        let inc = entries[0]
        XCTAssertEqual(inc.watch.count, DeviceMerge.maxWatchEntries)
        XCTAssertEqual(inc.watch.first, "p0:0")
        XCTAssertEqual(inc.batches.count, 1)
        XCTAssertEqual(inc.batches[0].id, "b-import")
        XCTAssertEqual(inc.batches[0].timeout, 120)
        XCTAssertNil(inc.allowBatch)
    }
}
