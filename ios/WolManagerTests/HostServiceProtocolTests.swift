import XCTest
@testable import WolManager

/* Host-Service-Antworten (Protokoll v4/v5) gegen die Datenmodelle — analog HostServiceProtocolTest.kt. */
final class HostServiceProtocolTests: XCTestCase {

    func testMetricsFullResponse() throws {
        // Beispiel analog protocol/SPEC.md (v4)
        let body = """
        {
          "status": "ok",
          "protocol": 4,
          "hostname": "BUERO-PC",
          "cpu": 12.5,
          "cpu_count": 8,
          "ram_used": 8589934592,
          "ram_total": 17179869184,
          "uptime": 3600,
          "gpu": 42.0,
          "vram_used": 2147483648,
          "vram_total": 8589934592,
          "gpu_name": "NVIDIA GeForce RTX 3060",
          "processes": {
            "llama-server.exe": {
              "running": true, "count": 1, "pid": 4242,
              "cpu": 3.2, "ram": 1073741824, "uptime": 300,
              "model": "mistral-7b.gguf", "api_port": 8080, "api_port_open": true,
              "models": ["mistral-7b.gguf"],
              "model_states": { "mistral-7b.gguf": "loaded", "kolibri-1.1-256k": "unloaded" },
              "model_metrics": {
                "mistral-7b.gguf": { "prompt_tps": 261.15, "predicted_tps": 26.65, "total_tokens": 77427 }
              }
            },
            "notepad.exe": { "running": false, "count": 0 }
          }
        }
        """
        let m = try JSONDecoder().decode(MetricsSnapshot.self, from: Data(body.utf8))
        XCTAssertEqual(m.protocolVersion, 4)
        XCTAssertEqual(m.hostname, "BUERO-PC")
        XCTAssertEqual(m.cpuCount, 8)
        XCTAssertEqual(m.ramUsed! / 1_073_741_824.0, 8.0, accuracy: 0.001)
        XCTAssertEqual(m.ramTotal! / 1_073_741_824.0, 16.0, accuracy: 0.001)
        XCTAssertEqual(m.gpu!, 42.0, accuracy: 0.001)
        XCTAssertEqual(m.processes.count, 2)
        let llama = m.processes["llama-server.exe"]!
        XCTAssertTrue(llama.running)
        XCTAssertEqual(llama.pid, 4242)
        XCTAssertEqual(llama.apiPort, 8080)
        XCTAssertEqual(llama.apiPortOpen, true)
        XCTAssertEqual(llama.models, ["mistral-7b.gguf"])
        // v5: per-model throughput (t/s) + total tokens (prompt+decode sum).
        XCTAssertEqual(llama.modelMetrics["mistral-7b.gguf"]!.promptTps!, 261.15, accuracy: 0.001)
        XCTAssertEqual(llama.modelMetrics["mistral-7b.gguf"]!.predictedTps!, 26.65, accuracy: 0.001)
        XCTAssertEqual(llama.modelMetrics["mistral-7b.gguf"]!.totalTokens!, 77427.0, accuracy: 0.001)
        // v11: jedes gelistete Modell mit Status — auch ein entladenes.
        XCTAssertEqual(llama.modelStates["mistral-7b.gguf"], "loaded")
        XCTAssertEqual(llama.modelStates["kolibri-1.1-256k"], "unloaded")
        let notepad = m.processes["notepad.exe"]!
        XCTAssertEqual(notepad.running, false)
        XCTAssertNil(notepad.pid)
        XCTAssertTrue(notepad.modelMetrics.isEmpty)
        XCTAssertTrue(notepad.modelStates.isEmpty)
    }

    func testMetricsMinimalResponse() throws {
        let body = """
        {"status":"ok","protocol":4,"hostname":"PC","cpu":1.0}
        """
        let m = try JSONDecoder().decode(MetricsSnapshot.self, from: Data(body.utf8))
        XCTAssertEqual(m.protocolVersion, 4)
        XCTAssertNil(m.gpu)
        XCTAssertTrue(m.processes.isEmpty)
    }

    /* Host-Protokoll v7: Port-only-Eintrag ohne Prozess, JSON-/metrics-Server. */
    func testMetricsV7PortOnlyEntry() throws {
        let body = """
        {
          "status": "ok", "protocol": 7, "hostname": "SERVER",
          "processes": {
            ":8081": {
              "running": false,
              "api_port": 8081, "api_port_open": true, "api_up": true,
              "api_kind": "openai",
              "api_features": ["models", "health", "metrics"],
              "api_info": { "server": "Strata 0.1.30", "context": 262144, "slots": 1 },
              "models": ["qwen3.8-flash-next-iq3_s"],
              "model_metrics": {
                "qwen3.8-flash-next-iq3_s": { "prompt_tps": 398.0, "predicted_tps": 72.2, "total_tokens": 19456405 }
              }
            }
          }
        }
        """
        let m = try JSONDecoder().decode(MetricsSnapshot.self, from: Data(body.utf8))
        XCTAssertEqual(m.protocolVersion, 7)
        let api = m.processes[":8081"]!
        XCTAssertEqual(api.running, false)
        XCTAssertEqual(api.apiPort, 8081)
        XCTAssertEqual(api.apiUp, true)
        XCTAssertEqual(api.apiKind, "openai")
        XCTAssertEqual(api.apiFeatures, ["models", "health", "metrics"])
        XCTAssertEqual(api.apiInfo?.server, "Strata 0.1.30")
        XCTAssertEqual(api.apiInfo?.context, 262144)
        XCTAssertEqual(api.apiInfo?.slots, 1)
        XCTAssertEqual(api.modelMetrics["qwen3.8-flash-next-iq3_s"]!.predictedTps!, 72.2, accuracy: 0.001)
    }

    func testErrorResponseShape() throws {
        let body = """
        {"status":"error","message":"Batches sind deaktiviert. Starten Sie den Dienst mit \\"--enable-batch\\"."}
        """
        let obj = try JSONSerialization.jsonObject(with: Data(body.utf8)) as? [String: Any]
        XCTAssertEqual(obj?["status"] as? String, "error")
        XCTAssertTrue((obj?["message"] as? String)!.contains("--enable-batch"))
    }

    /// run_batch-Antwort: duration_ms als String → Int64, truncated als String → Bool.
    func testBatchResultWireConversion() {
        let body: [String: Any] = [
            "status": "ok", "exit_code": 0, "stdout": "hi", "stderr": "",
            "duration_ms": "1234", "truncated": "false",
        ]
        let r = HostServiceClient.parseBatch(body)
        XCTAssertEqual(r.exitCode, 0)
        XCTAssertEqual(r.stdout, "hi")
        XCTAssertEqual(r.durationMs, 1234)
        XCTAssertEqual(r.truncated, false)
    }

    func testBatchResultWireConversionNumeric() {
        let body: [String: Any] = [
            "status": "ok", "exit_code": 1, "stdout": "", "stderr": "boom",
            "duration_ms": 99, "truncated": true,
        ]
        let r = HostServiceClient.parseBatch(body)
        XCTAssertEqual(r.exitCode, 1)
        XCTAssertEqual(r.stderr, "boom")
        XCTAssertEqual(r.durationMs, 99)
        XCTAssertEqual(r.truncated, true)
    }
}
