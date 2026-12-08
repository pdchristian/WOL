import Foundation

/*
 * Datenmodelle — kompatibel zum Windows-Format (devices.json / schedules.json /
 * logs.json / settings.json). devices.json ist ein JSON-ARRAY von Device
 * (Desktop-Kompatibilität). Persistierung in snake_case, im Code camelCase.
 */

enum ConnState: String {
    case unknown = "unknown"
    case online = "online"
    case offline = "offline"
    case waking = "waking"
}

struct BatchDef: Codable, Equatable {
    var id: String = ""
    var name: String = ""
    var script: String = ""
    var timeout: Int = 120

    init(id: String = "", name: String = "", script: String = "", timeout: Int = 120) {
        self.id = id; self.name = name; self.script = script; self.timeout = timeout
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decodeIfPresent(String.self, forKey: .id) ?? ""
        name = try c.decodeIfPresent(String.self, forKey: .name) ?? ""
        script = try c.decodeIfPresent(String.self, forKey: .script) ?? ""
        timeout = try c.decodeIfPresent(Int.self, forKey: .timeout) ?? 120
    }
}

/// Persistiertes Geräteformat. `password` wird vor dem Schreiben geleert und
/// separat im SecureStore (Keychain) abgelegt. `shutdownMethod` wird nur der
/// Windows-Roundtrip-Kompatibilität willen mitgeführt und nie ausgewertet.
struct Device: Codable, Equatable {
    var id: String = ""
    var name: String = ""
    var mac: String = ""
    var ip: String = ""
    var username: String = ""
    var password: String = ""
    var enabled: Bool = true
    var batches: [BatchDef] = []
    var allowBatch: Bool = false
    var shutdownMethod: String = "host_service"
    var watchProcesses: [String] = []
    /// API-Key der überwachten Inferenz-API (Protokoll v10). Wie `password` nur ein
    /// Transportfeld — persistiert wird er im Keychain, devices.json bleibt frei davon.
    var apiKey: String = ""

    enum CodingKeys: String, CodingKey {
        case id, name, mac, ip, username, password, enabled, batches
        case allowBatch = "allow_batch"
        case shutdownMethod = "shutdown_method"
        case watchProcesses = "watch_processes"
        case apiKey = "api_key"
    }

    init(id: String = "", name: String = "", mac: String = "", ip: String = "",
         username: String = "", password: String = "", enabled: Bool = true,
         batches: [BatchDef] = [], allowBatch: Bool = false,
         shutdownMethod: String = "host_service", watchProcesses: [String] = [],
         apiKey: String = "") {
        self.id = id; self.name = name; self.mac = mac; self.ip = ip
        self.username = username; self.password = password; self.enabled = enabled
        self.batches = batches; self.allowBatch = allowBatch
        self.shutdownMethod = shutdownMethod; self.watchProcesses = watchProcesses
        self.apiKey = apiKey
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decodeIfPresent(String.self, forKey: .id) ?? ""
        name = try c.decodeIfPresent(String.self, forKey: .name) ?? ""
        mac = try c.decodeIfPresent(String.self, forKey: .mac) ?? ""
        ip = try c.decodeIfPresent(String.self, forKey: .ip) ?? ""
        username = try c.decodeIfPresent(String.self, forKey: .username) ?? ""
        password = try c.decodeIfPresent(String.self, forKey: .password) ?? ""
        enabled = try c.decodeIfPresent(Bool.self, forKey: .enabled) ?? true
        batches = try c.decodeIfPresent([BatchDef].self, forKey: .batches) ?? []
        allowBatch = try c.decodeIfPresent(Bool.self, forKey: .allowBatch) ?? false
        shutdownMethod = try c.decodeIfPresent(String.self, forKey: .shutdownMethod) ?? "host_service"
        watchProcesses = try c.decodeIfPresent([String].self, forKey: .watchProcesses) ?? []
        apiKey = try c.decodeIfPresent(String.self, forKey: .apiKey) ?? ""
    }
}

struct ScheduleDef: Codable, Equatable {
    var id: String = ""
    var deviceId: String = ""
    var hour: Int = 0
    var minute: Int = 0
    var days: [String] = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    var enabled: Bool = true
    var action: String = "wake"
    var lastRun: Int64 = 0

    var isWake: Bool { action.lowercased() != "shutdown" }

    enum CodingKeys: String, CodingKey {
        case id, hour, minute, days, enabled, action
        case deviceId = "device_id"
        case lastRun = "last_run"
    }

    init(id: String = "", deviceId: String = "", hour: Int = 0, minute: Int = 0,
         days: [String] = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
         enabled: Bool = true, action: String = "wake", lastRun: Int64 = 0) {
        self.id = id; self.deviceId = deviceId; self.hour = hour; self.minute = minute
        self.days = days; self.enabled = enabled; self.action = action; self.lastRun = lastRun
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decodeIfPresent(String.self, forKey: .id) ?? ""
        deviceId = try c.decodeIfPresent(String.self, forKey: .deviceId) ?? ""
        hour = try c.decodeIfPresent(Int.self, forKey: .hour) ?? 0
        minute = try c.decodeIfPresent(Int.self, forKey: .minute) ?? 0
        days = try c.decodeIfPresent([String].self, forKey: .days) ?? ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        enabled = try c.decodeIfPresent(Bool.self, forKey: .enabled) ?? true
        action = try c.decodeIfPresent(String.self, forKey: .action) ?? "wake"
        lastRun = try c.decodeIfPresent(Int64.self, forKey: .lastRun) ?? 0
    }
}

struct LogEntry: Codable, Equatable {
    var ts: Int64 = 0
    var device: String = ""
    var level: String = "info"
    var msg: String = ""

    init(ts: Int64 = 0, device: String = "", level: String = "info", msg: String = "") {
        self.ts = ts; self.device = device; self.level = level; self.msg = msg
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        ts = try c.decodeIfPresent(Int64.self, forKey: .ts) ?? 0
        device = try c.decodeIfPresent(String.self, forKey: .device) ?? ""
        level = try c.decodeIfPresent(String.self, forKey: .level) ?? "info"
        msg = try c.decodeIfPresent(String.self, forKey: .msg) ?? ""
    }
}

struct AppSettings: Codable, Equatable {
    var broadcastIp: String = "255.255.255.255"
    var broadcastPort: Int = 9
    var language: String = ""          // "" = Systemsprache
    var displayMode: String = "auto"
    var autoUpdate: Bool = true
    var interval: String = "168"       // Prüfintervall in Stunden
    var maxLogs: Int = 100
    var defaultShutdownMethod: String = "host_service"
    /// Sortierung der Geräteliste: name|ip|mac|status — auch für die Watch.
    var deviceSort: String = "name"

    enum CodingKeys: String, CodingKey {
        case broadcastIp = "broadcast_ip"
        case broadcastPort = "broadcast_port"
        case language
        case displayMode = "display_mode"
        case autoUpdate = "auto_update"
        case interval
        case maxLogs = "max_logs"
        case defaultShutdownMethod = "default_shutdown_method"
        case deviceSort = "device_sort"
    }

    init(broadcastIp: String = "255.255.255.255", broadcastPort: Int = 9, language: String = "",
         displayMode: String = "auto", autoUpdate: Bool = true, interval: String = "168",
         maxLogs: Int = 100, defaultShutdownMethod: String = "host_service",
         deviceSort: String = "name") {
        self.broadcastIp = broadcastIp; self.broadcastPort = broadcastPort; self.language = language
        self.displayMode = displayMode; self.autoUpdate = autoUpdate; self.interval = interval
        self.maxLogs = maxLogs; self.defaultShutdownMethod = defaultShutdownMethod
        self.deviceSort = deviceSort
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        broadcastIp = try c.decodeIfPresent(String.self, forKey: .broadcastIp) ?? "255.255.255.255"
        broadcastPort = try c.decodeIfPresent(Int.self, forKey: .broadcastPort) ?? 9
        language = try c.decodeIfPresent(String.self, forKey: .language) ?? ""
        displayMode = try c.decodeIfPresent(String.self, forKey: .displayMode) ?? "auto"
        autoUpdate = try c.decodeIfPresent(Bool.self, forKey: .autoUpdate) ?? true
        interval = try c.decodeIfPresent(String.self, forKey: .interval) ?? "168"
        maxLogs = try c.decodeIfPresent(Int.self, forKey: .maxLogs) ?? 100
        defaultShutdownMethod = try c.decodeIfPresent(String.self, forKey: .defaultShutdownMethod) ?? "host_service"
        deviceSort = try c.decodeIfPresent(String.self, forKey: .deviceSort) ?? "name"
    }
}

/// Vom Netzwerk-Scanner gefundener Host (MAC bleibt auf iOS leer).
struct DiscoveredHost: Equatable {
    var hostname: String
    var ipv4: String
    var mac: String = ""
    var openPorts: [Int] = []
    var known: Bool = false
}

// ── Host-Service: metrics / run_batch (Wire-Format v4, snake_case) ──────────

struct MetricsSnapshot: Codable, Equatable {
    var protocolVersion: Int = 0
    var hostname: String = ""
    var cpu: Double?
    var cpuCount: Int?
    var ramUsed: Double?
    var ramTotal: Double?
    var uptime: Double?
    var gpu: Double?
    var vramUsed: Double?
    var vramTotal: Double?
    var gpuName: String?
    var processes: [String: WatchInfo] = [:]

    enum CodingKeys: String, CodingKey {
        case protocolVersion = "protocol"
        case hostname, cpu
        case cpuCount = "cpu_count"
        case ramUsed = "ram_used"
        case ramTotal = "ram_total"
        case uptime, gpu
        case vramUsed = "vram_used"
        case vramTotal = "vram_total"
        case gpuName = "gpu_name"
        case processes
    }

    init(protocolVersion: Int = 0, hostname: String = "", cpu: Double? = nil, cpuCount: Int? = nil,
         ramUsed: Double? = nil, ramTotal: Double? = nil, uptime: Double? = nil, gpu: Double? = nil,
         vramUsed: Double? = nil, vramTotal: Double? = nil, gpuName: String? = nil,
         processes: [String: WatchInfo] = [:]) {
        self.protocolVersion = protocolVersion; self.hostname = hostname; self.cpu = cpu
        self.cpuCount = cpuCount; self.ramUsed = ramUsed; self.ramTotal = ramTotal
        self.uptime = uptime; self.gpu = gpu; self.vramUsed = vramUsed; self.vramTotal = vramTotal
        self.gpuName = gpuName; self.processes = processes
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        protocolVersion = try c.decodeIfPresent(Int.self, forKey: .protocolVersion) ?? 0
        hostname = try c.decodeIfPresent(String.self, forKey: .hostname) ?? ""
        cpu = try c.decodeIfPresent(Double.self, forKey: .cpu)
        cpuCount = try c.decodeIfPresent(Int.self, forKey: .cpuCount)
        ramUsed = try c.decodeIfPresent(Double.self, forKey: .ramUsed)
        ramTotal = try c.decodeIfPresent(Double.self, forKey: .ramTotal)
        uptime = try c.decodeIfPresent(Double.self, forKey: .uptime)
        gpu = try c.decodeIfPresent(Double.self, forKey: .gpu)
        vramUsed = try c.decodeIfPresent(Double.self, forKey: .vramUsed)
        vramTotal = try c.decodeIfPresent(Double.self, forKey: .vramTotal)
        gpuName = try c.decodeIfPresent(String.self, forKey: .gpuName)
        processes = try c.decodeIfPresent([String: WatchInfo].self, forKey: .processes) ?? [:]
    }
}

/// Durchsatz eines geladenen llama.cpp-Modells (Host-Protokoll v5).
struct ModelMetric: Codable, Equatable {
    var promptTps: Double?
    var predictedTps: Double?
    /// Summe aus `llamacpp:prompt_tokens_total` + `llamacpp:n_decode_total`, wächst fortlaufend.
    var totalTokens: Double?

    enum CodingKeys: String, CodingKey {
        case promptTps = "prompt_tps"
        case predictedTps = "predicted_tps"
        case totalTokens = "total_tokens"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        promptTps = try c.decodeIfPresent(Double.self, forKey: .promptTps)
        predictedTps = try c.decodeIfPresent(Double.self, forKey: .predictedTps)
        totalTokens = try c.decodeIfPresent(Double.self, forKey: .totalTokens)
    }
}

/// Anzeige-Zusatz aus der API-Probe des Hosts (Host-Protokoll v7).
struct ApiInfo: Codable, Equatable {
    var server: String?
    var context: Int?
    var slots: Int?
    var modelAlias: String?

    enum CodingKeys: String, CodingKey {
        case server, context, slots
        case modelAlias = "model_alias"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        server = try c.decodeIfPresent(String.self, forKey: .server)
        context = try c.decodeIfPresent(Int.self, forKey: .context)
        slots = try c.decodeIfPresent(Int.self, forKey: .slots)
        modelAlias = try c.decodeIfPresent(String.self, forKey: .modelAlias)
    }
}

/// Ein Eintrag aus metrics.processes.
struct WatchInfo: Codable, Equatable {
    var running: Bool = false
    var count: Int?
    var pid: Int?
    var cpu: Double?
    var ram: Double?
    var uptime: Double?
    var model: String?
    var apiPort: Int?
    var apiPortOpen: Bool?
    /// v7: /v1/models antwortete 200 mit JSON (OpenAI-Vertrag erfüllt).
    var apiUp: Bool?
    /// v7: "llama.cpp" | "openai" | "unknown".
    var apiKind: String?
    /// v7: geantwortete Endpunkte (models/health/props/metrics).
    var apiFeatures: [String] = []
    /// v7: Server-Build, Kontextgröße, Slots.
    var apiInfo: ApiInfo?
    var models: [String] = []
    var modelMetrics: [String: ModelMetric] = [:]
    /// v11: jedes gelistete Modell mit Status ("loaded"/"sleeping"/"unloaded").
    var modelStates: [String: String] = [:]
    /// v9: laufende Requests an der überwachten API — steuert den Inferenz-Blitz.
    var requestsActive: Int?

    enum CodingKeys: String, CodingKey {
        case running, count, pid, cpu, ram, uptime, model
        case apiPort = "api_port"
        case apiPortOpen = "api_port_open"
        case apiUp = "api_up"
        case apiKind = "api_kind"
        case apiFeatures = "api_features"
        case apiInfo = "api_info"
        case models
        case modelMetrics = "model_metrics"
        case modelStates = "model_states"
        case requestsActive = "requests_active"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        running = try c.decodeIfPresent(Bool.self, forKey: .running) ?? false
        count = try c.decodeIfPresent(Int.self, forKey: .count)
        pid = try c.decodeIfPresent(Int.self, forKey: .pid)
        cpu = try c.decodeIfPresent(Double.self, forKey: .cpu)
        ram = try c.decodeIfPresent(Double.self, forKey: .ram)
        uptime = try c.decodeIfPresent(Double.self, forKey: .uptime)
        model = try c.decodeIfPresent(String.self, forKey: .model)
        apiPort = try c.decodeIfPresent(Int.self, forKey: .apiPort)
        apiPortOpen = try c.decodeIfPresent(Bool.self, forKey: .apiPortOpen)
        apiUp = try c.decodeIfPresent(Bool.self, forKey: .apiUp)
        apiKind = try c.decodeIfPresent(String.self, forKey: .apiKind)
        apiFeatures = try c.decodeIfPresent([String].self, forKey: .apiFeatures) ?? []
        apiInfo = try c.decodeIfPresent(ApiInfo.self, forKey: .apiInfo)
        models = try c.decodeIfPresent([String].self, forKey: .models) ?? []
        modelMetrics = try c.decodeIfPresent([String: ModelMetric].self,
                                             forKey: .modelMetrics) ?? [:]
        modelStates = try c.decodeIfPresent([String: String].self,
                                            forKey: .modelStates) ?? [:]
        requestsActive = try c.decodeIfPresent(Int.self, forKey: .requestsActive)
    }
}

/// Antwort des Host-Service-Befehls "run_batch".
struct BatchResult: Codable, Equatable {
    var exitCode: Int = -1
    var stdout: String = ""
    var stderr: String = ""
    var durationMs: Int64 = 0
    var truncated: Bool = false

    enum CodingKeys: String, CodingKey {
        case exitCode = "exit_code"
        case stdout, stderr
        case durationMs = "duration_ms"
        case truncated
    }
}
