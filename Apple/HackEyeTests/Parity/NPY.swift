//
//  NPY.swift
//  HackEyeTests
//
//  NPY v1/v2 and NPZ (zip, stored or deflated, zip64 extras) readers for the parity corpus
//  (common/fixtures/parity, HKA26.2). Supported dtypes: <f8 <f4 <f2 |u1 <i4 <i8, C order.
//

import Compression
import Foundation

nonisolated struct NPY {
    enum ReadError: Error { case format(String) }

    let descr: String
    let shape: [Int]
    /// The raw little-endian data (C order).
    let data: Data

    var count: Int { shape.reduce(1, *) }

    init(data file: Data) throws {
        let b = [UInt8](file.prefix(16))
        guard b.count >= 10, b[0] == 0x93, String(decoding: b[1..<6], as: UTF8.self) == "NUMPY" else {
            throw ReadError.format("not an NPY file")
        }
        let headerLen: Int, start: Int
        if b[6] == 1 {
            headerLen = Int(b[8]) | Int(b[9]) << 8
            start = 10
        } else {
            headerLen = Int(b[8]) | Int(b[9]) << 8 | Int(b[10]) << 16 | Int(b[11]) << 24
            start = 12
        }
        let header = String(decoding: file[file.startIndex + start..<file.startIndex + start + headerLen], as: UTF8.self)
        func value(_ key: String) -> Substring? {
            guard let r = header.range(of: "'\(key)': ") else { return nil }
            return header[r.upperBound...]
        }
        descr = value("descr").map { String($0.dropFirst().prefix { $0 != "'" }) } ?? ""
        if value("fortran_order")?.hasPrefix("True") == true { throw ReadError.format("fortran order") }
        let shapeText = value("shape").map { String($0.dropFirst().prefix { $0 != ")" }) } ?? ""
        shape = shapeText.split(separator: ",").compactMap { Int($0.trimmingCharacters(in: .whitespaces)) }
        data = file.subdata(in: file.startIndex + start + headerLen..<file.endIndex)
    }

    init(url: URL) throws { try self.init(data: Data(contentsOf: url)) }

    private func load<T>(_ type: T.Type) -> [T] {
        data.withUnsafeBytes { raw in Array(raw.bindMemory(to: T.self).prefix(count)) }
    }

    var doubles: [Double] {
        switch descr {
        case "<f8": return load(Double.self)
        case "<f4": return load(Float.self).map(Double.init)
        case "<f2": return load(Float16.self).map(Double.init)
        case "|u1", "|b1": return load(UInt8.self).map(Double.init)
        case "<i4": return load(Int32.self).map(Double.init)
        case "<i8": return load(Int64.self).map(Double.init)
        default: return []
        }
    }

    var floats: [Float] {
        switch descr {
        case "<f4": return load(Float.self)
        case "<f2": return load(Float16.self).map(Float.init)
        default: return doubles.map(Float.init)
        }
    }

    var float16s: [Float16] { descr == "<f2" ? load(Float16.self) : floats.map(Float16.init) }

    var bytes: [UInt8] { descr == "|u1" ? load(UInt8.self) : doubles.map { UInt8($0) } }
}

nonisolated struct NPZ {
    let arrays: [String: NPY]

    subscript(name: String) -> NPY? { arrays[name] }

    init(url: URL) throws {
        let z = [UInt8](try Data(contentsOf: url))
        func u16(_ o: Int) -> Int { Int(z[o]) | Int(z[o + 1]) << 8 }
        func u32(_ o: Int) -> Int { u16(o) | u16(o + 2) << 16 }
        func u64(_ o: Int) -> Int { u32(o) | u32(o + 4) << 32 }
        // End of central directory.
        var eocd = z.count - 22
        while eocd >= 0, u32(eocd) != 0x0605_4b50 { eocd -= 1 }
        guard eocd >= 0 else { throw NPY.ReadError.format("no zip end record") }
        let entries = u16(eocd + 10)
        var cd = u32(eocd + 16)
        var out: [String: NPY] = [:]
        for _ in 0..<entries {
            guard u32(cd) == 0x0201_4b50 else { throw NPY.ReadError.format("bad central directory") }
            let method = u16(cd + 10)
            var csize = u32(cd + 20), usize = u32(cd + 24)
            let nlen = u16(cd + 28), elen = u16(cd + 30), clen = u16(cd + 32)
            var local = u32(cd + 42)
            let name = String(decoding: z[(cd + 46)..<(cd + 46 + nlen)], as: UTF8.self)
            // zip64 extra (id 1): the 0xFFFFFFFF fields follow in order usize, csize, offset.
            var e = cd + 46 + nlen
            while e < cd + 46 + nlen + elen {
                let id = u16(e), size = u16(e + 2)
                if id == 1 {
                    var p = e + 4
                    if usize == 0xFFFF_FFFF { usize = u64(p); p += 8 }
                    if csize == 0xFFFF_FFFF { csize = u64(p); p += 8 }
                    if local == 0xFFFF_FFFF { local = u64(p) }
                }
                e += 4 + size
            }
            let dataStart = local + 30 + u16(local + 26) + u16(local + 28)
            let comp = Array(z[dataStart..<(dataStart + csize)])
            let raw: Data
            if method == 0 {
                raw = Data(comp)
            } else if method == 8 {
                var dst = [UInt8](repeating: 0, count: usize)
                let n = comp.withUnsafeBufferPointer { s in
                    dst.withUnsafeMutableBufferPointer { d in
                        compression_decode_buffer(d.baseAddress!, usize, s.baseAddress!, csize, nil, COMPRESSION_ZLIB)
                    }
                }
                guard n == usize else { throw NPY.ReadError.format("inflate \(name): \(n) of \(usize) bytes") }
                raw = Data(dst)
            } else {
                throw NPY.ReadError.format("zip method \(method)")
            }
            out[name.hasSuffix(".npy") ? String(name.dropLast(4)) : name] = try NPY(data: raw)
            cd += 46 + nlen + elen + clen
        }
        arrays = out
    }
}

private final class FixturesBundleToken {}

/// Paths of the repo fixtures. The simulator / macOS read them in place; on a device they come from the test bundle's
/// `ParityRoot` (the "Copy parity fixtures" build phase copies them there with the repo's layout).
nonisolated enum Fixtures {
    /// The repo root: the first ancestor of this file with `common/fixtures/parity`, else the bundled copy.
    static func repoRoot(file: String = #filePath) -> URL? {
        var url = URL(fileURLWithPath: file).deletingLastPathComponent()
        while url.path != "/" {
            if FileManager.default.fileExists(atPath: url.appendingPathComponent("common/fixtures/parity").path) {
                return url
            }
            url.deleteLastPathComponent()
        }
        return bundledRoot
    }

    /// The fixtures copied into the test bundle, if there.
    static var bundledRoot: URL? {
        guard let res = Bundle(for: FixturesBundleToken.self).resourceURL?.appendingPathComponent("ParityRoot") else { return nil }
        return FileManager.default.fileExists(atPath: res.appendingPathComponent("common/fixtures/parity").path) ? res : nil
    }

    static var parity: URL? { repoRoot()?.appendingPathComponent("common/fixtures/parity") }

    static func parityCase(_ name: String) -> URL? {
        name.hasPrefix("full") ? fullParity?.appendingPathComponent(name) : parity?.appendingPathComponent(name)
    }

    /// The full 0-450 s replay cases (outside git, X8): `HACKEYE_PARITY_FULL`, else `~/media/hackeye/parity` of the
    /// user owning the repo. Nil when the folder is not there.
    static var fullParity: URL? {
        var url: URL
        if let env = ProcessInfo.processInfo.environment["HACKEYE_PARITY_FULL"], !env.isEmpty {
            url = URL(fileURLWithPath: env)
        } else {
            guard let root = repoRoot(), root != bundledRoot else { return nil }
            let parts = root.pathComponents  // ["/", "Users", "<user>", ...]
            guard parts.count >= 3 else { return nil }
            url = URL(fileURLWithPath: "/" + parts[1...2].joined(separator: "/")).appendingPathComponent("media/hackeye/parity")
        }
        return FileManager.default.fileExists(atPath: url.path) ? url : nil
    }

    /// The Mac-made OpenCV references of the S1 front end.
    static var s1Refs: URL? {
        repoRoot()?.appendingPathComponent("Apple/HackEyeTests/Parity/Fixtures/s1_refs.npz")
    }
}
