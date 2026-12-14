// Port of fast.py + acoustic.py: dialer DOM -> calls, pre-roll, timing unmute, Jev hang-up checks, state push, media pause.
// Policy constants are the Python ones; do not tune them here. Every method runs on one serial queue (tests and replay: one thread).
import Foundation

let LIMIT_H = 0.5, LIMIT_L = 1.5, UNTIL = 5.0, STEP = 0.5, U_HUMAN = 0.9, U_AFTER = 3.0, J_AFTER = 2.5, JEV_TIMEOUT = 1.5, REJOIN = 1.5
let PRE = 31  // pre-roll frames (1 s)

enum Disagree: String { case jev, any, ruleOnly = "rule_only" }

typealias Probabilities = [String: Double]
func machineP(_ p: Probabilities) -> Double { (p["voicemail"] ?? 0) + (p["call_screener"] ?? 0) + (p["phone_menu"] ?? 0) }

private let CC = ["1": "en", "44": "en", "353": "en", "61": "en", "49": "de", "43": "de", "41": "de", "31": "nl", "32": "nl", "33": "fr", "352": "fr",
                  "34": "es", "52": "es", "39": "it", "351": "pt", "55": "pt", "46": "sv", "45": "da", "47": "no", "48": "pl", "420": "cs",
                  "354": "is", "358": "fi", "971": "ar", "966": "ar"]
func phoneLang(_ phone: String) -> String? {
    let d = phone.filter { $0.isNumber }
    return [3, 2, 1].lazy.compactMap { CC[String(d.prefix($0))] }.first
}

/// Timing unmute: a person says a short greeting (or nothing) and waits; a machine talks on. True exactly once.
struct FastUnmute {
    static let thr: Float = 0.7, gap = 0.8, smax = 0.8, tsil = 2.0, tmax = 3.0
    var t: Double, tot = 0.0, sil = 0.0, done = false  // t: seconds from "Call connected"
    init(preroll: Double = 1.0) { t = -preroll }
    mutating func feed(_ p: Float) -> Bool {
        t += FS
        if done || t > max(Self.tmax, Self.tsil) + FS { return false }
        if Double(p) > 0.7 { tot += FS; sil = 0 } else { sil += FS }
        let greetingThenPause = tot > 0 && tot <= Self.smax && sil >= Self.gap
        done = greetingThenPause || (tot == 0 && t >= Self.tsil)
        return done
    }
}

struct Frame { var tab: [Float]; var mic: [Float]? }

final class Call {
    let cid: Int, name: String, preS: Double, pad: Int
    var inbound: Bool, lang: String?, state = "muted", why = "", rule: FastUnmute
    var pcm: [Int16] = []  // unsaved audio, stereo interleaved (call, mic)
    var early: [Float] = []  // call side as float while checks can still run
    var p: [Float], frames = 0, saved = 0, n = 0, shown = 0.0, audio = false
    var log: [[Any]] = [], checks: [[String: Any]] = []
    var vad = Silero.State()
    let cache = FrameCache()  // used only by the check queue
    init(cid: Int, name: String, inbound: Bool, lang: String?, preFrames: Int) {
        self.cid = cid; self.name = name; self.inbound = inbound; self.lang = lang
        preS = Double(preFrames * FRAME) / Double(SR)
        rule = FastUnmute(preroll: Double(preFrames * FRAME) / Double(SR))
        pad = max(0, PRE - preFrames)
        p = [Float](repeating: 0, count: pad)
        early = [Float](repeating: 0, count: pad * FRAME)
    }
}

struct CheckResult { let cid: Int, n: Double, t: Double, rule: Bool, firstTurn: Double?, probs: Probabilities?, featMs: Double, jevMs: Double, state: String }

struct Dom { var connected: Bool, inbound: Bool, name: String, phone: String }

final class Bridge {
    typealias VAD = (_ frame: [Float], _ state: inout Silero.State) -> Float
    let vad: VAD, jev: JevAsking, disagree: Disagree, sim: Bool
    var send: ([String: Any]) -> Void
    var pause: () -> Bool = { false }, resume: () -> Void = {}
    var save: (_ key: String, _ pcm: [Int16], _ meta: [String: Any]) -> Void = { _, _, _ in }
    var post: (@escaping () -> Void) -> Void = { $0() }  // run on the bridge queue
    var mediaQueue = DispatchQueue(label: "media")
    private var paused = false  // media queue only
    private let checkQueue = DispatchQueue(label: "check", qos: .userInitiated)
    var enabled = true, call: Call?, key: String?, connected = false, cid = 0, t = 0.0, ended = -1e9, gap = 0
    var fresh: Bool  // live only: no DOM update seen yet: a call already connected then predates this process
    var sent: (String, Int)?
    private var pre: [Frame] = []
    var pending: [(Double, CheckResult)] = []  // sim: (arrival t, result)
    var simFeatMs: Double? = 0

    init(vad: @escaping VAD, jev: JevAsking, send: @escaping ([String: Any]) -> Void, sim: Bool = false, disagree: Disagree = .jev) {
        self.vad = vad; self.jev = jev; self.send = send; self.sim = sim; self.disagree = disagree; fresh = !sim
    }

    // MARK: dialer DOM
    func dom(_ d: Dom) {
        let c0 = call
        let cont = d.connected && c0 != nil && d.name == c0!.name && (connected || t - ended <= REJOIN)
        if cont {  // same call: phone appeared/vanished, or a short status flicker; never reset, never re-mute
            key = "\(d.name)|\(d.phone)"
            c0!.lang = c0!.lang ?? phoneLang(d.phone)
            if !connected {  // rejoin: the frames heard during the flicker belong to the call
                let held = Array(pre.suffix(min(gap, pre.count))); pre.removeAll()
                connected = true
                for f in held { feed(f) }
            }
        } else if d.connected {  // new call
            if let c = call, c.saved < c.frames { saveCall() }
            cid += 1; key = "\(d.name)|\(d.phone)"
            let held = pre; pre.removeAll()
            let c = Call(cid: cid, name: d.name, inbound: d.inbound, lang: phoneLang(d.phone), preFrames: held.count)
            call = c; pending = []; connected = true
            if fresh { c.inbound = true; set("unmuted", "bridge restarted mid-call") }  // unknown start: never judge it
            else if c.inbound { set("unmuted", "inbound") }
            for f in held { feed(f) }
        } else if connected {
            ended = t; gap = 0  // keep the call: it may rejoin within REJOIN s
        }
        if d.connected && d.inbound, let c = call, c.state == "muted" { c.inbound = true; set("unmuted", "inbound") }
        connected = d.connected; fresh = false; push()
    }

    func saveCall() {
        guard let c = call else { return }
        let meta: [String: Any] = ["cid": c.cid, "name": c.name, "inbound": c.inbound, "lang": c.lang as Any? ?? NSNull(),
                                   "connect_s": c.saved == 0 ? c.preS as Any : NSNull(), "log": c.log, "checks": c.checks]
        save(key ?? "", c.pcm, meta); c.saved = c.frames; c.pcm = []
    }

    func push() {
        let c = (connected || t - ended <= REJOIN) ? call : nil
        let st = c?.state ?? (fresh ? "unmuted" : "muted"), why = c?.why ?? "no call"  // fresh: a call may be live, don't mute it
        if let s = sent, s.0 == st, s.1 == cid { return }
        sent = (st, cid)
        send(["type": "state", "state": st, "why": why, "key": key as Any? ?? NSNull(), "cid": cid])
        // one queue, in order: back-to-back calls can't resume the movie over a live call or lose a pending resume
        if st == "unmuted" && enabled && c != nil { mediaQueue.async { self.paused = self.pause() || self.paused } }
        else { mediaQueue.async { if self.paused { self.paused = false; self.resume() } } }
    }

    /// key 0: the user hung up, even while End call is still greyed out
    func hangup() {
        guard connected, let c = call, c.state != "hangup" else { return }
        set("hangup", "key 0"); push()
    }

    /// key 0 gave up and the call is still up: unmute, the timing rule may already be spent
    func unhang() {
        guard connected, let c = call, c.state == "hangup", c.why == "key 0" else { return }
        set("unmuted", "key 0 gave up"); push()
    }

    func set(_ state: String, _ why: String) {
        guard let c = call else { return }
        c.state = state; c.why = why
        c.log.append([pyRound(c.rule.t, 2), state, why])
    }

    // MARK: audio
    func audio(_ f: Frame) {
        t += FS
        if !connected {
            pre.append(f); if pre.count > PRE { pre.removeFirst() }
            gap += 1
            if let c = call, c.saved < c.frames, t - ended > REJOIN { saveCall() }
            push(); return
        }
        feed(f)
    }

    private func feed(_ f: Frame) {
        guard let c = call else { return }
        c.frames += 1
        var any = false
        for i in 0..<FRAME {
            let a = f.tab[i], m = f.mic?[i] ?? 0
            if a != 0 { any = true }
            c.pcm.append(Int16(max(-1, min(1, a.isNaN ? 0 : a)) * 32767)); c.pcm.append(Int16(max(-1, min(1, m.isNaN ? 0 : m)) * 32767))
        }
        c.audio = c.audio || any
        let p = vad(f.tab, &c.vad)
        c.p.append(p)
        let buffered = Double((c.pad + c.frames) * FRAME) / Double(SR)
        if buffered < UNTIL + 2 { c.early += f.tab }
        if c.rule.feed(p) && c.state == "muted" {
            // exact zeros since connect = a dead tab capture, not a quiet line: stay muted
            if c.audio { set("unmuted", "timing") } else { print("  call \(c.cid): no call audio at all (capture dead? reload Maestro + click the icon): staying muted") }
        }
        applyPending()
        let k = Int(buffered / STEP)  // whole half-seconds of (padded) buffer audio
        if k > c.n && Double(k) * STEP - 1 <= UNTIL + 1e-9 && !c.inbound && c.state != "hangup" {
            c.n = k; check(c, Double(k) * STEP, c.early, c.p)
        }
        if buffered >= UNTIL + 2 && !c.early.isEmpty { c.early = [] }
        push()
    }

    func applyPending() {
        while let c = call, let first = pending.first, first.0 <= c.rule.t { pending.removeFirst(); result(first.1) }
    }

    /// features + rule + Jev for buffer second n (t = n - 1). Jev slower than JEV_TIMEOUT counts as down.
    func check(_ c: Call, _ n: Double, _ audio: [Float], _ p: [Float], cache: FrameCache? = nil, then: ((CheckResult) -> Void)? = nil) {
        let work = { [self] in
            let t0 = DispatchTime.now()
            let d = features((cache ?? c.cache).frames(audio, p), n)
            let rule = (d.firstTurn ?? 0) >= LIMIT_L && d.firstPauseOngoing || d.tones.contains { $0.2 >= 500 }
            let fms = simFeatMs ?? Double(DispatchTime.now().uptimeNanoseconds - t0.uptimeNanoseconds) / 1e6
            jev.ask(d.state, timeout: JEV_TIMEOUT) { probs, ms in
                let slow = ms > JEV_TIMEOUT * 1000
                let r = CheckResult(cid: c.cid, n: n, t: pyRound(n - 1, 2), rule: rule, firstTurn: d.firstTurn, probs: slow ? nil : probs,
                                    featMs: pyRound(fms, 1), jevMs: slow ? JEV_TIMEOUT * 1000 : ms, state: d.state)
                if let then { then(r) }
                else if self.sim { self.pending.append((c.rule.t + (r.featMs + r.jevMs) / 1000, r)); self.pending.sort { $0.0 < $1.0 } }
                else { self.post { self.result(r) } }
            }
        }
        if sim { work() } else { checkQueue.async { work() } }
    }

    func result(_ r: CheckResult) {
        guard let c = call, connected, r.cid == c.cid, !c.inbound, c.state != "hangup" else { return }
        let p = r.probs, rm = r.rule, jm = p.map { machineP($0) >= LIMIT_H }, human = p?["human"] ?? 0
        var act: String?
        if disagree == .jev { act = jm == true ? "hangup" : r.t >= J_AFTER && human >= U_HUMAN && c.audio ? "unmute" : nil }
        else if let jm {
            if rm && jm { act = "hangup" }
            else if rm != jm && (disagree == .any || rm) { act = "unmute" }
            else if disagree == .ruleOnly && r.t >= U_AFTER && human >= U_HUMAN { act = "unmute" }
        } else { act = rm ? "hangup" : nil }
        let pm = p.map { fmt("%.2f", machineP($0)) } ?? ""
        let jtxt = p == nil ? "Jev down" : "Jev P(m) \(pm) P(h) \(fmt("%.2f", human))"
        let rtxt = "rule \(rm ? "MACHINE" : "not machine") (\(fmt("%.1f", r.firstTurn ?? 0)) s speech)"
        if !sim { print("  call \(c.cid) t=\(fmt("%+.1f", r.t)) at \(fmt("%+.2f", c.rule.t)) feat \(Int(r.featMs.rounded())) ms jev \(Int(r.jevMs)) ms \(rtxt) \(jtxt) -> \(act ?? "-")") }
        c.checks.append(["t": pyRound(c.rule.t, 2), "at": pyRound(r.t, 1), "rule": rm, "pm": p.map { pyRound(machineP($0), 2) as Any } ?? NSNull(),
                         "ph": p.map { _ in pyRound(human, 2) as Any } ?? NSNull(), "act": act as Any? ?? NSNull()])
        if r.n >= c.shown {  // verdicts can arrive out of order; the panel keeps the newest
            c.shown = r.n
            let label = disagree == .jev ? (jm == true ? "machine" : jm == false ? "human" : "?")
                : rm && jm != false ? "machine" : jm == false && !rm ? "human" : "?"
            send(["type": "tx", "cid": c.cid, "id": c.cid * 1000, "final": false, "lang": NSNull(),
                  "text": "t \(fmt("%+.1f", r.t)) s: \(rtxt) · \(jtxt)" + (act.map { " → \($0)" } ?? ""),
                  "label": label, "conf": p.map { pyRound(machineP($0), 2) } ?? 0])
        }
        if act == "hangup" {
            let why = disagree == .jev ? "Jev P(m) \(pm)" : "rule" + (p == nil ? " (Jev down)" : " + Jev P(m) \(pm)")
            set("hangup", (c.state == "unmuted" ? "re-mute + " : "") + why)
        } else if act == "unmute" && c.state == "muted" {
            set("unmuted", disagree == .jev || rm == jm ? "P(human) \(fmt("%.2f", human))" : "disagree: rule \(rm ? "machine" : "not"), Jev P(m) \(pm)")
        }
        push()
    }
}
