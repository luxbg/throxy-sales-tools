// Records computer sound ("call") and microphone ("me") via ScreenCaptureKit into
// 5-minute files: audio/<yyyyMMdd-HHmmss>-call.caf and -me.caf. Stop with SIGTERM.
import Foundation
import ScreenCaptureKit
import AVFoundation

let dir = URL(fileURLWithPath: CommandLine.arguments.dropFirst().first ?? "audio")
try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
let segment: TimeInterval = 300
let q = DispatchQueue(label: "rec")   // one queue for both outputs, so file state is never shared across threads
let stampFmt: DateFormatter = { let f = DateFormatter(); f.dateFormat = "yyyyMMdd-HHmmss"; return f }()

final class Rec: NSObject, SCStreamOutput {
    var files: [String: (AVAudioFile, Date)] = [:]
    func stream(_ s: SCStream, didOutputSampleBuffer sb: CMSampleBuffer, of type: SCStreamOutputType) {
        let name: String
        switch type { case .audio: name = "call"; case .microphone: name = "me"; default: return }
        guard sb.isValid, let asbd = sb.formatDescription?.audioStreamBasicDescription else { return }
        var desc = asbd
        guard let fmt = AVAudioFormat(streamDescription: &desc) else { return }
        try? sb.withAudioBufferList { abl, _ in
            guard let buf = AVAudioPCMBuffer(pcmFormat: fmt, bufferListNoCopy: abl.unsafePointer) else { return }
            let now = Date()
            if files[name] == nil || now.timeIntervalSince(files[name]!.1) >= segment {
                files[name] = nil  // closes the previous file
                let url = dir.appendingPathComponent("\(stampFmt.string(from: now))-\(name).caf")
                guard let f = try? AVAudioFile(forWriting: url, settings: fmt.settings,
                                               commonFormat: fmt.commonFormat, interleaved: fmt.isInterleaved) else { return }
                files[name] = (f, now)
            }
            try? files[name]!.0.write(from: buf)
        }
    }
}

let rec = Rec()
signal(SIGTERM, SIG_IGN); signal(SIGINT, SIG_IGN)
for sig in [SIGTERM, SIGINT] {
    let src = DispatchSource.makeSignalSource(signal: sig, queue: q)
    src.setEventHandler { rec.files = [:]; exit(0) }  // close files cleanly before exit
    src.resume()
    objc_setAssociatedObject(rec, "sig\(sig)", src, .OBJC_ASSOCIATION_RETAIN)
}

Task {
    do {
        let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
        guard let display = content.displays.first else { print("no display"); exit(1) }
        let cfg = SCStreamConfiguration()
        cfg.capturesAudio = true
        cfg.captureMicrophone = true
        cfg.sampleRate = 16000
        cfg.channelCount = 1
        cfg.excludesCurrentProcessAudio = true
        cfg.width = 2; cfg.height = 2
        cfg.minimumFrameInterval = CMTime(value: 1, timescale: 1)
        let stream = SCStream(filter: SCContentFilter(display: display, excludingWindows: []), configuration: cfg, delegate: nil)
        try stream.addStreamOutput(rec, type: .screen, sampleHandlerQueue: q)  // ignored; avoids dropped-frame log spam
        try stream.addStreamOutput(rec, type: .audio, sampleHandlerQueue: q)
        try stream.addStreamOutput(rec, type: .microphone, sampleHandlerQueue: q)
        try await stream.startCapture()
        objc_setAssociatedObject(rec, "stream", stream, .OBJC_ASSOCIATION_RETAIN)
        print("recording to \(dir.path)")
    } catch { print("error: \(error)"); exit(1) }
}
dispatchMain()
