//
//  ARKitRecordTests.swift
//  HackEyeTests
//
//  The ARKit recording mode's value types (HKA26.2, `common/docs/device-parity.md` section 5): the `arpose` and
//  `plane` lines, the header `depth` / `arkit` blocks, the host clock conversion, the depth record and the
//  sample buffer wrapper. Simulator-safe: no ARSession runs.
//

import ARKit
import CoreMedia
import CoreVideo
import Foundation
import Testing
import simd
@testable import HackEye

@Suite("ARKit recording records")
struct ARKitRecordTests {

  // MARK: - Helpers

  private func object<T: Encodable>(_ record: T) throws -> [String: Any] {
    let data = try JSONLineFile.encodeLine(record)
    let parsed = try JSONSerialization.jsonObject(with: data)
    return try #require(parsed as? [String: Any])
  }

  private func keys(_ object: [String: Any]) -> Set<String> { Set(object.keys) }

  private var identity: [Float] { ARKitMatrix.columnMajor(matrix_identity_float4x4) }

  // MARK: - arpose

  @Test func arposeLineHasExactKeys() throws {
    let line = try object(
      TelemetryARPose(t: 123456.8, T: identity, tracking: "limited", reason: "initializing")
    )
    #expect(keys(line) == ["type", "t", "T", "tracking", "reason"])
    #expect(line["type"] as? String == "arpose")
    #expect(line["tracking"] as? String == "limited")
    #expect(line["reason"] as? String == "initializing")
    #expect((line["T"] as? [Double])?.count == 16)
  }

  @Test func aposeReasonIsNullWhenNormal() throws {
    let line = try object(TelemetryARPose(t: 1, T: identity, tracking: "normal"))
    #expect(keys(line) == ["type", "t", "T", "tracking", "reason"])
    #expect(line["reason"] is NSNull)
  }

  @Test func matrixIsColumnMajor() {
    var m = matrix_identity_float4x4
    m.columns.3 = SIMD4<Float>(1, 2, 3, 1)
    let flat = ARKitMatrix.columnMajor(m)
    #expect(flat.count == 16)
    #expect(Array(flat[12...15]) == [1, 2, 3, 1])
    #expect(Array(flat[0...3]) == [1, 0, 0, 0])
  }

  @Test func trackingNames() {
    let normal = ARKitCapture.trackingNames(.normal)
    #expect(normal.tracking == "normal")
    #expect(normal.reason == nil)
    let unavailable = ARKitCapture.trackingNames(.notAvailable)
    #expect(unavailable.tracking == "notAvailable")
    #expect(unavailable.reason == nil)
    let limited = ARKitCapture.trackingNames(.limited(.excessiveMotion))
    #expect(limited.tracking == "limited")
    #expect(limited.reason == "excessiveMotion")
    #expect(ARKitCapture.trackingNames(.limited(.initializing)).reason == "initializing")
    #expect(ARKitCapture.trackingNames(.limited(.insufficientFeatures)).reason == "insufficientFeatures")
    #expect(ARKitCapture.trackingNames(.limited(.relocalizing)).reason == "relocalizing")
  }

  // MARK: - plane

  @Test func planeLineHasExactKeys() throws {
    let line = try object(
      TelemetryPlane(
        t: 123456.8, id: "6F1C2D3E-0000-0000-0000-000000000001", event: .add, center: [0.1, 0, -0.2],
        extent: [1.5, 2.5], T: identity, classification: "floor"
      )
    )
    #expect(
      keys(line) == ["type", "t", "id", "event", "center", "extent", "T", "alignment", "classification"])
    #expect(line["type"] as? String == "plane")
    #expect(line["event"] as? String == "add")
    #expect(line["alignment"] as? String == "horizontal")
    #expect(line["classification"] as? String == "floor")
    #expect((line["center"] as? [Double])?.count == 3)
    #expect((line["extent"] as? [Double])?.count == 2)
    #expect((line["T"] as? [Double])?.count == 16)
  }

  @Test func planeEventNames() {
    #expect(TelemetryPlane.Event.add.rawValue == "add")
    #expect(TelemetryPlane.Event.update.rawValue == "update")
    #expect(TelemetryPlane.Event.remove.rawValue == "remove")
  }

  // MARK: - header blocks

  private func header(arkit: ARKitCaptureInfo?, depth: Bool) -> TelemetryHeader {
    TelemetryHeader(
      name: "Chest-center-iphone-0001",
      device: .init(model: "iPhone13,4", marketing: "iPhone 12 Pro Max", os: "iOS 27.2.1", app: "HackEye 26.2 (1)"),
      start: .init(hostT: 123456.789, utc: "2026-12-22T10:15:00.123Z"),
      clocks: .init(videoPts: "host", motion: "host", depth: depth ? "host" : nil, checkedOnDevice: true),
      mount: .init(location: "chest", side: "center", userHeightM: 1.78, notes: ""),
      camera: .init(
        deviceType: "builtInWideAngleCamera", position: "back", uniqueID: "test-camera",
        formatW: 1920, formatH: 1440, fieldOfViewDeg: nil, geometricDistortionCorrection: nil,
        stabilization: "unknown", zoom: 1.0, hdr: nil, colorSpace: nil,
        intrinsicsDelivery: true, lensCalibration: nil
      ),
      video: .init(
        file: "Chest-center-iphone-0001.mov", codec: "hvc1", w: 1440, h: 1920, fps: 30,
        orientation: .portrait, rotationAppliedDeg: 90, firstFrameHostT: 123456.801
      ),
      motion: .init(rateHz: 100, referenceFrame: "xMagneticNorthZVertical"),
      location: .init(),
      lidar: arkit == nil
        ? TelemetryHeader.Lidar(enabled: depth, file: depth ? "Chest-center-iphone-0001.lidar.bin" : nil)
        : nil,
      segment: nil,
      depth: arkit == nil
        ? nil
        : TelemetryHeader.Depth(
          enabled: depth, sensor: "arkit", file: depth ? "Chest-center-iphone-0001.lidar.bin" : nil),
      arkit: arkit
    )
  }

  @Test func arkitHeaderHasDepthAndArkitBlocks() throws {
    let info = ARKitCaptureInfo(format: [1920, 1440, 30], sceneDepth: true)
    let line = try object(header(arkit: info, depth: true))

    #expect(line["lidar"] == nil)
    let depth = try #require(line["depth"] as? [String: Any])
    #expect(keys(depth) == ["enabled", "sensor", "file"])
    #expect(depth["enabled"] as? Bool == true)
    #expect(depth["sensor"] as? String == "arkit")
    #expect(depth["file"] as? String == "Chest-center-iphone-0001.lidar.bin")

    let arkit = try #require(line["arkit"] as? [String: Any])
    #expect(keys(arkit) == ["format", "worldAlignment", "sceneDepth", "planeDetection"])
    #expect(arkit["format"] as? [Int] == [1920, 1440, 30])
    #expect(arkit["worldAlignment"] as? String == "gravity")
    #expect(arkit["sceneDepth"] as? Bool == true)
    #expect(arkit["planeDetection"] as? String == "horizontal")
  }

  @Test func arkitBlockKeepsOptionalKeysOnlyWhenSet() throws {
    let info = ARKitCaptureInfo(
      format: [1920, 1440, 30], sceneDepth: false, clockOffsetS: 0.5, defaultFormat: [1920, 1440, 60])
    let block = try object(info)
    #expect(
      keys(block) == ["format", "worldAlignment", "sceneDepth", "planeDetection", "clockOffsetS", "defaultFormat"])
  }

  @Test func headerWithoutArkitIsUnchanged() throws {
    let line = try object(header(arkit: nil, depth: true))
    #expect(line["depth"] == nil)
    #expect(line["arkit"] == nil)
    let lidar = try #require(line["lidar"] as? [String: Any])
    #expect(keys(lidar) == ["enabled", "file"])
  }

  @Test func lidarFileHeaderSensorOnlyForArkit() throws {
    var header = LidarFileHeader(
      name: "n", depthW: 256, depthH: 192, orientation: .portrait, rotationAppliedDeg: 90)
    #expect(try object(header)["sensor"] == nil)
    header.sensor = "arkit"
    #expect(try object(header)["sensor"] as? String == "arkit")
  }

  // MARK: - settings

  @Test func retiredArkitKeyIsRemovedByTheMigration() {
    let suite = UUID().uuidString
    let defaults = UserDefaults(suiteName: suite)!
    defer { defaults.removePersistentDomain(forName: suite) }

    defaults.set(true, forKey: "captureFeed.arkit")
    defaults.set(true, forKey: CaptureSettings.Key.enabled)
    LegacySettingsMigration.run(defaults)
    #expect(defaults.object(forKey: "captureFeed.arkit") == nil)
    #expect(defaults.bool(forKey: CaptureSettings.Key.enabled))
    LegacySettingsMigration.run(defaults)  // idempotent
    #expect(defaults.object(forKey: "captureFeed.arkit") == nil)
  }

  // MARK: - backend choice (HKA26.3)

  @Test func backendIsArkitOnTheWideCameraWhenSupported() {
    #expect(ARKitUnavailable.backend(isWideCamera: true, arkitSupported: true, sessionFailed: false) == nil)
  }

  @Test func backendFallbackReasons() {
    #expect(ARKitUnavailable.backend(isWideCamera: true, arkitSupported: false, sessionFailed: false) == .unsupported)
    #expect(ARKitUnavailable.backend(isWideCamera: false, arkitSupported: true, sessionFailed: false) == .camera)
    #expect(ARKitUnavailable.backend(isWideCamera: true, arkitSupported: true, sessionFailed: true) == .sessionFailed)
  }

  @Test func headersCarryArkitUnavailableOnlyOnFallback() throws {
    var h = header(arkit: nil, depth: false)
    #expect(try object(h)["arkitUnavailable"] == nil)
    h.arkitUnavailable = .camera
    #expect(try object(h)["arkitUnavailable"] as? String == "camera")

    let timings = TimingsHeader(
      name: "n", device: "d", os: "27", configSha256: "a", labVersion: "v", models: [:], scheduler: "free",
      stages: [], arkitUnavailable: .sessionFailed)
    #expect(try object(timings)["arkitUnavailable"] as? String == "sessionFailed")
    let live = LiveHeader(name: "n", configSha256: "a", labVersion: "v", arkitUnavailable: .unsupported)
    #expect(try object(live)["arkitUnavailable"] as? String == "unsupported")
    #expect(try object(LiveHeader(name: "n", configSha256: "a", labVersion: "v"))["arkitUnavailable"] == nil)
  }

  // MARK: - clock

  @Test func clockIsIdentityWithinTolerance() {
    #expect(ARKitClock.measure(hostNow: 5000.01, systemUptime: 5000.0).offsetS == 0)
    #expect(ARKitClock.measure(hostNow: 5000.0, systemUptime: 5000.04).offsetS == 0)
  }

  @Test func clockKeepsALargeOffset() {
    let clock = ARKitClock.measure(hostNow: 5000.0, systemUptime: 4000.0)
    #expect(clock.offsetS == 1000.0)
    #expect(clock.hostSeconds(4001.5) == 5001.5)
  }

  // MARK: - depth record

  private func makePixelBuffer(width: Int, height: Int, format: OSType) throws -> CVPixelBuffer {
    var buffer: CVPixelBuffer?
    let status = CVPixelBufferCreate(kCFAllocatorDefault, width, height, format, nil, &buffer)
    #expect(status == kCVReturnSuccess)
    return try #require(buffer)
  }

  @Test func depthRecordIsRotatedUprightWithScaledIntrinsics() throws {
    // 4 x 2 depth map, values 1...8 metres (row-major), confidence (index % 3).
    let depth = try makePixelBuffer(width: 4, height: 2, format: kCVPixelFormatType_DepthFloat32)
    let confidence = try makePixelBuffer(width: 4, height: 2, format: kCVPixelFormatType_OneComponent8)
    CVPixelBufferLockBaseAddress(depth, [])
    CVPixelBufferLockBaseAddress(confidence, [])
    let depthBase = try #require(CVPixelBufferGetBaseAddress(depth))
    let confidenceBase = try #require(CVPixelBufferGetBaseAddress(confidence))
    let depthRow = CVPixelBufferGetBytesPerRow(depth)
    let confidenceRow = CVPixelBufferGetBytesPerRow(confidence)
    for y in 0..<2 {
      for x in 0..<4 {
        let i = y * 4 + x
        depthBase.advanced(by: y * depthRow).assumingMemoryBound(to: Float.self)[x] = Float(i + 1)
        confidenceBase.advanced(by: y * confidenceRow).assumingMemoryBound(to: UInt8.self)[x] = UInt8(i % 3)
      }
    }
    CVPixelBufferUnlockBaseAddress(confidence, [])
    CVPixelBufferUnlockBaseAddress(depth, [])

    // Colour image 8 x 4: the depth map is half its size.
    let map = ARKitDepthMap(
      depthMap: depth, confidenceMap: confidence, fx: 10, fy: 12, cx: 4, cy: 2, imageW: 8, imageH: 4)
    let record = try #require(
      DepthMapRotation.uprightRecord(arkit: map, t: 10.0, videoT: 10.01, orientation: .portrait))

    // 90 degrees clockwise: (x, y) -> (height - 1 - y, x), output 2 wide and 4 tall.
    #expect(record.w == 2)
    #expect(record.h == 4)
    #expect(record.t == 10.0)
    #expect(record.videoT == 10.01)
    #expect(record.depthBits.count == 8)
    #expect(record.depthBits[1] == Float16(1).bitPattern)  // source (0, 0)
    #expect(record.depthBits[6] == Float16(8).bitPattern)  // source (3, 1)
    let conf = try #require(record.confidence)
    #expect(conf.count == 8)
    #expect(conf[1] == 0)  // source index 0
    #expect(conf[6] == 1)  // source index 7
    // Intrinsics scaled by 1/2 to the depth size (5, 6, 2, 1), then rotated: (fy, fx, h - cy, cx).
    #expect(record.fx == 6)
    #expect(record.fy == 5)
    #expect(record.cx == 1)
    #expect(record.cy == 2)
  }

  @Test func depthRecordRejectsOtherPixelFormats() throws {
    let wrong = try makePixelBuffer(width: 4, height: 2, format: kCVPixelFormatType_OneComponent8)
    let map = ARKitDepthMap(
      depthMap: wrong, confidenceMap: nil, fx: 1, fy: 1, cx: 1, cy: 1, imageW: 8, imageH: 4)
    #expect(DepthMapRotation.uprightRecord(arkit: map, t: 0, videoT: 0, orientation: .landscapeLeft) == nil)
  }

  // MARK: - sample buffer

  @Test func sampleBufferCarriesTimeIntrinsicsAndExposure() throws {
    let image = try makePixelBuffer(
      width: 16, height: 8, format: kCVPixelFormatType_420YpCbCr8BiPlanarFullRange)
    let k = simd_float3x3(columns: (
      SIMD3<Float>(1500, 0, 0), SIMD3<Float>(0, 1490, 0), SIMD3<Float>(8, 4, 1)
    ))
    let buffer = try #require(
      ARKitSampleBuffer.make(pixelBuffer: image, hostTime: 123.456, intrinsics: k, exposureDuration: 0.01))

    #expect(abs(CMSampleBufferGetPresentationTimeStamp(buffer).seconds - 123.456) < 1e-6)
    #expect(CMSampleBufferGetImageBuffer(buffer) != nil)
    let raw = try #require(SampleBufferMetadata.rawIntrinsics(buffer))
    #expect(raw.fx == 1500)
    #expect(raw.fy == 1490)
    #expect(raw.cx == 8)
    #expect(raw.cy == 4)
    let exposure = SampleBufferMetadata.exposure(buffer)
    #expect(exposure.exposureS == 0.01)
    #expect(exposure.iso == nil)
  }
}
