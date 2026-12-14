// Silero VAD v6 run by hand on Accelerate: the weights are read from ../silero_vad_v6.onnx, no ONNX runtime.
// Graph: reflect pad 128 -> STFT conv (kernel 256, hop 128, first frame dropped) -> magnitude -> 4 conv+relu -> LSTM(128) -> relu -> 1x1 conv -> sigmoid.
import Accelerate
import Foundation

let SR = 16000, FRAME = 512
let FS = Double(FRAME) / Double(SR)  // 32 ms

/// Initializer tensors (float32) of an ONNX file, by name.
func onnxWeights(_ path: String) throws -> [String: [Float]] {
    let b = [UInt8](try Data(contentsOf: URL(fileURLWithPath: path)))
    func varint(_ i: inout Int) -> Int {
        var v = 0, s = 0
        while i < b.count { let x = b[i]; i += 1; v |= Int(x & 0x7f) << s; s += 7; if x < 0x80 { break } }
        return v
    }
    func fields(_ r: Range<Int>, _ f: (Int, Range<Int>?) -> Void) {
        var i = r.lowerBound
        while i < r.upperBound {
            let key = varint(&i), no = key >> 3
            switch key & 7 {
            case 0: _ = varint(&i)
            case 1: i += 8
            case 5: i += 4
            case 2: let n = varint(&i); guard n >= 0, i + n <= r.upperBound else { return }; f(no, i..<i + n); i += n
            default: return
            }
        }
    }
    var out: [String: [Float]] = [:]
    fields(0..<b.count) { no, graph in
        guard no == 7, let graph else { return }
        fields(graph) { no, tensor in
            guard no == 5, let tensor else { return }
            var name = "", raw: Range<Int>?
            fields(tensor) { no, r in
                guard let r else { return }
                if no == 8 { name = String(decoding: b[r], as: UTF8.self) }
                if no == 9 || no == 4 { raw = r }
            }
            if let raw, raw.count % 4 == 0 {
                out[name] = b[raw].withUnsafeBytes { Array($0.bindMemory(to: Float.self)) }
            }
        }
    }
    return out
}

final class Silero {
    private struct Conv { let w: [Float], bias: [Float], inCh: Int, outCh: Int, k: Int, pad: Int, stride: Int }  // w: [out][k][in]
    private let basis: [Float], convs: [Conv], lw: [Float], lr: [Float], lb: [Float], dw: [Float], db: Float

    init(path: String) throws {
        let t = try onnxWeights(path)
        func get(_ n: String, _ count: Int) throws -> [Float] {
            guard let v = t[n], v.count == count else { throw NSError(domain: "vad", code: 1, userInfo: [NSLocalizedDescriptionKey: "\(path): bad tensor \(n)"]) }
            return v
        }
        basis = try get("encoder.feature_extractor.forward_basis_buffer", 258 * 256)
        convs = try [(129, 128, 1), (128, 64, 2), (64, 64, 2), (64, 128, 1)].enumerated().map { i, s in
            let (inCh, outCh, stride) = s, w = try get("encoder.conv_layers.\(i).weight", inCh * outCh * 3)
            var r = [Float](repeating: 0, count: w.count)
            for o in 0..<outCh { for c in 0..<inCh { for k in 0..<3 { r[(o * 3 + k) * inCh + c] = w[(o * inCh + c) * 3 + k] } } }
            return Conv(w: r, bias: try get("encoder.conv_layers.\(i).bias", outCh), inCh: inCh, outCh: outCh, k: 3, pad: 1, stride: stride)
        }
        lw = try get("onnx::LSTM_209", 512 * 128); lr = try get("onnx::LSTM_210", 512 * 128); lb = try get("onnx::LSTM_211", 1024)
        dw = try get("decoder.conv1d.weight", 128); db = try get("decoder.conv1d.bias", 1)[0]
    }

    struct State { var h = [Float](repeating: 0, count: 128), c = [Float](repeating: 0, count: 128), ctx = [Float](repeating: 0, count: 64) }

    func run(_ frame: [Float], _ s: inout State) -> Float {
        let x = s.ctx + frame; s.ctx = Array(frame[(FRAME - 64)...])
        var p = [Float](); p.reserveCapacity(832)
        for i in stride(from: 128, to: 0, by: -1) { p.append(x[i]) }
        p += x
        for i in 1...128 { p.append(x[x.count - 1 - i]) }
        let T = 4  // STFT frames 1...4
        var a = [Float](repeating: 0, count: T * 129)  // [t][channel]
        basis.withUnsafeBufferPointer { B in
            p.withUnsafeBufferPointer { P in
                for t in 0..<T {
                    for f in 0..<129 {
                        var re: Float = 0, im: Float = 0
                        vDSP_dotpr(B.baseAddress! + f * 256, 1, P.baseAddress! + (t + 1) * 128, 1, &re, 256)
                        vDSP_dotpr(B.baseAddress! + (129 + f) * 256, 1, P.baseAddress! + (t + 1) * 128, 1, &im, 256)
                        a[t * 129 + f] = (re * re + im * im).squareRoot()
                    }
                }
            }
        }
        var len = T
        for cv in convs {
            let n = (len + 2 * cv.pad - cv.k) / cv.stride + 1
            var y = cv.bias.count == cv.outCh ? (0..<n).flatMap { _ in cv.bias } : []
            a.withUnsafeBufferPointer { A in
                cv.w.withUnsafeBufferPointer { W in
                    for t in 0..<n {
                        for k in 0..<cv.k {
                            let src = t * cv.stride + k - cv.pad
                            if src < 0 || src >= len { continue }
                            for o in 0..<cv.outCh {
                                var d: Float = 0
                                vDSP_dotpr(W.baseAddress! + (o * cv.k + k) * cv.inCh, 1, A.baseAddress! + src * cv.inCh, 1, &d, vDSP_Length(cv.inCh))
                                y[t * cv.outCh + o] += d
                            }
                        }
                    }
                }
            }
            for i in y.indices where y[i] < 0 { y[i] = 0 }
            a = y; len = n
        }
        // LSTM, one step (len == 1); gate order in ONNX: input, output, forget, cell
        var g = [Float](repeating: 0, count: 512)
        a.withUnsafeBufferPointer { A in
            s.h.withUnsafeBufferPointer { H in
                lw.withUnsafeBufferPointer { W in
                    lr.withUnsafeBufferPointer { R in
                        for j in 0..<512 {
                            var u: Float = 0, v: Float = 0
                            vDSP_dotpr(W.baseAddress! + j * 128, 1, A.baseAddress!, 1, &u, 128)
                            vDSP_dotpr(R.baseAddress! + j * 128, 1, H.baseAddress!, 1, &v, 128)
                            g[j] = u + v + lb[j] + lb[512 + j]
                        }
                    }
                }
            }
        }
        func sig(_ v: Float) -> Float { 1 / (1 + expf(-v)) }
        var out = db
        for i in 0..<128 {
            s.c[i] = sig(g[256 + i]) * s.c[i] + sig(g[i]) * tanhf(g[384 + i])
            s.h[i] = sig(g[128 + i]) * tanhf(s.c[i])
            out += dw[i] * max(0, s.h[i])
        }
        return sig(out)
    }
}
