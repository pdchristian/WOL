import Foundation

/*
 * Client für den WOL Host Service (Protokoll v4) — analog HostServiceClient.kt.
 * TCP 8765, LF-terminierte JSON-Nachrichten, eine Anfrage → eine Antwort → schließen.
 * Authentifizierung pro Anfrage über username/password.
 * Implementierung über BSD-Sockets (Blocking, auf Worker-Queue).
 */
final class HostServiceClient {

    enum HostResult {
        case ok(body: [String: Any])
        case error(String)
    }

    static let defaultPort = 8765
    private static let statusTimeout = 3000
    private static let cmdTimeout = 10000
    private static let metricsTimeout = 6000
    private static let maxSmall = 4096
    private static let maxMetrics = 16384
    private static let maxBatch = 131072
    static let maxDevices = 4_194_304
    static let errNoResponse = "host_unreachable"
    static let errBadResponse = "bad_response"
    static let errGeneric = "error"
    static let errNetworkUntrusted = "network_untrusted"
    static let errNoConfig = "no_config"
    static let errUnsupported = "unsupported"

    private let port: Int
    private let queue = DispatchQueue(label: "de.wolmanager.hostservice", attributes: .concurrent)

    init(port: Int = HostServiceClient.defaultPort) { self.port = port }

    // ── Öffentliche Befehle ─────────────────────────────────────────────────

    func status(host: String) async -> HostResult {
        await request(host: host, payload: ["command": "status"],
                      timeoutMs: Self.statusTimeout, maxBytes: Self.maxSmall)
    }

    func metrics(host: String, username: String, password: String, watch: [String] = [], apiKey: String = "")
        async -> (HostResult, MetricsSnapshot?) {
        var payload: [String: Any] = ["command": "metrics", "username": username, "password": password]
        if !watch.isEmpty { payload["watch"] = watch }
        // v10: Key der überwachten Inferenz-API (nur im Header der Loopback-Anfragen des Hosts).
        if !apiKey.isEmpty { payload["api_key"] = apiKey }
        let res = await request(host: host, payload: payload,
                                timeoutMs: Self.metricsTimeout, maxBytes: Self.maxMetrics)
        guard case let .ok(body) = res else { return (res, nil) }
        guard let data = try? JSONSerialization.data(withJSONObject: body),
              let snap = try? JSONDecoder().decode(MetricsSnapshot.self, from: data) else {
            return (.error(Self.errBadResponse), nil)
        }
        return (.ok(body: body), snap)
    }

    func shutdown(host: String, username: String, password: String) async -> HostResult {
        await request(host: host, payload: ["command": "shutdown", "username": username, "password": password],
                      timeoutMs: Self.cmdTimeout, maxBytes: Self.maxSmall)
    }

    func reboot(host: String, username: String, password: String) async -> HostResult {
        await request(host: host, payload: ["command": "reboot", "username": username, "password": password],
                      timeoutMs: Self.cmdTimeout, maxBytes: Self.maxSmall)
    }

    /*
     * v12: Geräteliste des Hosts holen ("get_devices") – Parität zu
     * HostServiceClient.kt getDevices(). Der Host schickt pro Gerät NUR
     * name/mac/ip/username/enabled/watch_processes/batches/allow_batch;
     * Passwörter und API-Keys bleiben maschinenlokal und werden nie übertragen.
     * Fehlercodes: network_untrusted / no_config / "Unknown command" (Host < v12
     * → unsupported); alles andere als Rohtext.
     */
    struct HostDevices {
        let hostname: String
        let os: String
        let devices: [[String: Any]]
    }

    func getDevices(host: String, username: String, password: String) async -> (HostResult, HostDevices?) {
        let (res, body) = await sendRaw(host: host,
                                        payload: ["command": "get_devices",
                                                  "username": username, "password": password],
                                        timeoutMs: Self.cmdTimeout, maxBytes: Self.maxDevices)
        guard let b = body else { return (res, nil) }
        guard (b["status"] as? String) == "ok" else {
            // Parität zu Kotlin: Code steht in "error" (no_config / network_untrusted),
            // die "Unknown command"-Meldung eines Hosts < v12 nur in "message".
            let code = (b["error"] as? String) ?? ""
            let msg = (b["message"] as? String) ?? ""
            if code == Self.errNetworkUntrusted || code == Self.errNoConfig { return (.error(code), nil) }
            if msg.lowercased().hasPrefix("unknown command") { return (.error(Self.errUnsupported), nil) }
            return (.error(msg.isEmpty ? (code.isEmpty ? Self.errGeneric : code) : msg), nil)
        }
        let devs = (b["devices"] as? [[String: Any]]) ?? []
        return (.ok(body: b), HostDevices(hostname: (b["hostname"] as? String) ?? "",
                                          os: (b["os"] as? String) ?? "",
                                          devices: devs))
    }

    func runBatch(host: String, script: String, username: String, password: String, timeoutSec: Int)
        async -> (HostResult, BatchResult?) {
        let res = await request(
            host: host,
            payload: ["command": "run_batch", "username": username, "password": password,
                      "script": script, "timeout": timeoutSec],
            timeoutMs: timeoutSec * 1000 + 5000, maxBytes: Self.maxBatch)
        guard case let .ok(body) = res else { return (res, nil) }
        return (.ok(body: body), Self.parseBatch(body))
    }

    /// Wire-Konvertierung: duration_ms darf String sein ("1234"), truncated ebenso ("true").
    static func parseBatch(_ body: [String: Any]) -> BatchResult {
        let exitCode = (body["exit_code"] as? Int) ?? Int((body["exit_code"] as? String) ?? "") ?? -1
        let stdout = (body["stdout"] as? String) ?? ""
        let stderr = (body["stderr"] as? String) ?? ""
        let durationMs: Int64
        if let s = body["duration_ms"] as? String {
            durationMs = Int64(s) ?? 0
        } else if let i = body["duration_ms"] as? Int {
            durationMs = Int64(i)
        } else {
            durationMs = 0
        }
        let truncated: Bool
        if let s = body["truncated"] as? String { truncated = (s == "true") }
        else { truncated = (body["truncated"] as? Bool) ?? false }
        return BatchResult(exitCode: exitCode, stdout: stdout, stderr: stderr,
                           durationMs: durationMs, truncated: truncated)
    }

    /// Schneller TCP-Erreichbarkeitstest (Ping-Ersatz, kein ICMP auf iOS).
    /// Liefert RTT in ms oder nil.
    func ping(host: String, testPort: Int? = nil, timeoutMs: Int = 2000) async -> Int64? {
        let p = testPort ?? Self.defaultPort
        return await withCheckedContinuation { cont in
            queue.async {
                let start = Int64(Date().timeIntervalSince1970 * 1000)
                if let fd = Self.connectIpv4(host: host, port: p, timeoutMs: timeoutMs) {
                    close(fd)
                    cont.resume(returning: Int64(Date().timeIntervalSince1970 * 1000) - start)
                } else {
                    cont.resume(returning: nil)
                }
            }
        }
    }

    // ── Kern: 1 request = 1 response = close ────────────────────────────────

    func request(host: String, payload: [String: Any], timeoutMs: Int, maxBytes: Int) async -> HostResult {
        await withCheckedContinuation { cont in
            queue.async {
                cont.resume(returning: Self.requestSync(host: host, port: self.port, payload: payload,
                                                        timeoutMs: timeoutMs, maxBytes: maxBytes))
            }
        }
    }

    /*
     * Wie request(), gibt aber den kompletten Body zurück (auch bei status != "ok") –
     * nötig, um bei get_devices den Fehlercode (network_untrusted / no_config) und
     * "Unknown command" alter Hosts auswerten zu können. Analog send() in Kotlin.
     */
    private func sendRaw(host: String, payload: [String: Any], timeoutMs: Int, maxBytes: Int)
        async -> (HostResult, [String: Any]?) {
        await withCheckedContinuation { cont in
            queue.async {
                cont.resume(returning: Self.requestRawSync(host: host, port: self.port, payload: payload,
                                                            timeoutMs: timeoutMs, maxBytes: maxBytes))
            }
        }
    }

    /// Blockierend (Worker-Queue): verdrahtet identisch zu Kotlin request()/send().
    /// Gibt (gemapptes Ergebnis, Roh-Body) zurück – Body nil bei Transport-/JSON-Fehler.
    static func requestRawSync(host: String, port: Int, payload: [String: Any],
                               timeoutMs: Int, maxBytes: Int) -> (HostResult, [String: Any]?) {
        // IPv4 gezielt auflösen und jeden A-Record probieren (siehe connectIpv4),
        // damit Host-Namen mit mehreren Adressen / Dual-Stack nicht offline wirken.
        // connectIpv4 liefert einen bereits verbundenen fd inkl. Sende-/Empfangs-Timeout.
        guard let fd = connectIpv4(host: host, port: port, timeoutMs: timeoutMs) else {
            return (.error(errNoResponse), nil)
        }
        defer { close(fd) }

        guard let jsonLine = try? JSONSerialization.data(withJSONObject: payload),
              var sendStr = String(data: jsonLine, encoding: .utf8) else {
            return (.error(errGeneric), nil)
        }
        sendStr += "\n"
        let payloadBytes = [UInt8](sendStr.utf8)
        let sentAll: Bool = payloadBytes.withUnsafeBufferPointer { buf in
            var off = 0
            while off < buf.count {
                let n = Darwin.send(fd, buf.baseAddress! + off, buf.count - off, 0)
                if n <= 0 { return false }
                off += n
            }
            return true
        }
        if !sentAll { return (.error(errNoResponse), nil) }

        guard let line = readLimited(fd, maxBytes: maxBytes) else { return (.error(errNoResponse), nil) }
        guard let data = line.data(using: .utf8),
              let obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else {
            return (.error(errBadResponse), nil)
        }
        return (.ok(body: obj), obj)
    }

    /// Blockierend: Status-Mapping wie bisher (status != "ok" → .error(message)).
    static func requestSync(host: String, port: Int, payload: [String: Any],
                            timeoutMs: Int, maxBytes: Int) -> HostResult {
        let (res, body) = requestRawSync(host: host, port: port, payload: payload,
                                         timeoutMs: timeoutMs, maxBytes: maxBytes)
        guard let obj = body else { return res }
        if (obj["status"] as? String) == "ok" { return .ok(body: obj) }
        if let msg = obj["message"] as? String { return .error(msg) }
        return .error(errGeneric)
    }

    /// Liest bis LF, max maxBytes Zeichen. nil bei sofortigem EOF.
    private static func readLimited(_ fd: Int32, maxBytes: Int) -> String? {
        var buf = [UInt8]()
        var byte = [UInt8](repeating: 0, count: 1)
        while true {
            let n = read(fd, &byte, 1)
            if n <= 0 { return buf.isEmpty ? nil : String(decoding: buf, as: UTF8.self) }
            if byte[0] == UInt8(ascii: "\n") { return String(decoding: buf, as: UTF8.self) }
            buf.append(byte[0])
            if buf.count > maxBytes { return String(decoding: buf, as: UTF8.self) }
        }
    }

    /// FIONBIO = _IOR('f', 127, int) — C-Makro, das Swift nicht importiert.
    private static let fionbio: UInt = 0x8004_667E

    /// TCP-Connect-Helfer (Port-Sweep beim Netzwerk-Scan). true = Verbindung möglich.
    /// Wichtig: Auf iOS/macOS wirkt SO_SNDTIMEO NICHT für connect(). Ohne Non-Blocking-
    /// Connect mit poll() würde connect() auf toten IPs bis zum kompletten
    /// SYN-Retransmission-Fenster (~75 s pro Port) blockieren und den Scan ausbremsen —
    /// Android erzwingt den Timeout dagegen über Socket.connect(addr, timeout).
    static func tcpConnect(host: String, port: Int, timeoutMs: Int) -> Bool {
        let fd = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP)
        guard fd >= 0 else { return false }
        defer { close(fd) }

        // Non-Blocking-Connect (FIONBIO, da SOCK_NONBLOCK/fcntl auf Apple nicht
        // direkt nutzbar): connect() liefert dann EINPROGRESS statt zu blockieren,
        // und poll() setzt den eigentlichen Connect-Timeout durch.
        var nonblock: Int32 = 1
        guard ioctl(fd, fionbio, &nonblock) == 0 else { return false }

        var addr = sockaddr_in()
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = in_port_t(port).bigEndian
        if inet_pton(AF_INET, host, &addr.sin_addr) != 1 {
            addr.sin_addr.s_addr = inet_addr(host)
            if addr.sin_addr.s_addr == INADDR_NONE, let resolved = resolveHost(host) {
                addr.sin_addr.s_addr = resolved
            }
        }

        let rc = withUnsafePointer(to: &addr) { p -> Int32 in
            p.withMemoryRebound(to: sockaddr.self, capacity: 1) { sa in
                connect(fd, sa, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        if rc == 0 { return true } // sofort verbunden
        guard errno == EINPROGRESS || errno == EALREADY || errno == EINTR || errno == EAGAIN else {
            return false // sofort ablehnbar: Host nicht erreichbar
        }

        var pfd = pollfd(fd: fd, events: Int16(POLLIN | POLLOUT), revents: 0)
        guard poll(&pfd, 1, Int32(max(timeoutMs, 1))) > 0 else { return false } // Timeout abgelaufen
        var soErr: Int32 = 0
        var len = socklen_t(MemoryLayout<Int32>.size)
        guard getsockopt(fd, SOL_SOCKET, SO_ERROR, &soErr, &len) == 0 else { return false }
        return soErr == 0 // 0 = Handshake erfolgreich
    }

    /// DNS-Auflösung (erster IPv4-Treffer) — für Aufrufer, die nur eine Adresse brauchen.
    static func resolveHost(_ host: String) -> in_addr_t? {
        var hints = addrinfo(ai_flags: 0, ai_family: AF_INET, ai_socktype: SOCK_STREAM,
                             ai_protocol: IPPROTO_TCP, ai_addrlen: 0, ai_canonname: nil, ai_addr: nil, ai_next: nil)
        var res: UnsafeMutablePointer<addrinfo>?
        guard getaddrinfo(host, nil, &hints, &res) == 0, let r = res else { return nil }
        defer { freeaddrinfo(res) }
        guard let sa = r.pointee.ai_addr else { return nil }
        let sin = sa.withMemoryRebound(to: sockaddr_in.self, capacity: 1) { $0.pointee.sin_addr }
        return sin.s_addr
    }

    /// Verbindet sich zur ersten erreichbaren IPv4-Adresse von `host`. Host-Namen
    /// werden explizit zu IPv4 aufgelöst und jeder A-Record mit einem frischen
    /// Socket probiert (ein fehlgeschlagener connect schließt seinen Socket), damit
    /// ein Gerät mit zusätzlichem IPv6 (AAAA) oder veralteter A-Adresse trotzdem
    /// den IPv4-only Host Service erreicht. Liefert den verbundenen fd oder nil.
    ///
    /// WICHTIG: connect() läuft non-blocking mit poll() (wie tcpConnect).
    /// SO_SNDTIMEO wirkt auf Apple-Plattformen NICHT für connect() — mit
    /// blockierendem connect() lief ein toter Host (Firewall-Drop, hängender
    /// PC) gemessen über den gesetzten Timeout hinaus und im Extremfall ins
    /// komplette SYN-Retransmissions-Fenster (~75 s). Das blockierte statusAll/
    /// metrics über die Watch-Timeouts hinaus → Online-Status "synced nicht mehr".
    static func connectIpv4(host: String, port: Int, timeoutMs: Int) -> Int32? {
        for ip in Ipv4Resolver.resolveAll(host) {
            if let fd = connectCandidate(ip: ip, port: port, timeoutMs: timeoutMs) {
                return fd
            }
        }
        return nil
    }

    /// Ein IPv4-Kandidat: non-blocking connect mit hartem poll-Timeout, danach
    /// zurück in den blockierenden Modus inkl. Sende-/Empfangs-Timeout.
    private static func connectCandidate(ip: String, port: Int, timeoutMs: Int) -> Int32? {
        let fd = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP)
        guard fd >= 0 else { return nil }
        var nonblock: Int32 = 1
        guard ioctl(fd, fionbio, &nonblock) == 0 else { close(fd); return nil }

        var addr = sockaddr_in()
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = in_port_t(port).bigEndian
        if inet_pton(AF_INET, ip, &addr.sin_addr) != 1 {
            let n = inet_addr(ip)
            guard n != INADDR_NONE else { close(fd); return nil }
            addr.sin_addr.s_addr = n
        }

        let rc = withUnsafePointer(to: &addr) { p -> Int32 in
            p.withMemoryRebound(to: sockaddr.self, capacity: 1) { sa in
                connect(fd, sa, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        if rc != 0 {
            // EINPROGRESS = normal für non-blocking; alles andere ist endgültig.
            guard errno == EINPROGRESS || errno == EALREADY || errno == EINTR || errno == EAGAIN else {
                close(fd)
                return nil
            }
            var pfd = pollfd(fd: fd, events: Int16(POLLIN | POLLOUT), revents: 0)
            guard poll(&pfd, 1, Int32(max(timeoutMs, 1))) > 0 else { close(fd); return nil }
            var soErr: Int32 = 0
            var len = socklen_t(MemoryLayout<Int32>.size)
            guard getsockopt(fd, SOL_SOCKET, SO_ERROR, &soErr, &len) == 0, soErr == 0 else {
                close(fd)
                return nil
            }
        }
        // Handshake durch: blockierender Modus + Timeouts für die Lese-/Schreibphase.
        var block: Int32 = 0
        guard ioctl(fd, fionbio, &block) == 0 else { close(fd); return nil }
        var tv = timeval(tv_sec: timeoutMs / 1000, tv_usec: __darwin_suseconds_t((timeoutMs % 1000) * 1000))
        setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, socklen_t(MemoryLayout<timeval>.size))
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, socklen_t(MemoryLayout<timeval>.size))
        return fd
    }

    /// Diagnose für die UI: DNS-Auflösung + TCP-Erreichbarkeit pro IPv4-Kandidat.
    /// Zeigt, WARUM ein Gerät offline ist (Name nicht auflösbar vs. Dienst antwortet nicht).
    struct CandidateResult { let address: String; let ok: Bool; let rttMs: Int64; let error: String }
    struct HostDiagnosis { let host: String; let resolved: Bool; let candidates: [CandidateResult]; let resolveError: String }

    func diagnose(host: String, timeoutMs: Int = 2000) async -> HostDiagnosis {
        await withCheckedContinuation { cont in
            queue.async {
                let ips = Ipv4Resolver.resolveAll(host)
                if host.trimmingCharacters(in: .whitespaces).isEmpty {
                    cont.resume(returning: HostDiagnosis(host: host, resolved: false, candidates: [], resolveError: "no_ip"))
                    return
                }
                if ips.isEmpty {
                    cont.resume(returning: HostDiagnosis(host: host, resolved: false, candidates: [], resolveError: "no_ipv4_record"))
                    return
                }
                let results = ips.map { ip -> CandidateResult in
                    let start = Int64(Date().timeIntervalSince1970 * 1000)
                    if let fd = Self.connectOne(ip: ip, port: self.port, timeoutMs: timeoutMs) {
                        close(fd)
                        return CandidateResult(address: ip, ok: true, rttMs: Int64(Date().timeIntervalSince1970 * 1000) - start, error: "")
                    }
                    return CandidateResult(address: ip, ok: false, rttMs: Int64(Date().timeIntervalSince1970 * 1000) - start, error: "unreachable")
                }
                cont.resume(returning: HostDiagnosis(host: host, resolved: true, candidates: results, resolveError: ""))
            }
        }
    }

    /// Einzelnen IPv4-Punkt verbinden (für Diagnose); aufrufenderseitig schließen.
    private static func connectOne(ip: String, port: Int, timeoutMs: Int) -> Int32? {
        let fd = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP)
        guard fd >= 0 else { return nil }
        var tv = timeval(tv_sec: timeoutMs / 1000, tv_usec: __darwin_suseconds_t((timeoutMs % 1000) * 1000))
        setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, socklen_t(MemoryLayout<timeval>.size))
        var addr = sockaddr_in()
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = in_port_t(port).bigEndian
        guard inet_pton(AF_INET, ip, &addr.sin_addr) == 1 else { close(fd); return nil }
        let ok: Bool = withUnsafePointer(to: &addr) { p in
            p.withMemoryRebound(to: sockaddr.self, capacity: 1) { sa in
                connect(fd, sa, socklen_t(MemoryLayout<sockaddr_in>.size)) == 0
            }
        }
        if !ok { close(fd); return nil }
        return fd
    }
}
