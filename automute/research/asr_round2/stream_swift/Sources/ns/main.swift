// Nemotron 3.5 streaming multilingual on CoreML/ANE (FluidAudio). Feeds each clip window (wins.jsonl from stream prep) in 160 ms
// pieces; the model decodes every <chunkMs>. Same output schema as stream.py; times are simulated real time (see stream.py).
// Usage: ns <wins dir> <chunkMs 560|1120> <auto|cc> <out dir>
import AVFoundation
import FluidAudio
import Foundation

func samples(_ path: String) throws -> [Float] {
    let f = try AVAudioFile(forReading: URL(fileURLWithPath: path), commonFormat: .pcmFormatFloat32, interleaved: false)
    let buf = AVAudioPCMBuffer(pcmFormat: f.processingFormat, frameCapacity: AVAudioFrameCount(f.length))!
    try f.read(into: buf)
    return Array(UnsafeBufferPointer(start: buf.floatChannelData![0], count: Int(buf.frameLength)))
}
let a = CommandLine.arguments, wins = a[1], chunkMs = Int(a[2])!, mode = a[3], outDir = a[4]
let locale = ["en": "en-US", "de": "de-DE", "fr": "fr-FR", "nl": "nl-NL", "es": "es-ES", "it": "it-IT", "pt": "pt-BR", "sv": "sv-SE",
              "da": "da-DK", "no": "nb-NO", "pl": "pl-PL", "cs": "cs-CZ", "ar": "ar-AR", "fi": "fi-FI"]
var t0 = Date()
let shared = try await StreamingNemotronMultilingualAsrManager.downloadAndPreloadShared(languageCode: "auto", chunkMs: chunkMs)
let asr = StreamingNemotronMultilingualAsrManager()
try await asr.loadFromShared(shared)
let loadS = Date().timeIntervalSince(t0)
let rows = try String(contentsOfFile: wins + "/wins.jsonl", encoding: .utf8).split(separator: "\n").map {
    try JSONSerialization.jsonObject(with: Data($0.utf8)) as! [String: Any]
}
let piece = 2560  // 160 ms
var out = "", allMs: [Double] = []
for (n, r) in rows.enumerated() {
    let id = r["id"] as! String, off = r["off"] as! Double, cc = r["cc"] as? String
    let x = try samples("\(wins)/\(id).wav")
    func run() async throws -> [[Any]] {
        await asr.reset()
        await asr.setLanguage(mode == "cc" ? (cc.flatMap { locale[$0] } ?? "auto") : "auto")
        var ev: [[Any]] = [], ready = 0.0, i = 0
        while i < x.count {
            let j = min(i + piece, x.count)
            let t = Date(); _ = try await asr.process(samples: Array(x[i..<j]))
            let ms = Date().timeIntervalSince(t) * 1000, text = await asr.getPartialTranscript()
            ready = max(Double(j) / 16000, ready) + ms / 1000; ev.append([ready - off, ms, text]); i = j
        }
        let t = Date(); let fin = try await asr.finish(); let ms = Date().timeIntervalSince(t) * 1000
        ready = max(Double(x.count) / 16000, ready) + ms / 1000; ev.append([ready - off, ms, fin])
        return ev
    }
    if n == 0 { for _ in 0..<2 { _ = try await run() } }  // warm
    let ev = try await run()
    for e in ev.dropLast() { allMs.append(e[1] as! Double) }
    let row: [String: Any] = ["id": id, "text": ((ev.last![2] as! String).trimmingCharacters(in: .whitespaces)),
                              "lang": (await asr.detectedLanguage()).map { String($0.prefix(2)) } ?? NSNull(), "events": ev]
    out += String(data: try JSONSerialization.data(withJSONObject: row), encoding: .utf8)! + "\n"
}
try FileManager.default.createDirectory(atPath: outDir, withIntermediateDirectories: true)
try out.write(toFile: outDir + "/results.jsonl", atomically: true, encoding: .utf8)
allMs.sort()
var usage = rusage(); getrusage(RUSAGE_SELF, &usage)
let meta: [String: Any] = ["engine": "nemotron_coreml_\(chunkMs)_\(mode)", "repo": "FluidInference/Nemotron-3.5-ASR-Streaming-Multilingual-0.6b-CoreML",
    "chunk_ms": chunkMs, "load_s": loadS, "step_ms_p50": allMs[allMs.count / 2], "step_ms_p95": allMs[allMs.count * 95 / 100],
    "peak_rss_mb": Int(usage.ru_maxrss) >> 20]
try JSONSerialization.data(withJSONObject: meta).write(to: URL(fileURLWithPath: outDir + "/meta.json"))
print(meta)
