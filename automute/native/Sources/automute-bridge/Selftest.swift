// `automute-bridge selftest`: ports of tests/test_fast.py, test_acoustic.py, test_rec.py, test_resampler.py. No models beyond the VAD,
// no network, no audio devices.
import Foundation

private var failures = 0
private func expect(_ ok: Bool, _ what: String, _ got: Any = "") { print(ok ? "ok  " : "FAIL", what, ok ? "" : "\(got)"); if !ok { failures += 1 } }

private struct Stub: JevAsking {
    let fn: (Double) -> Probabilities?; var ms = 300.0
    func ask(_ state: String, timeout: Double, done: @escaping (Probabilities?, Double) -> Void) { done(fn(Double(state.components(separatedBy: " s since")[0])!), ms) }
}
private let M: (Double) -> Probabilities? = { _ in ["voicemail": 0.8, "human": 0.1] }
private let HUM: (Double) -> Probabilities? = { _ in ["voicemail": 0.0, "human": 0.95] }
private let NOT: (Double) -> Probabilities? = { _ in ["voicemail": 0.1, "human": 0.5] }
private let DOWN: (Double) -> Probabilities? = { _ in nil }

private func fakeVAD(_ speech: [(Double, Double)]) -> Bridge.VAD {  // speech probability from a schedule (seconds from pre-roll start)
    { _, s in let t = Double(s.h[0]) * FS; s.h[0] += 1; return speech.contains { $0.0 <= t && t < $0.1 } ? 0.9 : 0.1 }
}
private let quiet = Frame(tab: [Float](repeating: 1e-4, count: FRAME))
private func feed(_ b: Bridge, _ secs: Double, _ f: Frame = quiet) { for _ in 0..<Int(secs / FS) { b.audio(f) } }
private func dom(_ name: String = "x", _ phone: String = "+441234", connected: Bool = true, inbound: Bool = false) -> Dom {
    Dom(connected: connected, inbound: inbound, name: name, phone: phone)
}
private final class Box { var states: [String] = [], saved: [(String, Int)] = [], tx: [[String: Any]] = [] }
private func make(_ fn: @escaping (Double) -> Probabilities? = NOT, speech: [(Double, Double)] = [], ms: Double = 300, dis: Disagree = .jev, sim: Bool = true) -> (Bridge, Box) {
    let box = Box()
    let b = Bridge(vad: fakeVAD(speech), jev: Stub(fn: fn, ms: ms), send: { m in
        if m["type"] as? String == "state" && m["cid"] as? Int != 0 { box.states.append(m["state"] as! String) }
        if m["type"] as? String == "tx" { box.tx.append(m) }
    }, sim: sim, disagree: dis)
    b.save = { box.saved.append(($0, $1.count / 2 / FRAME)); _ = $2 }
    return (b, box)
}
private func run(_ fn: @escaping (Double) -> Probabilities? = NOT, speech: [(Double, Double)] = [], secs: Double = 8, inbound: Bool = false, ms: Double = 300, dis: Disagree = .jev) -> (Bridge, Box) {
    let (b, box) = make(fn, speech: speech, ms: ms, dis: dis)
    feed(b, 1.0); b.dom(dom(inbound: inbound)); feed(b, secs)
    return (b, box)
}
private func ev(_ b: Bridge) -> [String] { b.call!.log.map { "\($0[1]) \($0[2])" } }
private func at(_ b: Bridge, _ i: Int) -> Double { b.call!.log[i][0] as! Double }
private let TALK = [(0.4, 30.0)]

func selftest(_ silero: Silero) {
    var (b, box) = run(inbound: true)
    expect(ev(b) == ["unmuted inbound"] && b.call!.checks.isEmpty, "inbound: unmuted, no checks", ev(b))
    (b, box) = run()
    expect(ev(b) == ["unmuted timing"] && abs(at(b, 0) - 2.0) < 0.04, "silent pickup unmutes at 2 s", b.call!.log)
    (b, box) = run(speech: [(1.0, 1.4)])
    expect(ev(b) == ["unmuted timing"] && abs(at(b, 0) - 1.2) < 0.05, "greeting then pause unmutes", b.call!.log)
    (b, box) = run(speech: TALK)
    expect(ev(b) == [], "talking never unmutes on its own", ev(b))
    (b, box) = make(); b.dom(dom()); feed(b, 3.5, Frame(tab: [Float](repeating: 0, count: FRAME)))
    expect(b.call!.state == "muted" && ev(b) == [], "dead capture (exact zeros) stays muted", ev(b))
    (b, box) = run(M, speech: TALK)
    expect(ev(b) == ["hangup Jev P(m) 0.80"] && at(b, 0) < 0.5, "jev policy: Jev alone hangs up", b.call!.log)
    (b, box) = run(DOWN, speech: TALK); expect(ev(b) == [], "jev policy: rule never acts, Jev down no hang-up", ev(b))
    (b, box) = run(HUM, speech: TALK)
    expect(ev(b) == ["unmuted P(human) 0.95"] && abs(at(b, 0) - 2.85) < 0.05, "jev policy: sure human unmutes after 2.5 s", b.call!.log)
    (b, box) = make(HUM); b.dom(dom()); feed(b, 5, Frame(tab: [Float](repeating: 0, count: FRAME)))
    expect(ev(b) == [], "jev policy: dead capture beats human verdict", ev(b))
    (b, box) = run({ $0 >= 2 ? M($0) : NOT($0) }, speech: [(2.4, 30)], dis: .any)
    expect(ev(b).count == 2 && ev(b)[0] == "unmuted disagree: rule not, Jev P(m) 0.80" && abs(at(b, 0) - 2.3) < 0.05 && ev(b)[1].hasPrefix("hangup re-mute + rule + Jev") && abs(at(b, 1) - 3.3) < 0.05, "--any: silent then voicemail re-mutes", b.call!.log)
    (b, box) = run(M, speech: TALK, dis: .any)
    expect(ev(b).count == 2 && ev(b)[0].hasPrefix("unmuted disagree: rule not") && ev(b)[1].hasPrefix("hangup re-mute + rule + Jev") && abs(at(b, 1) - 1.3) < 0.05, "--any: leak then re-mute", b.call!.log)
    (b, box) = run(M, speech: TALK, dis: .ruleOnly)
    expect(ev(b) == ["hangup rule + Jev P(m) 0.80"] && abs(at(b, 0) - 1.3) < 0.05, "--rule-only stays muted", b.call!.log)
    let tx = box.tx.last!
    expect((tx["text"] as! String).hasPrefix("t +1.0 s: rule MACHINE") && (tx["text"] as! String).contains("→ hangup") && tx["label"] as! String == "machine" && tx["id"] as! Int == 1000, "panel check line", tx)
    (b, box) = run(DOWN, speech: TALK, dis: .any)
    expect(ev(b) == ["hangup rule (Jev down)"], "--any, Jev down: rule alone", ev(b))
    (b, box) = run(M, speech: TALK, ms: 2000, dis: .any)
    expect(ev(b) == ["hangup rule (Jev down)"] && abs(at(b, 0) - 2.5) < 0.05, "slow Jev counts as down at +1.5 s", b.call!.log)
    (b, box) = run(HUM, speech: [(0.5, 1.5)], dis: .ruleOnly)
    expect(ev(b) == ["unmuted P(human) 0.95"] && abs(at(b, 0) - 3.3) < 0.05, "--rule-only P(human) after 3 s", b.call!.log)
    (b, box) = run(speech: [], secs: 10)
    expect(b.call!.checks.count > 0 && b.call!.n == 12, "checks every 0.5 s while t <= 5 s", b.call!.n)

    (b, box) = make(); feed(b, 1); b.dom(dom("Lead A", "+31600000001")); feed(b, 3.5)
    var cid = b.cid; b.dom(dom("Lead A", "")); feed(b, 3)
    expect(b.cid == cid && b.call!.state == "unmuted" && b.call!.log.count == 1 && box.saved.isEmpty && b.key == "Lead A|", "phone vanishes mid-call: same call", ev(b))
    (b, box) = make(); feed(b, 1); b.dom(dom("Lead B")); feed(b, 3.5); cid = b.cid
    b.dom(dom("Lead B", connected: false)); feed(b, 0.5); b.dom(dom("Lead B")); feed(b, 1)
    expect(b.cid == cid && box.saved.isEmpty && box.states == ["muted", "unmuted"], "status flicker rejoins", box.states)
    b.dom(dom("Lead B", connected: false)); feed(b, 2)
    expect(box.saved.count == 1 && box.saved[0].1 == b.call!.frames, "one recording with the whole call", box.saved)
    (b, box) = run(secs: 2); cid = b.cid; b.dom(dom(connected: false)); feed(b, 4); b.dom(dom()); feed(b, 0.3)
    expect(b.cid == cid + 1 && b.call!.state == "muted", "real redial is a new call", b.cid)
    (b, box) = make(); b.dom(dom("a")); feed(b, 1); b.dom(dom("b")); feed(b, 0.3)
    expect(b.cid == 2 && box.saved.map { $0.0 } == ["a|+441234"], "name change is a new call", box.saved)
    (b, box) = make(sim: false)
    var sent: [String] = []; b.send = { sent.append($0["state"] as? String ?? "") }; b.push()
    expect(sent.last == "unmuted", "before the first DOM update the tab is not muted", sent)
    b.dom(dom()); expect(b.call!.state == "unmuted" && b.call!.inbound, "bridge restarted mid-call: unmuted, never judged", ev(b))
    (b, box) = make(sim: false); b.dom(dom(connected: false)); b.dom(dom())
    expect(b.call!.state == "muted", "normal start mutes", b.call!.state)

    var log: [String] = []
    (b, box) = make(); b.pause = { Thread.sleep(forTimeInterval: 0.2); log.append("pause"); return true }; b.resume = { log.append("resume") }
    b.dom(dom()); feed(b, 3.5); b.set("hangup", "machine"); b.push(); b.mediaQueue.sync {}
    expect(log == ["pause", "resume"], "slow pause then hang-up still resumes after", log)
    log = []; (b, box) = make(); b.pause = { false }; b.resume = { log.append("resume") }; b.dom(dom()); feed(b, 3.5); b.dom(dom(connected: false)); feed(b, 2.5); b.mediaQueue.sync {}
    expect(log.isEmpty, "resumes only what it paused", log)
    log = []; (b, box) = make(); b.pause = { true }; b.resume = { log.append("resume") }
    b.hangup(); b.dom(dom()); feed(b, 3.5); b.hangup(); b.hangup(); b.mediaQueue.sync {}
    expect(ev(b) == ["unmuted timing", "hangup key 0"] && log == ["resume"], "key 0: hang-up resumes media while still connected", "\(ev(b)) \(log)")
    b.unhang(); expect(b.call!.state == "unmuted" && b.call!.why == "key 0 gave up", "key 0 gave up: call unmuted", ev(b))
    (b, box) = make(); b.dom(dom()); b.hangup(); feed(b, 10); b.unhang()
    expect(b.call!.state == "unmuted", "key 0 before the timing unmute, gave up: unmuted", ev(b))

    let dir = NSTemporaryDirectory() + "automute-selftest-\(getpid())"
    try! FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
    let pcm: [Int16] = (0..<SR).flatMap { _ in [Int16(16383), Int16(-8191)] }
    saveRecording(dir: dir, key: "Jane Doe|+1/2", pcm: pcm, meta: ["cid": 1, "log": [Any]()])
    let files = try! FileManager.default.contentsOfDirectory(atPath: dir).sorted()
    expect(files.count == 2 && files[1].hasSuffix("-Jane-Doe_+1-2.wav"), "recording + meta file names", files)
    let w = wavInfo("\(dir)/\(files[1])")!
    expect(w.channels == 2 && w.rate == SR && w.seconds == 1 && loadCall("\(dir)/\(files[1])")![5] == Float(16383) / 32768, "stereo wav round trip")
    let api = (try! JSONSerialization.jsonObject(with: Dashboard(home: dir, calls: dir).json())) as! [String: Any]
    let row = (api["calls"] as! [[String: Any]])[0]
    expect(row["name"] as? String == "Jane Doe" && row["phone"] as? String == "+1-2" && row["src"] as? String == "live", "dashboard row", row)
    try! writeWav("\(dir)/20000101-000000-old_1.wav", pcm)
    prune(dir: dir, cap: 70_000)
    expect(try! FileManager.default.contentsOfDirectory(atPath: dir).sorted() == files, "prune drops the oldest first")
    try? FileManager.default.removeItem(atPath: dir)

    for rate in [48000, 44100, 16000] {
        let r = Resampler(rate: rate)!
        var out: [Float] = [], i = 0
        while i < rate * 2 { let n = [128, 384, 512, 1000][i % 4]; out += r((i..<i + n).map { 0.5 * sin(2 * Float.pi * 440 * Float($0) / Float(rate)) }).flatMap { $0 }; i += n }
        let jumps = out.indices.dropFirst(2000).map { abs(out[$0] - out[$0 - 1]) }.max()!
        expect(out.count > SR && jumps < 0.1, "resample \(rate): no clicks at chunk edges", jumps)
    }

    func req(_ host: String?, _ origin: String?) -> Request {
        var h: [String: String] = [:]; h["host"] = host; h["origin"] = origin
        return Request(method: "GET", path: "/", headers: h, body: Data(), rest: Data())
    }
    expect(!Server.forbidden(req("127.0.0.1:8765", "chrome-extension://abc"), port: 8765) && !Server.forbidden(req("localhost:8765", nil), port: 8765)
           && !Server.forbidden(req("127.0.0.1:8765", "http://127.0.0.1:8765"), port: 8765), "extension, dashboard, local client allowed")
    expect(Server.forbidden(req("evil.test:8765", nil), port: 8765) && Server.forbidden(req("127.0.0.1:8765", "https://evil.test"), port: 8765)
           && Server.forbidden(req(nil, nil), port: 8765), "other origins and hosts refused")

    var s = Silero.State(), peak: Float = 0
    for _ in 0..<50 { peak = max(peak, silero.run([Float](repeating: 0, count: FRAME), &s)) }
    expect(peak < 0.2, "VAD: silence is not speech", peak)
    print(failures == 0 ? "all pass" : "\(failures) FAILED")
    exit(failures == 0 ? 0 : 1)
}
