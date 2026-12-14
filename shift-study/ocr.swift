// On-device text recognition: prints one JSON line per image: {"f": path, "lines": [...]}
import Foundation
import Vision
import AppKit

for path in CommandLine.arguments.dropFirst() {
    var lines: [String] = []
    if let img = NSImage(contentsOfFile: path),
       let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) {
        let req = VNRecognizeTextRequest()
        req.recognitionLevel = .accurate
        req.automaticallyDetectsLanguage = true
        try? VNImageRequestHandler(cgImage: cg).perform([req])
        lines = (req.results ?? []).compactMap { $0.topCandidates(1).first?.string }
    }
    let data = try! JSONSerialization.data(withJSONObject: ["f": path, "lines": lines])
    print(String(data: data, encoding: .utf8)!)
}
