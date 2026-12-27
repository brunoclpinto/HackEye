//
//  LiveFrontEnd.swift
//  HackEye
//
//  HKA26.2 X8 / X9: camera pixels to the models' inputs, the phone's own way (the phone is the reference for live
//  behaviour; the Lab's CPU INTER_AREA chain is kept in `Raster` / `Letterbox` / `HkmDepth` for the replay parity).
//  Every input is made from the camera buffer (420f, sensor orientation, often 4K) in one hardware scaling pass
//  (`VTPixelTransferSession`), then turned upright with vImage straight into the model's input buffer:
//  * Seg: the frame scaled to the letterbox's image size, rotated into the black canvas at the letterbox offset
//    (`Letterbox.params`, the Lab's geometry). The canvas is the BGRA buffer the model reads.
//  * Depth: the frame scaled straight to the network input (640 x 352 / 352 x 640; the Lab's two INTER_AREA steps
//    are the same non-uniform scale).
//  * Motion: every source frame scaled to the motion size as full-range 420 YpCbCr; its luma plane, rotated upright,
//    is the gray frame (the Lab takes OpenCV's RGB2GRAY of the decoded RGB: a slightly different weighting of the
//    same luma, which the phase correlation and flow do not depend on).
//  * LiDAR: the depth record (upright Float16, as `lidar.bin` stores it) resampled to the depth grid
//    (`lab/stages/lidar.py:to_grid`).
//

import Accelerate
import CoreVideo
import Foundation
import VideoToolbox

public nonisolated final class LiveFrontEnd: @unchecked Sendable {
    private var session: VTPixelTransferSession?
    private struct PoolKey: Hashable { let format: OSType; let w: Int; let h: Int }
    private var pools: [PoolKey: CVPixelBufferPool] = [:]

    public init() {
        var s: VTPixelTransferSession?
        VTPixelTransferSessionCreate(allocator: kCFAllocatorDefault, pixelTransferSessionOut: &s)
        if let s { VTSessionSetProperty(s, key: kVTPixelTransferPropertyKey_RealTime, value: kCFBooleanTrue) }
        session = s
    }

    deinit { if let session { VTPixelTransferSessionInvalidate(session) } }

    /// A buffer of `w x h` in `format` from a reusable pool.
    func pooled(w: Int, h: Int, format: OSType = kCVPixelFormatType_32BGRA) -> CVPixelBuffer? {
        let key = PoolKey(format: format, w: w, h: h)
        if pools[key] == nil {
            var pool: CVPixelBufferPool?
            let attrs: [CFString: Any] = [kCVPixelBufferPixelFormatTypeKey: format,
                                          kCVPixelBufferWidthKey: w, kCVPixelBufferHeightKey: h,
                                          kCVPixelBufferIOSurfacePropertiesKey: [:] as CFDictionary]
            CVPixelBufferPoolCreate(kCFAllocatorDefault, nil, attrs as CFDictionary, &pool)
            pools[key] = pool
        }
        guard let pool = pools[key] else { return nil }
        var dst: CVPixelBuffer?
        CVPixelBufferPoolCreatePixelBuffer(kCFAllocatorDefault, pool, &dst)
        return dst
    }

    /// `src` scaled (whole frame to whole buffer) into a `w x h` buffer of `format`, in one hardware pass.
    func scaled(_ src: CVPixelBuffer, w: Int, h: Int, format: OSType = kCVPixelFormatType_32BGRA) -> CVPixelBuffer? {
        guard let session, let dst = pooled(w: w, h: h, format: format),
              VTPixelTransferSessionTransferImage(session, from: src, to: dst) == noErr else { return nil }
        return dst
    }

    /// The vImage rotation constant of a clockwise angle (0 / 90 / 180 / 270).
    static func rotationConstant(_ angle: Int) -> UInt8 {
        switch ((angle % 360) + 360) % 360 {
            case 90: return UInt8(kRotate90DegreesClockwise)
            case 180: return UInt8(kRotate180DegreesClockwise)
            case 270: return UInt8(kRotate270DegreesClockwise)
            default: return UInt8(kRotate0DegreesClockwise)
        }
    }

    /// BGRA `src` rotated clockwise by `angle` into `dst` with its top-left at (`x`, `y`).
    static func rotate(_ src: CVPixelBuffer, angle: Int, into dst: CVPixelBuffer, x: Int, y: Int) -> Bool {
        CVPixelBufferLockBaseAddress(src, .readOnly)
        CVPixelBufferLockBaseAddress(dst, [])
        defer {
            CVPixelBufferUnlockBaseAddress(dst, [])
            CVPixelBufferUnlockBaseAddress(src, .readOnly)
        }
        guard let sb = CVPixelBufferGetBaseAddress(src), let db = CVPixelBufferGetBaseAddress(dst) else { return false }
        let sw = CVPixelBufferGetWidth(src), sh = CVPixelBufferGetHeight(src)
        let quarter = angle % 180 != 0
        let rw = quarter ? sh : sw, rh = quarter ? sw : sh
        let dRow = CVPixelBufferGetBytesPerRow(dst)
        guard x >= 0, y >= 0, x + rw <= CVPixelBufferGetWidth(dst), y + rh <= CVPixelBufferGetHeight(dst) else { return false }
        var s = vImage_Buffer(data: sb, height: vImagePixelCount(sh), width: vImagePixelCount(sw),
                              rowBytes: CVPixelBufferGetBytesPerRow(src))
        var d = vImage_Buffer(data: db.advanced(by: y * dRow + x * 4), height: vImagePixelCount(rh),
                              width: vImagePixelCount(rw), rowBytes: dRow)
        let back: [UInt8] = [0, 0, 0, 255]
        return vImageRotate90_ARGB8888(&s, &d, rotationConstant(angle), back, vImage_Flags(kvImageNoFlags)) == kvImageNoError
    }

    /// Fills a BGRA buffer with opaque black.
    static func fillBlack(_ pb: CVPixelBuffer) {
        CVPixelBufferLockBaseAddress(pb, [])
        defer { CVPixelBufferUnlockBaseAddress(pb, []) }
        guard let base = CVPixelBufferGetBaseAddress(pb) else { return }
        var b = vImage_Buffer(data: base, height: vImagePixelCount(CVPixelBufferGetHeight(pb)),
                              width: vImagePixelCount(CVPixelBufferGetWidth(pb)), rowBytes: CVPixelBufferGetBytesPerRow(pb))
        let black: [UInt8] = [0, 0, 0, 255]
        vImageBufferFill_ARGB8888(&b, black, vImage_Flags(kvImageNoFlags))
    }

    /// The upright size of a sensor-orientation buffer.
    static func upright(_ src: CVPixelBuffer, angle: Int) -> (w: Int, h: Int) {
        let w = CVPixelBufferGetWidth(src), h = CVPixelBufferGetHeight(src)
        return angle % 180 != 0 ? (h, w) : (w, h)
    }

    /// The seg model's input: the upright frame letterboxed into a `dstW x dstH` black BGRA canvas, and its geometry.
    // py: engine/infer/segmentation/letterbox.py:letterbox_with_meta (geometry; the scaling is the phone's)
    public func segInput(_ src: CVPixelBuffer, angle: Int, dstW: Int, dstH: Int) -> (canvas: CVPixelBuffer, meta: Letterbox.Meta)? {
        let (uw, uh) = Self.upright(src, angle: angle)
        let meta = Letterbox.params(srcW: Double(uw), srcH: Double(uh), dstW: Double(dstW), dstH: Double(dstH))
        let rw = max(1, pyRound(Double(uw) * meta.scale)), rh = max(1, pyRound(Double(uh) * meta.scale))
        let quarter = angle % 180 != 0
        guard let small = scaled(src, w: quarter ? rh : rw, h: quarter ? rw : rh),
              let canvas = pooled(w: dstW, h: dstH) else { return nil }
        Self.fillBlack(canvas)
        guard Self.rotate(small, angle: angle, into: canvas, x: pyRound(meta.padX), y: pyRound(meta.padY)) else { return nil }
        return (canvas, meta)
    }

    /// The depth network's input: the upright frame scaled to `w x h` (BGRA).
    public func depthInput(_ src: CVPixelBuffer, angle: Int, w: Int, h: Int) -> CVPixelBuffer? {
        let quarter = angle % 180 != 0
        guard let small = scaled(src, w: quarter ? h : w, h: quarter ? w : h) else { return nil }
        if angle % 360 == 0 { return small }
        guard let dst = pooled(w: w, h: h), Self.rotate(small, angle: angle, into: dst, x: 0, y: 0) else { return nil }
        return dst
    }

    /// The upright gray motion frame (`w x h` upright): the luma of the frame scaled to the motion size.
    public func motionGray(_ src: CVPixelBuffer, angle: Int, w: Int, h: Int) -> ImageU8? {
        let quarter = angle % 180 != 0
        guard let b = scaled(src, w: quarter ? h : w, h: quarter ? w : h,
                             format: kCVPixelFormatType_420YpCbCr8BiPlanarFullRange) else { return nil }
        CVPixelBufferLockBaseAddress(b, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(b, .readOnly) }
        guard let y = CVPixelBufferGetBaseAddressOfPlane(b, 0) else { return nil }
        var s = vImage_Buffer(data: y, height: vImagePixelCount(CVPixelBufferGetHeightOfPlane(b, 0)),
                              width: vImagePixelCount(CVPixelBufferGetWidthOfPlane(b, 0)),
                              rowBytes: CVPixelBufferGetBytesPerRowOfPlane(b, 0))
        var out = [UInt8](repeating: 0, count: w * h)
        let err = out.withUnsafeMutableBytes { o -> vImage_Error in
            var d = vImage_Buffer(data: o.baseAddress, height: vImagePixelCount(h), width: vImagePixelCount(w), rowBytes: w)
            return vImageRotate90_Planar8(&s, &d, Self.rotationConstant(angle), 0, vImage_Flags(kvImageNoFlags))
        }
        guard err == kvImageNoError else { return nil }
        return ImageU8(width: w, height: h, channels: 1, data: out)
    }

    /// Cells of the depth grid that take the LiDAR value: at least this share of their LiDAR pixels measured.
    static let minCover: Float = 0.5

    /// LiDAR depth (upright Float16 metres, 0 / non-finite = none) on the depth grid: the mean of the measured pixels
    /// of each cell by area, NaN where fewer than `minCover` of them measured.
    // py: lab/stages/lidar.py:to_grid
    public static func lidarGrid(bits: [UInt16], width: Int, height: Int, gridW: Int, gridH: Int) -> [Float] {
        var d = [Float](repeating: 0, count: width * height), ok = d
        for i in 0..<min(bits.count, d.count) {
            let v = Float(Float16(bitPattern: bits[i]))
            if v.isFinite && v > 0 { d[i] = v; ok[i] = 1 }
        }
        let s = Resize.area(ImageF32(width: width, height: height, data: d), width: gridW, height: gridH)
        let c = Resize.area(ImageF32(width: width, height: height, data: ok), width: gridW, height: gridH)
        return zip(s.data, c.data).map { $1 < minCover ? .nan : $0 / $1 }
    }
}
