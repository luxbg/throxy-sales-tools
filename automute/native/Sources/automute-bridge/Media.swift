// Pause/resume other media with media-control: explicit pause only when something is playing, resume only what we paused.
import Foundation

private let MEDIA = ["/opt/homebrew/bin/media-control", "/usr/local/bin/media-control"].first { FileManager.default.isExecutableFile(atPath: $0) }
var mediaAvailable: Bool { MEDIA != nil }

private func run(_ args: [String]) -> Data? {
    guard let MEDIA else { return nil }
    let p = Process(), out = Pipe(), done = DispatchSemaphore(value: 0)
    p.executableURL = URL(fileURLWithPath: MEDIA); p.arguments = args; p.standardOutput = out; p.standardError = FileHandle.nullDevice
    p.terminationHandler = { _ in done.signal() }
    do { try p.run() } catch { print("media \(args[0]) skipped: \(error.localizedDescription)"); return nil }
    var data = Data()
    let read = DispatchGroup()
    DispatchQueue.global().async(group: read) { data = out.fileHandleForReading.readDataToEndOfFile() }  // drain: "get" can carry artwork
    if done.wait(timeout: .now() + 2) == .timedOut { p.terminate(); print("media \(args[0]) skipped: timed out"); return nil }
    _ = read.wait(timeout: .now() + 1)
    return data
}

func pauseMedia() -> Bool {
    guard let d = run(["get"]), let j = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any], j["playing"] as? Bool == true else { return false }
    return run(["pause"]) != nil
}
func resumeMedia() { _ = run(["play"]) }
