// Port of features.py (and the librosa.yin it calls): acoustic features of the call buffer and the text state sent to Jev.
// The state text must match the Python one; parity/parity.py compares them check by check.
import Accelerate
import Foundation

/// Python round(x, n): correctly rounded decimal of the binary value.
func pyRound(_ x: Double, _ n: Int) -> Double { Double(String(format: "%.*f", Int32(n), x))! }
func fmt(_ f: String, _ x: Double) -> String { String(format: f, x) }

private func pairwiseSum(_ a: [Float], _ lo: Int, _ n: Int) -> Float {  // numpy's float32 summation order
    if n <= 128 {
        var r = [Float](a[lo..<lo + 8]), i = 8
        while i < n - n % 8 { for j in 0..<8 { r[j] += a[lo + i + j] }; i += 8 }
        var s = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]))
        while i < n { s += a[lo + i]; i += 1 }
        return s
    }
    var m = n / 2; m -= m % 8
    return pairwiseSum(a, lo, m) + pairwiseSum(a, lo + m, n - m)
}

func percentile(_ v: [Double], _ q: Double) -> Double {  // numpy "linear"
    let s = v.sorted(), pos = Double(s.count - 1) * q / 100, i = Int(pos)
    return i + 1 < s.count ? s[i] + (s[i + 1] - s[i]) * (pos - Double(i)) : s[i]
}
func median(_ v: [Double]) -> Double { percentile(v, 50) }

private let hann: [Double] = (0..<FRAME).map { 0.5 - 0.5 * cos(2 * Double.pi * Double($0) / Double(FRAME - 1)) }
private let twiddle: [(Double, Double)] = (0..<FRAME / 2).map { let a = -2 * Double.pi * Double($0) / Double(FRAME); return (cos(a), sin(a)) }

/// |rfft(x)|^2 + 1e-12 of a 512-sample frame.
private func powerSpectrum(_ x: [Double]) -> [Double] {
    var re = x, im = [Double](repeating: 0, count: FRAME)
    var j = 0
    for i in 1..<FRAME {
        var bit = FRAME >> 1
        while j & bit != 0 { j ^= bit; bit >>= 1 }
        j |= bit
        if i < j { re.swapAt(i, j) }
    }
    var len = 2
    while len <= FRAME {
        let step = FRAME / len
        for s in stride(from: 0, to: FRAME, by: len) {
            for k in 0..<len / 2 {
                let (c, d) = twiddle[k * step], a = s + k, b = a + len / 2
                let tr = re[b] * c - im[b] * d, ti = re[b] * d + im[b] * c
                re[b] = re[a] - tr; im[b] = im[a] - ti; re[a] += tr; im[a] += ti
            }
        }
        len <<= 1
    }
    return (0...FRAME / 2).map { re[$0] * re[$0] + im[$0] * im[$0] + 1e-12 }
}

private let YIN_N = 2048, MIN_P = 40, MAX_P = 229  // fmin 70, fmax 400 at 16 kHz

/// librosa.yin for frame i (centered on sample i*512, zero padded).
private func yin(_ a: [Float], _ i: Int) -> Double {
    var y = [Double](repeating: 0, count: YIN_N)
    let start = i * FRAME - YIN_N / 2
    for k in max(0, -start)..<max(0, min(YIN_N, a.count - start)) { y[k] = Double(a[start + k]) }
    var acf = [Double](repeating: 0, count: MAX_P + 1)
    y.withUnsafeBufferPointer { p in
        for k in 0...MAX_P { vDSP_dotprD(p.baseAddress!, 1, p.baseAddress! + k, 1, &acf[k], vDSP_Length(YIN_N - k)) }
    }
    var d = [Double](repeating: 0, count: MAX_P + 1), energy = 0.0
    for k in 1...MAX_P { energy += y[k - 1] * y[k - 1]; d[k] = 2 * (acf[0] - acf[k]) - energy }
    var n = [Double](repeating: 0, count: MAX_P - MIN_P + 1), cum = 0.0
    for k in 1...MAX_P {
        cum += d[k]
        if k >= MIN_P { n[k - MIN_P] = d[k] / (cum / Double(k) + Double(Float.leastNormalMagnitude)) }
    }
    let m = n.count
    var period = -1, best = 0
    for k in 0..<m {
        if n[k] < n[best] { best = k }
        let trough = k == 0 ? n[0] < n[1] : k == m - 1 ? n[k] < n[k - 1] : n[k] < n[k - 1] && n[k] <= n[k + 1]
        if period < 0 && trough && n[k] < 0.1 { period = k }
    }
    if period < 0 { period = best }
    var shift = 0.0
    if period > 0 && period < m - 1 {
        let q = n[period + 1] + n[period - 1] - 2 * n[period], b = 0.5 * (n[period + 1] - n[period - 1])
        if abs(b) < abs(q) { shift = -b / q }
    }
    return Double(SR) / (Double(MIN_P + period) + shift)
}

/// Per-frame values of one call. A frame is computed once its samples can no longer change, so repeated checks stay cheap.
final class FrameCache {
    private struct Spec { let db: Float, flat: Double, roll: Double, peak: Double, hz: Double }
    private var spec: [Spec] = [], f0: [Double] = []
    struct Frames { var p: [Float], db: [Float], flat: [Double], roll: [Double], peak: [Double], hz: [Double], f0: [Double] }

    func frames(_ a: [Float], _ p: [Float]) -> Frames {
        let n = a.count / FRAME
        while spec.count < n {
            let fr = Array(a[spec.count * FRAME..<(spec.count + 1) * FRAME])
            let mean = pairwiseSum(fr.map { $0 * $0 }, 0, FRAME) / Float(FRAME)
            let S = powerSpectrum((0..<FRAME).map { Double(fr[$0]) * hann[$0] })
            var sum = 0.0, logSum = 0.0, k = 0
            for (i, v) in S.enumerated() { sum += v; logSum += log(v); if v > S[k] { k = i } }
            let flat = exp(logSum / Double(S.count)) / (sum / Double(S.count))
            var total = 0.0; for v in S { total += v }
            var c = 0.0, below = 0
            for v in S { c += v; if c < 0.95 * total { below += 1 } }
            let peak = S[max(0, k - 1)..<min(S.count, k + 2)].reduce(0, +) / sum
            let hzStep = Double(SR) / Double(FRAME)
            spec.append(Spec(db: 20 * log10f(mean.squareRoot() + 1e-6), flat: flat, roll: Double(below) * hzStep, peak: peak, hz: Double(k) * hzStep))
        }
        var pitch = f0
        for i in pitch.count..<max(pitch.count, n) {
            let v = yin(a, i); pitch.append(v)
            if i == f0.count && i * FRAME + YIN_N / 2 <= a.count { f0.append(v) }
        }
        let s = spec[0..<n]
        return Frames(p: Array(p[0..<n]), db: s.map { $0.db }, flat: s.map { $0.flat }, roll: s.map { $0.roll }, peak: s.map { $0.peak },
                      hz: s.map { $0.hz }, f0: Array(pitch[0..<n]))
    }
}

private func segments(_ p: ArraySlice<Float>) -> [(Double, Double)] {
    var segs: [(Int, Int)] = [], s: Int?
    for (i, x) in (Array(p) + [0]).enumerated() {
        if x > 0.5 && s == nil { s = i } else if x <= 0.5, let a = s { segs.append((a, i)); s = nil }
    }
    var out: [(Int, Int)] = []
    for (a, b) in segs {
        if let last = out.last, Double(a - last.1) * FS < 0.2 { out[out.count - 1].1 = b } else { out.append((a, b)) }
    }
    return out.filter { Double($0.1 - $0.0) * FS >= 0.1 }.map { (Double($0.0) * FS - 1, Double($0.1) * FS - 1) }
}

private func tones(_ fr: FrameCache.Frames, _ upto: Int) -> [(Double, Double, Int)] {
    var out: [(Double, Double, Int)] = [], run: [Int] = []
    func flush() {
        if Double(run.count) * FS >= 0.12 { out.append((pyRound(Double(run[0]) * FS - 1, 2), pyRound(Double(run.count) * FS, 2), Int(median(run.map { fr.hz[$0] })))) }
    }
    for i in 0..<upto {
        let ok = fr.peak[i] > 0.7 && fr.db[i] > -50 && fr.hz[i] > 300 && fr.hz[i] < 3500
        if ok && (run.isEmpty || abs(fr.hz[i] - fr.hz[run.last!]) < 40) { run.append(i); continue }
        flush(); run = ok ? [i] : []
    }
    flush()
    return out
}

struct Feats { var firstTurn: Double?, firstPauseOngoing: Bool, tones: [(Double, Double, Int)], state: String }

/// features.feats(fr, n, []) + features.state(d)
func features(_ fr: FrameCache.Frames, _ n: Double) -> Feats {
    let m = min(Int(n / FS), fr.p.count)
    let sp = (0..<m).map { fr.p[$0] > 0.5 }
    let segs = segments(fr.p[0..<m]), t = n - 1
    let tot = segs.reduce(0.0) { $0 + ($1.1 - $1.0) }
    let voiced = (0..<m).map { sp[$0] && fr.f0[$0] > 75 && fr.f0[$0] < 390 }
    let f0 = (0..<m).filter { voiced[$0] }.map { fr.f0[$0] }
    var endRise: Double?
    if let last = segs.last {
        let b = Int((last.1 + 1) / FS)
        let w = (max(0, b - 10)..<max(max(0, b - 10), b)).filter { $0 < m && voiced[$0] }
        if w.count >= 4 {  // least-squares slope of semitones against index
            let y = w.map { 12 * log2(fr.f0[$0]) }, mx = Double(w.count - 1) / 2, my = y.reduce(0, +) / Double(y.count)
            var num = 0.0, den = 0.0
            for (i, v) in y.enumerated() { num += (Double(i) - mx) * (v - my); den += (Double(i) - mx) * (Double(i) - mx) }
            endRise = pyRound(num / den * Double(w.count), 1)
        }
    }
    var frEnd: Double?, gap = 0.0, k = 0
    if !segs.isEmpty {
        for i in 1...segs.count {
            let nxt = i < segs.count ? segs[i].0 : t
            if nxt - segs[i - 1].1 >= 0.6 || i == segs.count { frEnd = segs[i - 1].1; gap = nxt - segs[i - 1].1; k = i; break }
        }
    }
    let firstTurn: Double? = segs.isEmpty ? nil : pyRound(segs[0..<k].reduce(0.0) { $0 + ($1.1 - $1.0) }, 2)
    let ongoing = k == segs.count
    let maxGap = pyRound(segs.indices.dropFirst().map { segs[$0].0 - segs[$0 - 1].1 }.max() ?? 0, 2)
    let spIdx = (0..<m).filter { sp[$0] }
    let tn = tones(fr, m)
    func num(_ x: Double?) -> String { x.map { "\($0)" } ?? "None" }

    let seg = segs.isEmpty ? "none" : segs.map { fmt("%+.2f", pyRound($0.0, 2)) + ".." + fmt("%+.2f", pyRound($0.1, 2)) }.joined(separator: ", ")
    let longest = segs.map { $0.1 - $0.0 }.max()
    let speech = pyRound(tot, 2)
    // Python sums an empty list to the int 0 and prints "0"
    let speechText = segs.isEmpty ? "0" : "\(speech)", longestText = longest.map { "\(pyRound($0, 2))" } ?? "0"
    let silenceNow = segs.last.map { pyRound(t - $0.1, 2) } ?? pyRound(n, 2)
    var L = [fmt("%.1f", pyRound(t, 2)) + " s since pickup (audio from -1.0 s; times relative to pickup).",
             "Speech segments: \(seg).",
             "Speech total \(speechText) s in \(segs.count) segment(s), longest \(longestText) s, silence since last speech \(silenceNow) s."]
    if let ft = firstTurn {
        L.append("First turn: \(ft) s of speech, then " + (ongoing ? "silence for \(pyRound(gap, 2)) s so far (no speech since)." : "a pause of \(pyRound(gap, 2)) s, then more speech.")
                 + " Longest gap between speech: \(segs.count < 2 ? "0" : "\(maxGap)") s.")
    }
    _ = frEnd
    let floor = pyRound(percentile((0..<m).map { Double(fr.db[$0]) }, 10), 1)
    if !spIdx.isEmpty {
        let sdb = spIdx.map { Double(fr.db[$0]) }
        var loudStd: Double?
        if sdb.count > 5 { let mean = sdb.reduce(0, +) / Double(sdb.count); loudStd = pyRound((sdb.reduce(0) { $0 + ($1 - mean) * ($1 - mean) } / Double(sdb.count)).squareRoot(), 1) }
        let flatness = pyRound(10 * log10(median(spIdx.map { fr.flat[$0] })), 1)
        L.append("Level: speech \(pyRound(median(sdb), 1)) dB, noise floor \(floor) dB, loudness spread \(num(loudStd)) dB.")
        L.append("Spectrum: bandwidth \(Int(median(spIdx.map { fr.roll[$0] }))) Hz, flatness \(flatness) dB, voiced share \(pyRound(Double(voiced.filter { $0 }.count) / Double(spIdx.count), 2)).")
        if f0.count > 5 {
            let med = Int(median(f0))
            if med != 0 { L.append("Pitch: median \(med) Hz, range \(pyRound(12 * log2(percentile(f0, 90) / percentile(f0, 10)), 1)) semitones, end slope \(num(endRise)) semitones.") }
        }
    } else {
        L.append("Noise floor \(floor) dB.")
    }
    L.append("Pure tones: " + (tn.isEmpty ? "none" : tn.map { "\($0.2) Hz at \(fmt("%+.2f", $0.0)) s for \($0.1) s" }.joined(separator: ", ")) + ".")
    return Feats(firstTurn: firstTurn, firstPauseOngoing: ongoing, tones: tn, state: L.joined(separator: "\n"))
}
