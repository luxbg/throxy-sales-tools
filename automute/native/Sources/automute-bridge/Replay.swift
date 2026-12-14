// Offline replay of saved calls through Bridge on the replay_acoustic.py clock (file start = 1 s pre-roll). Reads WAVs, plays nothing,
// never touches the network. Verdicts: cached ones (--verdicts research/jev_no_asr/verdicts_feat_v2.jsonl) or HashJev.
//   automute-bridge replay [--verdicts F] [--dis jev|any|rule_only] [--probs] file.wav ...   -> one JSON line per file
import Foundation

private final class CachedJev: JevAsking {
    let rows: [Double: [String: Any]]
    init(_ rows: [Double: [String: Any]]) { self.rows = rows }
    func ask(_ state: String, timeout: Double, done: @escaping (Probabilities?, Double) -> Void) {
        var n = pyRound(Double(state.components(separatedBy: " s since")[0])! + 1, 2)
        if rows[n] == nil { n = rows.keys.min { abs($0 - n) < abs($1 - n) }! }
        let d = rows[n]!, ms = (d["jev_ms"] as! NSNumber).doubleValue + (d["ms"] as! NSNumber).doubleValue / n * 0.5  // reference latency: Jev + feature compute
        done((d["probs"] as? [String: NSNumber])?.mapValues { $0.doubleValue }, ms)
    }
}

private final class Recorder: JevAsking {
    var inner: JevAsking, states: [String] = []
    init(_ inner: JevAsking) { self.inner = inner }
    func ask(_ state: String, timeout: Double, done: @escaping (Probabilities?, Double) -> Void) { states.append(state); inner.ask(state, timeout: timeout, done: done) }
}

func replay(_ argv: [String], _ silero: Silero) {
    var verdicts: [String: [Double: [String: Any]]]?, dis = Disagree.jev, withProbs = false, files: [String] = [], i = 0
    while i < argv.count {
        switch argv[i] {
        case "--verdicts":
            i += 1; verdicts = [:]
            for l in (try! String(contentsOfFile: argv[i], encoding: .utf8)).split(separator: "\n") {
                let d = try! JSONSerialization.jsonObject(with: Data(l.utf8)) as! [String: Any]
                verdicts![d["file"] as! String, default: [:]][(d["n"] as! NSNumber).doubleValue] = d
            }
        case "--dis": i += 1; dis = Disagree(rawValue: argv[i])!
        case "--probs": withProbs = true
        default: files.append(argv[i])
        }
        i += 1
    }
    for path in files {
        autoreleasepool {
            let name = (path as NSString).lastPathComponent
            guard let a = loadCall(path), a.count >= FRAME else { return }
            if verdicts != nil && verdicts![name] == nil { return }
            let jev = Recorder(verdicts.map { CachedJev($0[name]!) } ?? HashJev())
            let x = Bridge(vad: { silero.run($0, &$1) }, jev: jev, send: { _ in }, sim: true, disagree: dis)
            x.save = { _, _, _ in }
            let frames = stride(from: 0, through: a.count - FRAME, by: FRAME).map { Array(a[$0..<$0 + FRAME]) }
            for f in frames.prefix(PRE) { x.audio(Frame(tab: f)) }
            x.dom(Dom(connected: true, inbound: false, name: "replay", phone: ""))
            for f in frames.dropFirst(PRE) { x.audio(Frame(tab: f)) }
            let c = x.call!, end = Double(a.count) / Double(SR), nEnd = pyRound(end, 2)
            // recording ended mid-step: like the reference, that partial step still gets a check
            if verdicts?[name]?[nEnd] != nil && nEnd > Double(c.n) * 0.5 && nEnd - 1 <= UNTIL && c.state != "hangup" {
                x.check(c, nEnd, a, Array(c.p.dropFirst(c.pad)), cache: FrameCache()) { r in x.pending.append((nEnd - 1 + (r.featMs + r.jevMs) / 1000, r)) }
            }
            for (tt, r) in x.pending.sorted(by: { $0.0 < $1.0 }) { c.rule.t = max(c.rule.t, tt); x.result(r) }
            var out: [String: Any] = ["file": name, "log": c.log, "checks": c.checks, "states": jev.states]
            if withProbs { out["p"] = c.p.dropFirst(c.pad).map { Double($0) } }
            print(String(decoding: try! JSONSerialization.data(withJSONObject: out, options: .sortedKeys), as: UTF8.self))
        }
    }
}
