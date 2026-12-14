// Native-rate chunks in, 16 kHz 512-sample frames out. Same library and quality (libsoxr HQ, streaming) as the Python bridge.
import CSoxr

final class Resampler {
    private var soxr: soxr_t?
    private var buf: [Float] = []
    private let ratio: Double
    init?(rate: Int) {
        guard rate >= 8000 && rate <= 384_000 else { return nil }
        ratio = Double(SR) / Double(rate)
        if rate != SR {
            var err: soxr_error_t?
            var io = soxr_io_spec(SOXR_FLOAT32_I, SOXR_FLOAT32_I)
            soxr = soxr_create(Double(rate), Double(SR), 1, &err, &io, nil, nil)
            if soxr == nil { return nil }
        }
    }
    deinit { if let soxr { soxr_delete(soxr) } }

    func callAsFunction(_ x: [Float]) -> [[Float]] {
        if let soxr {
            var out = [Float](repeating: 0, count: Int(Double(x.count) * ratio) + 4096), used = 0, made = 0
            x.withUnsafeBufferPointer { i in
                out.withUnsafeMutableBufferPointer { o in _ = soxr_process(soxr, i.baseAddress, i.count, &used, o.baseAddress, o.count, &made) }
            }
            buf += out[0..<made]
        } else { buf += x }
        var frames: [[Float]] = [], at = 0
        while buf.count - at >= FRAME { frames.append(Array(buf[at..<at + FRAME])); at += FRAME }
        buf.removeFirst(at)
        return frames
    }
}
