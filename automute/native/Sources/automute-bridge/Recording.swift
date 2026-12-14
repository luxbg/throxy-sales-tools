// Call recordings: stereo 16 kHz int16 WAV (left = call, right = your mic) + meta JSON, oldest pruned above 3 GB.
import Foundation

private func le<T: FixedWidthInteger>(_ v: T) -> Data { withUnsafeBytes(of: v.littleEndian) { Data($0) } }

func writeWav(_ path: String, _ pcm: [Int16]) throws {
    let bytes = pcm.count * 2
    var d = Data("RIFF".utf8) + le(UInt32(36 + bytes)) + Data("WAVEfmt ".utf8)
    d += le(UInt32(16)) + le(UInt16(1)) + le(UInt16(2)) + le(UInt32(SR)) + le(UInt32(SR * 4)) + le(UInt16(4)) + le(UInt16(16))
    d += Data("data".utf8) + le(UInt32(bytes))
    pcm.withUnsafeBytes { d.append(contentsOf: $0) }
    try d.write(to: URL(fileURLWithPath: path), options: .atomic)
}

struct WavInfo { let channels: Int, rate: Int, dataOffset: Int, dataBytes: Int; var seconds: Double { Double(dataBytes / (2 * channels)) / Double(rate) } }

func wavInfo(_ path: String) -> WavInfo? {
    guard let f = FileHandle(forReadingAtPath: path) else { return nil }
    defer { try? f.close() }
    guard let h = try? f.read(upToCount: 4096), h.count >= 44, h.prefix(4) == Data("RIFF".utf8) else { return nil }
    let b = [UInt8](h)
    func u(_ i: Int, _ n: Int) -> Int { (0..<n).reduce(0) { $0 | Int(b[i + $1]) << (8 * $1) } }
    var i = 12, ch = 0, rate = 0
    while i + 8 <= b.count {
        let id = String(decoding: b[i..<i + 4], as: UTF8.self), size = u(i + 4, 4)
        if id == "fmt ", i + 16 <= b.count { ch = u(i + 10, 2); rate = u(i + 12, 4) }
        if id == "data" { return ch > 0 && rate > 0 ? WavInfo(channels: ch, rate: rate, dataOffset: i + 8, dataBytes: size) : nil }
        i += 8 + size + size % 2
    }
    return nil
}

/// Left channel of a recording as floats.
func loadCall(_ path: String) -> [Float]? {
    guard let w = wavInfo(path), let d = FileManager.default.contents(atPath: path) else { return nil }
    let end = min(d.count, w.dataOffset + w.dataBytes)
    let s: [Int16] = d.subdata(in: w.dataOffset..<end).withUnsafeBytes { Array($0.bindMemory(to: Int16.self)) }
    return stride(from: 0, to: s.count - s.count % w.channels, by: w.channels).map { Float(s[$0]) / 32768 }
}

func isRecording(_ f: String) -> Bool { f.hasSuffix(".wav") && f.count > 8 && f.prefix(8).allSatisfy { $0.isASCII && $0.isNumber } }

func saveRecording(dir: String, key: String, pcm: [Int16], meta: [String: Any], cap: Int = 3 << 30) {
    if pcm.isEmpty { return }
    let fm = FileManager.default
    let stamp = DateFormatter(); stamp.locale = Locale(identifier: "en_US_POSIX"); stamp.dateFormat = "yyyyMMdd-HHmmss"
    let safe = key.replacingOccurrences(of: "|", with: "_").replacingOccurrences(of: "/", with: "-").replacingOccurrences(of: " ", with: "-")
    let name = "\(stamp.string(from: Date()))-\(safe).wav"
    do {
        try fm.createDirectory(atPath: dir, withIntermediateDirectories: true)
        try writeWav("\(dir)/\(name)", pcm)
        var m = meta; m["saved"] = Date().timeIntervalSince1970
        try JSONSerialization.data(withJSONObject: m).write(to: URL(fileURLWithPath: "\(dir)/\(name.dropLast(4)).json"), options: .atomic)
        print("  saved \(name)")
        prune(dir: dir, cap: cap)
    } catch { print("recording save failed: \(error.localizedDescription)") }
}

func prune(dir: String, cap: Int) {
    let fm = FileManager.default
    let files = ((try? fm.contentsOfDirectory(atPath: dir)) ?? []).filter(isRecording).sorted()
    let size = files.map { f -> Int in var s = stat(); return stat("\(dir)/\(f)", &s) == 0 ? Int(s.st_size) : 0 }
    var total = size.reduce(0, +)
    for (i, f) in files.enumerated() {
        if total <= cap { break }
        try? fm.removeItem(atPath: "\(dir)/\(f)"); try? fm.removeItem(atPath: "\(dir)/\(f.dropLast(4)).json")
        total -= size[i]
    }
}
