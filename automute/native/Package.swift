// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "automute-bridge",
    platforms: [.macOS(.v13)],
    targets: [
        .systemLibrary(name: "CSoxr", providers: [.brew(["libsoxr"])]),
        .executableTarget(name: "automute-bridge", dependencies: ["CSoxr"],
                          swiftSettings: [.unsafeFlags(["-I/opt/homebrew/include"])],
                          linkerSettings: [.unsafeFlags(["-L/opt/homebrew/lib"])]),
    ]
)
