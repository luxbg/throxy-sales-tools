// Jev (typesafe.ai) client. The API key is read from .env and only ever sent to the Jev URL; never printed.
import CryptoKit
import Foundation

let PRICE = 0.042 / 1e6  // $ per Jev input token; output is free

protocol JevAsking {
    /// Calls done exactly once: (probabilities or nil when down, milliseconds).
    func ask(_ state: String, timeout: Double, done: @escaping (Probabilities?, Double) -> Void)
}

/// Offline stand-in (tests, replay, load runs): a fixed function of the state text; parity.py implements the same one.
struct HashJev: JevAsking {
    static func probs(_ state: String) -> Probabilities {
        let pm = Double(Array(SHA256.hash(data: Data(state.utf8)))[0]) / 255
        return ["voicemail": pm, "human": 1 - pm]
    }
    func ask(_ state: String, timeout: Double, done: @escaping (Probabilities?, Double) -> Void) { done(Self.probs(state), 300) }
}

final class LiveJev: JevAsking {
    private static let url = URL(string: "https://api.typesafe.ai/v1/systemone")!, model = "jev-1.14.0"
    private let key: String, questions: String, usage: String, usageQueue = DispatchQueue(label: "jev-usage")
    private let session: URLSession

    init(home: String) throws {
        let env = try String(contentsOfFile: home + "/.env", encoding: .utf8)
        guard let line = env.split(whereSeparator: \.isNewline).first(where: { $0.hasPrefix("TYPESAFE_API_KEY=") }) else {
            throw NSError(domain: "jev", code: 1, userInfo: [NSLocalizedDescriptionKey: "TYPESAFE_API_KEY missing in \(home)/.env"])
        }
        key = line.dropFirst("TYPESAFE_API_KEY=".count).trimmingCharacters(in: .whitespaces)
        questions = try String(contentsOfFile: home + "/jev_prompt.json", encoding: .utf8)  // spliced in as is: keeps key order
        usage = home + "/jev_usage.jsonl"
        let c = URLSessionConfiguration.ephemeral
        c.timeoutIntervalForRequest = 5; c.timeoutIntervalForResource = 5; c.urlCache = nil; c.httpMaximumConnectionsPerHost = 8
        session = URLSession(configuration: c)
    }

    func ask(_ state: String, timeout: Double, done: @escaping (Probabilities?, Double) -> Void) {
        let lock = NSLock(); var answered = false
        let once: (Probabilities?, Double) -> Void = { p, ms in
            lock.lock(); let first = !answered; answered = true; lock.unlock()
            if first { done(p, ms) }
        }
        let quoted = String(decoding: try! JSONSerialization.data(withJSONObject: state, options: .fragmentsAllowed), as: UTF8.self)
        var req = URLRequest(url: Self.url)
        req.httpMethod = "POST"
        req.setValue("Bearer \(key)", forHTTPHeaderField: "Authorization"); req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = Data("{\"model\": \"\(Self.model)\", \"state\": \(quoted), \"questions\": \(questions)}".utf8)
        let t0 = DispatchTime.now()
        session.dataTask(with: req) { data, response, error in
            let ms = (Double(DispatchTime.now().uptimeNanoseconds - t0.uptimeNanoseconds) / 1e6).rounded()
            var probs: Probabilities?, tok: Any = NSNull()
            let status = (response as? HTTPURLResponse)?.statusCode ?? 0
            if error == nil, status == 200, let data, let r = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
               let who = (r["answers"] as? [String: Any])?["who_answered"] as? [String: Any] {
                probs = (who["probabilities"] as? [String: NSNumber])?.mapValues { $0.doubleValue }
                tok = (r["usage"] as? [String: Any])?["input_tokens"] ?? NSNull()
            } else { print("jev failed: \(error?.localizedDescription.prefix(120) ?? "HTTP \(status)")") }
            self.log(tok: tok, ms: Int(ms), ok: probs != nil)  // cost log only: must never cost a verdict
            once(probs, ms)
        }.resume()
        DispatchQueue.global().asyncAfter(deadline: .now() + timeout) { once(nil, timeout * 1000) }
    }

    private func log(tok: Any, ms: Int, ok: Bool) {
        usageQueue.async {
            let line = "{\"ts\": \(pyRound(Date().timeIntervalSince1970, 2)), \"tok\": \((tok as? NSNumber).map { "\($0.intValue)" } ?? "null"), \"ms\": \(ms), \"ok\": \(ok)}\n"
            appendLine(self.usage, line)
        }
    }
}

func appendLine(_ path: String, _ line: String) {
    guard let f = fopen(path, "a") else { print("log write failed: \(path)"); return }
    fputs(line, f); fclose(f)
}
