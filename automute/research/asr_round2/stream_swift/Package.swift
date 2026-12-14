// swift-tools-version:5.10
import PackageDescription
let package = Package(
    name: "ns", platforms: [.macOS(.v14)],
    dependencies: [.package(url: "https://github.com/FluidInference/FluidAudio.git", exact: "0.18.4")],
    targets: [.executableTarget(name: "ns", dependencies: [.product(name: "FluidAudio", package: "FluidAudio")])])
