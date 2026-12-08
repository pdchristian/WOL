import XCTest
@testable import WolManager

/// Reine Kandidaten-Erkennung – Parität zu tests/test_shared_password.py (Desktop)
/// und SharedSecretTest.kt (Android).
final class SharedSecretTests: XCTestCase {

    private let stored: [(id: String, apiKey: String)] = [
        ("src", "sk-eins"),
        ("a", "sk-anderer"),
        ("b", "sk-eins"),
        ("c", ""),
    ]

    func testSkippedWhenKeyEmpty() {
        // Leeres Feld = gespeicherten Key behalten → nie fragen (wie Desktop/Mobile-UI).
        XCTAssertEqual(SharedSecret.apiKeyShareIds(stored, key: "", excludeId: "src"), [])
    }

    func testSkipsSourceAndIdentical() {
        XCTAssertEqual(SharedSecret.apiKeyShareIds(stored, key: "sk-eins", excludeId: "src"), ["a", "c"])
    }

    func testEmptyWhenNothingWouldChange() {
        let same: [(id: String, apiKey: String)] = [("src", "sk-x"), ("a", "sk-x")]
        XCTAssertEqual(SharedSecret.apiKeyShareIds(same, key: "sk-x", excludeId: "src"), [])
    }

    func testCoversEveryOtherDevice() {
        // Anders als beim Passwort: kein Benutzer-Filter, der Key gehört zum Server.
        XCTAssertEqual(SharedSecret.apiKeyShareIds(stored, key: "neu", excludeId: "src"), ["a", "b", "c"])
    }
}
