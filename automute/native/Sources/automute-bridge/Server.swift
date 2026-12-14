// HTTP + WebSocket on 127.0.0.1 with blocking sockets, one thread per connection. Same routes and origin/host checks as live.serve().
import CryptoKit
import Foundation

private func writeAll(_ fd: Int32, _ d: Data) -> Bool {
    d.withUnsafeBytes { b in
        var at = 0
        while at < b.count { let n = Darwin.send(fd, b.baseAddress! + at, b.count - at, 0); if n <= 0 { if n < 0 && errno == EINTR { continue }; return false }; at += n }
        return true
    }
}

private func setTimeout(_ fd: Int32, _ option: Int32, _ seconds: Int) {
    var t = timeval(tv_sec: seconds, tv_usec: 0)
    setsockopt(fd, SOL_SOCKET, option, &t, socklen_t(MemoryLayout<timeval>.size))
}

final class WebSocket {
    private let fd: Int32, out = DispatchQueue(label: "ws-send"), lock = NSLock()
    private var closed = false, lastReceived = Date()
    private var heartbeat: DispatchSourceTimer?
    init(fd: Int32) {
        self.fd = fd
        let t = DispatchSource.makeTimerSource(queue: .global())
        t.schedule(deadline: .now() + 5, repeating: 5)
        t.setEventHandler { [weak self] in
            guard let self else { return }
            self.lock.lock(); let idle = Date().timeIntervalSince(self.lastReceived); self.lock.unlock()
            if idle > 12 { self.drop() } else { self.frame(0x9, Data()) }
        }
        t.resume(); heartbeat = t
    }
    func sendText(_ d: Data) { frame(0x1, d) }
    private func frame(_ op: UInt8, _ payload: Data) {
        var h = Data([0x80 | op])
        if payload.count < 126 { h.append(UInt8(payload.count)) }
        else if payload.count < 65536 { h.append(126); h.append(UInt8(payload.count >> 8)); h.append(UInt8(payload.count & 255)) }
        else { h.append(127); for s in stride(from: 56, through: 0, by: -8) { h.append(UInt8((payload.count >> s) & 255)) } }
        h.append(payload)
        out.async { [self] in
            lock.lock(); let gone = closed; lock.unlock()
            if !gone && !writeAll(fd, h) { drop() }
        }
    }
    func drop() { lock.lock(); if !closed { shutdown(fd, SHUT_RDWR) }; lock.unlock() }

    /// Reads messages until the peer goes away. `buffered`: bytes already read past the HTTP headers.
    func run(_ buffered: Data, message: (_ text: Bool, _ payload: [UInt8]) -> Bool) {
        var pending = [UInt8](buffered), at = 0
        var chunk = [UInt8](repeating: 0, count: 16384)
        func take(_ n: Int) -> [UInt8]? {
            while pending.count - at < n {
                if at > 0 { pending.removeFirst(at); at = 0 }
                let got = recv(fd, &chunk, chunk.count, 0)
                if got < 0 && errno == EINTR { continue }
                if got <= 0 { return nil }
                lock.lock(); lastReceived = Date(); lock.unlock()
                pending += chunk[0..<got]
            }
            defer { at += n }
            return Array(pending[at..<at + n])
        }
        var message_: [UInt8] = [], kind: UInt8 = 0
        while let h = take(2) {
            let fin = h[0] & 0x80 != 0, op = h[0] & 0x0f, masked = h[1] & 0x80 != 0
            var n = Int(h[1] & 0x7f)
            if n >= 126 { guard let e = take(n == 126 ? 2 : 8) else { break }; n = e.reduce(0) { $0 > 1 << 30 ? $0 : $0 << 8 | Int($1) } }
            guard masked, n <= 4 << 20, let mask = take(4), var p = take(n) else { break }
            for i in p.indices { p[i] ^= mask[i & 3] }
            if op == 0x8 { frame(0x8, Data()); break }
            if op == 0x9 { frame(0xA, Data(p)); continue }
            if op == 0xA { continue }
            if op != 0 { kind = op; message_ = p } else { message_ += p }
            if message_.count > 4 << 20 { break }
            if fin { if !message(kind == 0x1, message_) { break }; message_ = [] }
        }
        heartbeat?.cancel()
        out.sync { lock.lock(); closed = true; lock.unlock() }  // no write may hit the fd once the caller closes it
    }
}

struct Request { let method: String, path: String, headers: [String: String], body: Data, rest: Data }

final class Server {
    let port: UInt16, handler: (Request, Int32) -> Void
    private var fd: Int32 = -1
    init(port: UInt16, handler: @escaping (Request, Int32) -> Void) { self.port = port; self.handler = handler }

    /// Browsers always send Origin; only the extension and the dashboard may talk to the bridge (no Origin = local client).
    static func forbidden(_ r: Request, port: UInt16) -> Bool {
        let local = ["127.0.0.1:\(port)", "localhost:\(port)"]
        guard let host = r.headers["host"], local.contains(host) else { return true }  // DNS rebinding
        guard let o = r.headers["origin"] else { return false }
        return !o.hasPrefix("chrome-extension://") && !local.map { "http://\($0)" }.contains(o)
    }

    func start() throws {
        signal(SIGPIPE, SIG_IGN)
        fd = socket(AF_INET, SOCK_STREAM, 0)
        var on: Int32 = 1; setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &on, socklen_t(MemoryLayout<Int32>.size))
        var a = sockaddr_in(); a.sin_len = UInt8(MemoryLayout<sockaddr_in>.size); a.sin_family = sa_family_t(AF_INET); a.sin_port = port.bigEndian
        a.sin_addr.s_addr = inet_addr("127.0.0.1")
        let ok = withUnsafePointer(to: &a) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) } }
        guard ok == 0, listen(fd, 16) == 0 else { throw NSError(domain: "server", code: Int(errno), userInfo: [NSLocalizedDescriptionKey: "port \(port): \(String(cString: strerror(errno))) (is the other bridge running?)"]) }
        Thread.detachNewThread { [self] in
            while true {
                let c = accept(fd, nil, nil)
                if c < 0 { if errno != EINTR && errno != ECONNABORTED { usleep(100_000) }; continue }
                Thread.detachNewThread { self.serve(c) }
            }
        }
    }

    private func serve(_ c: Int32) {
        defer { close(c) }
        setTimeout(c, SO_RCVTIMEO, 10); setTimeout(c, SO_SNDTIMEO, 5)
        var d = Data(), chunk = [UInt8](repeating: 0, count: 4096)
        func more() -> Bool { let n = recv(c, &chunk, chunk.count, 0); if n <= 0 { return false }; d.append(contentsOf: chunk[0..<n]); return true }
        var end: Range<Data.Index>?
        while end == nil { if !more() || d.count > 65536 { return }; end = d.range(of: Data("\r\n\r\n".utf8)) }
        let head = String(decoding: d[d.startIndex..<end!.lowerBound], as: UTF8.self).components(separatedBy: "\r\n")
        let first = head[0].split(separator: " ")
        guard first.count >= 2 else { return }
        var headers: [String: String] = [:]
        for l in head.dropFirst() { if let i = l.firstIndex(of: ":") { headers[l[..<i].lowercased()] = l[l.index(after: i)...].trimmingCharacters(in: .whitespaces) } }
        d = Data(d[end!.upperBound...])
        let length = Int(headers["content-length"] ?? "0") ?? -1
        guard length >= 0 && length <= 1 << 20 else { return }
        while d.count < length { if !more() { return } }
        let path = String(first[1].split(separator: "?", maxSplits: 1, omittingEmptySubsequences: false)[0])
        handler(Request(method: String(first[0]), path: path, headers: headers, body: Data(d.prefix(length)), rest: Data(d.dropFirst(length))), c)
    }

    static func respond(_ c: Int32, _ status: String, _ type: String = "text/plain; charset=utf-8", _ body: Data = Data()) {
        let h = "HTTP/1.1 \(status)\r\nContent-Type: \(type)\r\nContent-Length: \(body.count)\r\nCache-Control: no-cache\r\nConnection: close\r\n\r\n"
        _ = writeAll(c, Data(h.utf8) + body)
    }

    /// Completes the handshake; nil (and a 400) when the request is no WebSocket upgrade.
    static func upgrade(_ r: Request, _ c: Int32) -> WebSocket? {
        guard r.headers["upgrade"]?.lowercased() == "websocket", let k = r.headers["sec-websocket-key"] else { respond(c, "400 Bad Request"); return nil }
        let accept = Data(Insecure.SHA1.hash(data: Data((k + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").utf8))).base64EncodedString()
        guard writeAll(c, Data("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: \(accept)\r\n\r\n".utf8)) else { return nil }
        setTimeout(c, SO_RCVTIMEO, 0)  // the heartbeat drops dead peers
        return WebSocket(fd: c)
    }
}
