// GET /api/calls: every recording (newest first) with its markers, plus Jev usage totals and per-call cost (port of live.calls_info).
// Recording headers, meta files and the usage log are read once and cached, so polling stays cheap with thousands of calls.
import Foundation

private func jsonLines(_ d: Data) -> [[String: Any]] {
    d.split(separator: 10).compactMap { (try? JSONSerialization.jsonObject(with: Data($0))) as? [String: Any] }
}
private struct Use { let ts: Double, tok: Int, ms: Double, ok: Bool }

final class Dashboard {
    private let home: String, calls: String, lock = NSLock()
    private var cache: [String: (stamp: String, row: [String: Any], end: Double, dur: Double)] = [:]
    private var use: [Use] = [], useOffset: UInt64 = 0
    private var research: [String: Any]?, sim: [String: [String: Any]]?
    private var at = Date.distantPast, body = Data()
    init(home: String, calls: String) { self.home = home; self.calls = calls }

    func json() -> Data {
        lock.lock(); defer { lock.unlock() }
        if Date().timeIntervalSince(at) > 2 {  // at most one build per 2 s
            body = (try? JSONSerialization.data(withJSONObject: build())) ?? Data("{}".utf8); at = Date()
        }
        return body
    }

    private func readUsage() {
        guard let f = FileHandle(forReadingAtPath: home + "/jev_usage.jsonl") else { return }
        defer { try? f.close() }
        if let end = try? f.seekToEnd(), end < useOffset { use = []; useOffset = 0 }
        try? f.seek(toOffset: useOffset)
        guard let d = try? f.readToEnd(), let last = d.lastIndex(of: 10) else { return }
        useOffset += UInt64(last - d.startIndex + 1)
        for u in jsonLines(d[d.startIndex...last]) {
            if let ts = u["ts"] as? Double { use.append(Use(ts: ts, tok: (u["tok"] as? Int) ?? 0, ms: (u["ms"] as? Double) ?? 0, ok: (u["ok"] as? Bool) ?? false)) }
        }
        use.sort { $0.ts < $1.ts }
    }

    private func totals(_ us: ArraySlice<Use>) -> [String: Any] {
        let tok = us.reduce(0) { $0 + $1.tok }, ms = us.map { $0.ms }.sorted()
        return ["checks": us.count, "tok": tok, "usd": Double(tok) * PRICE, "failed": us.filter { !$0.ok }.count, "ms_p50": ms.isEmpty ? NSNull() : ms[ms.count / 2] as Any]
    }

    private func researchTokens() -> [String: Any] {
        if let research { return research }
        var n = 0, tok = 0
        if let e = FileManager.default.enumerator(at: URL(fileURLWithPath: home + "/research"), includingPropertiesForKeys: nil, options: [.skipsHiddenFiles]) {
            for case let u as URL in e where u.pathExtension == "jsonl" {
                autoreleasepool {
                    for row in jsonLines((try? Data(contentsOf: u)) ?? Data()) {
                        if let t = row["tok"] as? NSNumber, CFNumberIsFloatType(t) == false, CFGetTypeID(t) != CFBooleanGetTypeID() { n += 1; tok += t.intValue }
                    }
                }
            }
        }
        research = ["checks": n, "tok": tok, "usd": Double(tok) * PRICE]
        return research!
    }

    private func build() -> [String: Any] {
        let fm = FileManager.default
        if sim == nil {
            sim = [:]
            for r in jsonLines(fm.contents(atPath: home + "/research/jev_no_asr/policy_user.jsonl") ?? Data()) { if let f = r["file"] as? String { sim![f] = r } }
        }
        readUsage()
        let names = Set((try? fm.contentsOfDirectory(atPath: calls)) ?? [])
        let files = names.filter(isRecording).sorted(by: >)
        cache = cache.filter { names.contains($0.key) }
        var out: [[String: Any]] = []
        let times = use.map { $0.ts }
        func bisect(_ x: Double, right: Bool) -> Int {
            var lo = 0, hi = times.count
            while lo < hi { let m = (lo + hi) / 2; if times[m] < x || (right && times[m] == x) { lo = m + 1 } else { hi = m } }
            return lo
        }
        for f in files {
            let stem = String(f.dropLast(4)), hasMeta = names.contains(stem + ".json")
            var s = stat(); _ = stat("\(calls)/\(f)", &s)
            let stamp = "\(s.st_size) \(hasMeta)"
            if cache[f]?.stamp != stamp {
                guard let w = wavInfo("\(calls)/\(f)") else { continue }
                var t = tm(); guard strptime(String(f.prefix(15)), "%Y%m%d-%H%M%S", &t) != nil else { continue }
                t.tm_isdst = -1
                let end = Double(mktime(&t))
                let rest = f.count > 20 ? String(f.dropFirst(16).dropLast(4)) : ""
                let cut = rest.lastIndex(of: "_")
                var r: [String: Any] = ["file": f, "name": (cut.map { String(rest[..<$0]) } ?? "").replacingOccurrences(of: "-", with: " "),
                                        "phone": cut.map { String(rest[rest.index(after: $0)...]) } ?? rest, "end": end, "dur": pyRound(w.seconds, 2), "stereo": w.channels == 2]
                if hasMeta, let d = fm.contents(atPath: "\(calls)/\(stem).json"), let m = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any], !m.isEmpty {
                    r["src"] = "live"; r["connect_s"] = m["connect_s"] ?? NSNull(); r["log"] = m["log"] ?? [Any](); r["checks"] = m["checks"] ?? [Any](); r["inbound"] = m["inbound"] ?? NSNull()
                } else if let x = sim?[f] {
                    r["src"] = "sim"; r["connect_s"] = 1.0; r["checks"] = [Any](); r["inbound"] = false
                    r["log"] = [("unmute_t", "unmuted"), ("hangup_t", "hangup")].compactMap { k, st in (x[k] as? NSNumber).map { [$0, st, "replayed policy"] as [Any] } }
                }
                cache[f] = (stamp, r, end, w.seconds)
            }
            let c = cache[f]!
            let lo = bisect(c.end - c.dur, right: false), hi = max(lo, bisect(c.end + 1, right: true)), tok = use[lo..<hi].reduce(0) { $0 + $1.tok }
            var r = c.row; r["jev_checks"] = hi - lo; r["jev_tok"] = tok; r["jev_usd"] = Double(tok) * PRICE
            out.append(r)
        }
        let day = DateFormatter(); day.locale = Locale(identifier: "en_US_POSIX"); day.dateFormat = "yyyyMMdd"
        let today = day.string(from: Date()), t0 = Calendar.current.startOfDay(for: Date()).timeIntervalSince1970
        let ui = (try? fm.attributesOfItem(atPath: home + "/dashboard.html")[.modificationDate] as? Date)?.timeIntervalSince1970 ?? 0
        return ["ui": ui, "calls": out, "jev": ["all": totals(use[...]), "today": totals(use[bisect(t0, right: false)...])],
                "price_per_mtok": PRICE * 1e6, "research": researchTokens(), "calls_today": files.filter { $0.hasPrefix(today) }.count]
    }
}
