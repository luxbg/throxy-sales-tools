// Native automute bridge. Same protocol as live.py: binary float32 PCM + JSON {"type":"rate"|"cfg"|"dom"} in, state / tx out.
// A crash or exit closes the socket, so the extension fails safe (audible). No transcription.
import Foundation

setvbuf(stdout, nil, _IOLBF, 0)
var args = Array(CommandLine.arguments.dropFirst())
func flag(_ n: String) -> Bool { if let i = args.firstIndex(of: n) { args.remove(at: i); return true }; return false }
func option(_ n: String) -> String? {
    guard let i = args.lastIndex(of: n), i + 1 < args.count else { return nil }  // last wins: run.sh sets --home first
    let v = args[i + 1]; args.removeSubrange(i...i + 1); return v
}
func die(_ s: String) -> Never { FileHandle.standardError.write(Data((s + "\n").utf8)); exit(1) }

/// The folder holding jev_prompt.json: --home, else the nearest parent of the binary or the current directory.
func findHome() -> String {
    for start in [Bundle.main.executablePath ?? "", FileManager.default.currentDirectoryPath + "/x"] {
        var u = URL(fileURLWithPath: start).resolvingSymlinksInPath()
        while u.path != "/" { u.deleteLastPathComponent(); if FileManager.default.fileExists(atPath: u.path + "/jev_prompt.json") { return u.path } }
    }
    die("jev_prompt.json not found: pass --home <automute folder>")
}

var homeArg: String?
while let h = option("--home") { homeArg = homeArg ?? h }
let home = homeArg ?? findHome()
let silero: Silero
do { silero = try Silero(path: home + "/silero_vad_v6.onnx") } catch { die("VAD: \(error.localizedDescription)") }

if args.first == "replay" { replay(Array(args.dropFirst()), silero); exit(0) }
if args.first == "selftest" { selftest(silero); exit(0) }

let calls = option("--calls") ?? home + "/live_calls"
guard let port = UInt16(option("--port") ?? "8765") else { die("--port: not a port number") }
let stub = flag("--stub-jev"), noMic = flag("--no-mic"), noMedia = flag("--no-media")
let disagree: Disagree = flag("--rule-only") ? .ruleOnly : flag("--any") ? .any : .jev
_ = flag("--no-transcript")  // there is no transcript
if !args.isEmpty { die("unknown arguments: \(args.joined(separator: " ")) (--any --rule-only --no-mic --no-media --stub-jev --port N --home DIR --calls DIR | replay | selftest)") }

let jev: JevAsking
if stub { print("STUB Jev: fake verdicts, tests only"); jev = HashJev() }
else {
    let live: LiveJev
    do { live = try LiveJev(home: home) } catch { die(error.localizedDescription) }
    let probe = DispatchSemaphore(value: 0)
    live.ask("0.0 s since pickup (audio from -1.0 s; times relative to pickup).\nSpeech segments: none.", timeout: 6) { p, ms in
        let down = disagree == .jev ? "DOWN (no hang-ups until it is back)" : "DOWN (rule alone hangs up)"
        print("ACOUSTIC path (disagree=\(disagree.rawValue)): Jev \(p == nil ? down : "ok") in \(Int(ms)) ms"); probe.signal()
    }
    probe.wait(); jev = live
}

let core = DispatchQueue(label: "bridge", qos: .userInteractive)
let io = DispatchQueue(label: "io", qos: .utility)
let mic: Mic? = noMic ? nil : Mic()
var client: WebSocket?  // core queue only: the newest extension connection

func encode(_ m: [String: Any]) -> Data { (try? JSONSerialization.data(withJSONObject: m, options: [.sortedKeys, .withoutEscapingSlashes])) ?? Data("{}".utf8) }
let clock = DateFormatter(); clock.dateFormat = "HH:mm:ss"

let bridge = Bridge(vad: { silero.run($0, &$1) }, jev: jev, send: { m in
    let d = encode(m)
    print(clock.string(from: Date()), String(decoding: d, as: UTF8.self))
    client?.sendText(d)
}, disagree: disagree)
bridge.simFeatMs = nil
bridge.post = { core.async(execute: $0) }
if !noMedia { bridge.pause = pauseMedia; bridge.resume = resumeMedia }
if !noMedia && !mediaAvailable { print("WARNING: media-control not found (brew install media-control); media pause disabled") }
bridge.save = { key, pcm, meta in
    io.async { saveRecording(dir: calls, key: key, pcm: pcm, meta: meta) }
    mic?.reopen()  // between calls: follow a default-mic switch
}

let dashboard = Dashboard(home: home, calls: calls)

func handleSocket(_ ws: WebSocket, _ rest: Data) {
    core.sync { client = ws; bridge.sent = nil; bridge.push() }
    print("extension connected")
    var to16 = Resampler(rate: SR)!  // an extension that sends no "rate" message sends 16 kHz
    ws.run(rest) { text, payload in
        autoreleasepool {
            if !text {
                guard payload.count % 4 == 0 else { return false }
                let x: [Float] = payload.withUnsafeBytes { Array($0.bindMemory(to: Float.self)) }
                for f in to16(x) {
                    let frame = Frame(tab: f, mic: mic?.take())
                    core.sync { bridge.audio(frame) }  // sync: back-pressure instead of an unbounded queue
                }
                return true
            }
            guard let d = (try? JSONSerialization.jsonObject(with: Data(payload))) as? [String: Any], let type = d["type"] as? String else { return false }
            switch type {
            case "rate":
                guard let rate = (d["rate"] as? NSNumber)?.intValue, let r = Resampler(rate: rate) else { return false }
                to16 = r; print("capture rate \(rate)")
            case "dom":
                guard let connected = d["connected"] as? Bool else { return false }  // malformed: drop the socket, the extension unmutes
                let dom = Dom(connected: connected, inbound: d["inbound"] as? Bool ?? false, name: d["name"] as? String ?? "", phone: d["phone"] as? String ?? "")
                core.sync { bridge.dom(dom) }
            case "hangup": core.sync { bridge.hangup() }
            case "unhang": core.sync { bridge.unhang() }
            case "cfg":
                if let e = d["enabled"] as? Bool { core.sync { bridge.enabled = e } }
            default: break
            }
            return true
        }
    }
    core.sync { if client === ws { client = nil } }
    print("extension disconnected")
}

let server = Server(port: port) { r, c in
    let forbidden = Server.forbidden(r, port: port)
    switch (r.method, r.path) {
    case ("GET", "/"):
        if forbidden { return Server.respond(c, "403 Forbidden") }
        if let ws = Server.upgrade(r, c) { handleSocket(ws, r.rest) }
    case ("POST", "/log"):  // extension debug log -> ext.log
        if forbidden { return Server.respond(c, "403 Forbidden") }
        let line = "\(clock.string(from: Date())) \(String(String(decoding: r.body, as: UTF8.self).prefix(2000)))"
        print("ext:", line); io.async { appendLine(home + "/ext.log", line + "\n") }
        Server.respond(c, "200 OK", "text/plain; charset=utf-8", Data("ok".utf8))
    case ("GET", "/dash"):
        guard let d = FileManager.default.contents(atPath: home + "/dashboard.html") else { return Server.respond(c, "404 Not Found") }
        Server.respond(c, "200 OK", "text/html; charset=utf-8", d)
    case ("GET", "/api/calls"):
        if forbidden { return Server.respond(c, "403 Forbidden") }
        autoreleasepool { Server.respond(c, "200 OK", "application/json; charset=utf-8", dashboard.json()) }
    case ("GET", let p) where p.hasPrefix("/audio/"):
        let f = String(p.dropFirst(7)).removingPercentEncoding ?? ""
        guard !forbidden, !f.contains("/"), !f.contains(".."), f.hasSuffix(".wav"), let d = FileManager.default.contents(atPath: "\(calls)/\(f)")
        else { return Server.respond(c, "404 Not Found") }
        Server.respond(c, "200 OK", "audio/wav", d)
    default: Server.respond(c, "404 Not Found")
    }
}
do { try server.start() } catch { die(error.localizedDescription) }
print("bridge ready on ws://127.0.0.1:\(port) · dashboard http://127.0.0.1:\(port)/dash")

// stopped mid-call (Ctrl-C / restart): keep what was recorded
let signals = [SIGINT, SIGTERM, SIGHUP].map { s -> DispatchSourceSignal in
    signal(s, SIG_IGN)
    let src = DispatchSource.makeSignalSource(signal: s, queue: .global())
    src.setEventHandler {
        core.sync { if let c = bridge.call, c.saved < c.frames { bridge.saveCall() } }
        io.sync {}
        bridge.mediaQueue.sync {}
        exit(0)
    }
    src.resume(); return src
}
dispatchMain()
