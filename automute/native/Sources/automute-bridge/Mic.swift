// The current default input at 16 kHz, read only (never changes or mutes a device): the recording's right channel.
// Follows the default input: CoreAudio listener on default/device-list changes, a fresh queue after every call, and a watchdog
// for a stream that stops delivering or delivers only exact zeros (the Python bridge's right channel stayed silent after a mic change).
import AudioToolbox
import CoreAudio
import Foundation

private func address(_ s: AudioObjectPropertySelector) -> AudioObjectPropertyAddress {
    AudioObjectPropertyAddress(mSelector: s, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
}
private func read<T>(_ obj: AudioObjectID, _ s: AudioObjectPropertySelector, _ value: inout T) -> Bool {
    var a = address(s), n = UInt32(MemoryLayout<T>.size)
    return withUnsafeMutablePointer(to: &value) { AudioObjectGetPropertyData(obj, &a, 0, nil, &n, $0) } == noErr
}
private func defaultInput() -> (uid: CFString, name: String)? {
    var id = AudioDeviceID(0), uid: Unmanaged<CFString>?, name: Unmanaged<CFString>?
    guard read(AudioObjectID(kAudioObjectSystemObject), kAudioHardwarePropertyDefaultInputDevice, &id), id != 0,
          read(id, kAudioDevicePropertyDeviceUID, &uid), read(id, kAudioObjectPropertyName, &name), let uid, let name else { return nil }
    return (uid.takeRetainedValue(), name.takeRetainedValue() as String)
}

final class Mic {
    private let queue = DispatchQueue(label: "mic")  // open / close / watchdog
    private let samples = DispatchQueue(label: "mic-data", qos: .userInteractive)  // callbacks: apart, so stopping never waits on itself
    private var aq: AudioQueueRef?, name = "", lastOpen = Date.distantPast  // queue only
    private let lock = NSLock()  // everything below: take() never waits for a reopen
    private var buf: [Float] = [], generation = 0, lastData = Date(), lastSound = Date(), saidSilent = false

    init() {
        // deliver HAL notifications on CoreAudio's own thread; without a run loop the default device goes stale
        var loop: CFRunLoop? = nil, a = address(kAudioHardwarePropertyRunLoop)
        AudioObjectSetPropertyData(AudioObjectID(kAudioObjectSystemObject), &a, 0, nil, UInt32(MemoryLayout<CFRunLoop?>.size), &loop)
        for s in [kAudioHardwarePropertyDefaultInputDevice, kAudioHardwarePropertyDevices] {
            var a = address(s)
            AudioObjectAddPropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &a, queue) { [weak self] _, _ in
                guard let self else { return }
                if s == kAudioHardwarePropertyDefaultInputDevice { self.open("default input changed") }
                else if self.aq == nil { self.open("devices changed") }
            }
        }
        queue.async { self.open("start") }
        let timer = DispatchSource.makeTimerSource(queue: queue)
        timer.schedule(deadline: .now() + 2, repeating: 2)
        timer.setEventHandler { [weak self] in self?.watch() }
        timer.resume(); self.timer = timer
    }
    private var timer: DispatchSourceTimer?

    /// Between calls (the Python bridge's behaviour).
    func reopen() { queue.async { self.open("after call") } }

    func take() -> [Float] {
        lock.lock(); defer { lock.unlock() }
        let n = min(FRAME, buf.count)
        var out = Array(buf[0..<n]); buf.removeFirst(n)
        out += [Float](repeating: 0, count: FRAME - n)
        return out
    }

    private func received(_ x: UnsafeBufferPointer<Float>, _ gen: Int) -> Bool {
        lock.lock(); defer { lock.unlock() }
        guard gen == generation else { return false }
        lastData = Date()
        if x.contains(where: { $0 != 0 }) { lastSound = lastData; if saidSilent { print("mic sound is back"); saidSilent = false } }
        buf += x
        let keep = Int(0.3 * Double(SR)); if buf.count > keep { buf.removeFirst(buf.count - keep) }  // bounds call/mic skew
        return true
    }

    private func watch() {
        let now = Date()
        if now.timeIntervalSince(lastOpen) < 5 { return }
        lock.lock(); let noData = now.timeIntervalSince(lastData) > 3, quiet = now.timeIntervalSince(lastSound) > 30, said = saidSilent
        if quiet && now.timeIntervalSince(lastOpen) > 30 { saidSilent = true }
        lock.unlock()
        if aq == nil || noData { open("no mic data") }
        else if quiet && now.timeIntervalSince(lastOpen) > 30 {
            if !said { print("mic delivers only zeros (muted on the device?): reopening every 30 s until sound returns") }
            open("silent mic")
        }
    }

    private func open(_ why: String) {
        lock.lock(); generation += 1; let gen = generation; lock.unlock()
        if let q = aq { AudioQueueStop(q, true); AudioQueueDispose(q, true); aq = nil }
        lock.lock(); buf = []; lastData = Date(); lock.unlock()
        lastOpen = Date()
        guard var dev = defaultInput() else { print("mic: no default input, recording silence"); name = ""; return }
        var f = AudioStreamBasicDescription(mSampleRate: Float64(SR), mFormatID: kAudioFormatLinearPCM, mFormatFlags: kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked,
                                            mBytesPerPacket: 4, mFramesPerPacket: 1, mBytesPerFrame: 4, mChannelsPerFrame: 1, mBitsPerChannel: 32, mReserved: 0)
        var q: AudioQueueRef?
        var status = AudioQueueNewInputWithDispatchQueue(&q, &f, 0, samples) { [weak self] aq, b, _, _, _ in
            let x = UnsafeBufferPointer(start: b.pointee.mAudioData.assumingMemoryBound(to: Float.self), count: Int(b.pointee.mAudioDataByteSize) / 4)
            if self?.received(x, gen) == true { AudioQueueEnqueueBuffer(aq, b, 0, nil) }
        }
        guard status == noErr, let q else { print("mic open failed (\(status)), recording silence"); return }
        status = AudioQueueSetProperty(q, kAudioQueueProperty_CurrentDevice, &dev.uid, UInt32(MemoryLayout<CFString>.size))
        for _ in 0..<3 where status == noErr {
            var b: AudioQueueBufferRef?
            status = AudioQueueAllocateBuffer(q, UInt32(FRAME * 4), &b)
            if let b, status == noErr { status = AudioQueueEnqueueBuffer(q, b, 0, nil) }
        }
        if status == noErr { status = AudioQueueStart(q, nil) }
        guard status == noErr else { AudioQueueDispose(q, true); print("mic start failed (\(status)), recording silence"); return }
        aq = q
        if dev.name != name { print("recording your mic: \(dev.name) (\(why))") }
        name = dev.name
    }
}
