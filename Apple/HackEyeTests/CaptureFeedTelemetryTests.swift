//
//  CaptureFeedTelemetryTests.swift
//  HackEyeTests
//
//  `TelemetryWriter` and the telemetry records (Lab spec 4): line order, keys and optional fields.
//

import Foundation
import Testing
@testable import HackEye

@Suite("Capture feed telemetry JSONL")
struct CaptureFeedTelemetryTests {

  // MARK: - Helpers

  private func makeTempURL() -> URL {
    FileManager.default.temporaryDirectory
      .appendingPathComponent("telemetry-\(UUID().uuidString).telemetry.jsonl")
  }

  /// Runs `body` on a new writer over a temp file, then parses every line of the file as a JSON object.
  private func writeAndRead(
    _ body: (TelemetryWriter) -> Void
  ) throws -> [[String: Any]] {
    let url = makeTempURL()
    defer { try? FileManager.default.removeItem(at: url) }
    let writer = try TelemetryWriter(url: url)
    body(writer)
    let text = try String(contentsOf: url, encoding: .utf8)
    return try text.split(separator: "\n", omittingEmptySubsequences: true).map { line in
      let object = try JSONSerialization.jsonObject(with: Data(line.utf8))
      return try #require(object as? [String: Any])
    }
  }

  private func makeHeader() -> TelemetryHeader {
    TelemetryHeader(
      name: "Chest-center-iphone-0001",
      device: .init(model: "iPhone13,4", marketing: "iPhone 12 Pro Max", os: "iOS 27.2.1", app: "HackEye 26.1 (1)"),
      start: .init(hostT: 123456.789, utc: "2026-11-30T10:15:00.123Z"),
      clocks: .init(videoPts: "host", motion: "host", depth: nil, checkedOnDevice: true),
      mount: .init(location: "chest", side: "center", userHeightM: 1.78, notes: ""),
      camera: .init(
        deviceType: "builtInWideAngleCamera", position: "back", uniqueID: "test-camera",
        formatW: 1920, formatH: 1080, fieldOfViewDeg: 69.4, geometricDistortionCorrection: true,
        stabilization: "off", zoom: 1.0, hdr: false, colorSpace: "sRGB",
        intrinsicsDelivery: true, lensCalibration: nil
      ),
      video: .init(
        file: "Chest-center-iphone-0001.mov", codec: "hvc1", w: 1080, h: 1920, fps: 30,
        orientation: .portrait, rotationAppliedDeg: 90, firstFrameHostT: 123456.801
      ),
      motion: .init(rateHz: 100, referenceFrame: "xMagneticNorthZVertical"),
      location: .init(),
      lidar: .init(enabled: false, file: nil)
    )
  }

  private func makeIMU(mag: [Double]? = nil) -> TelemetryIMU {
    TelemetryIMU(
      t: 123456.81, acc: [0.01, -0.98, 0.12], grav: [0.0, -0.99, 0.1],
      gyro: [0.02, -0.01, 0.30], q: [0.71, 0.0, 0.0, 0.70], mag: mag, headingDeg: nil
    )
  }

  private func makeGPS() -> TelemetryGPS {
    TelemetryGPS(
      t: 123457.02, utc: "2026-11-30T10:15:01.000Z", lat: 38.7071, lon: -9.1355,
      alt: 31.2, altEllipsoidal: 84.0, hAcc: 4.1, vAcc: 3.0, speed: 1.32, speedAcc: 0.4,
      course: 271.0, courseAcc: 12.0
    )
  }

  private func makeEnd() -> TelemetryEnd {
    TelemetryEnd(t: 124050.3, frames: 1, drops: 0, imu: 1, gps: 1, lidarFrames: 0)
  }

  // MARK: - Line order

  @Test func linesHeldBeforeHeaderFollowItInOrder() throws {
    let lines = try writeAndRead { writer in
      writer.append(makeIMU())
      writer.append(makeGPS())
      writer.writeHeader(makeHeader())
      writer.append(TelemetryFrame(i: 0, t: 123456.801, exposureS: nil, iso: nil, lensPos: nil, K: nil))
      writer.finish(makeEnd())
    }

    #expect(lines.count == 5)
    #expect(lines.map { $0["type"] as? String } == ["header", "imu", "gps", "frame", "end"])
    #expect(lines.allSatisfy { $0["type"] != nil })
  }

  @Test func headerIsFirstLineWithSpecIdentifier() throws {
    let lines = try writeAndRead { writer in
      writer.writeHeader(makeHeader())
      writer.finish(makeEnd())
    }

    #expect(lines.first?["type"] as? String == "header")
    #expect(lines.first?["spec"] as? String == "hackeye-iphone-recording/1")
    #expect(lines.first?["name"] as? String == "Chest-center-iphone-0001")
    #expect(lines.last?["type"] as? String == "end")
  }

  @Test func finishWithoutHeaderStillWritesHeldLines() throws {
    let url = makeTempURL()
    defer { try? FileManager.default.removeItem(at: url) }
    let writer = try TelemetryWriter(url: url)
    writer.append(makeIMU())
    writer.append(makeGPS())
    writer.finish(makeEnd())
    #expect(writer.isHeaderWritten == false)

    let text = try String(contentsOf: url, encoding: .utf8)
    let lines = try text.split(separator: "\n").map { line in
      try #require(try JSONSerialization.jsonObject(with: Data(line.utf8)) as? [String: Any])
    }
    #expect(lines.map { $0["type"] as? String } == ["imu", "gps", "end"])
    #expect(lines.allSatisfy { $0["spec"] == nil })
  }

  // MARK: - Frame

  @Test func frameWithoutIntrinsicsHasNoKey() throws {
    let lines = try writeAndRead { writer in
      writer.writeHeader(makeHeader())
      writer.append(TelemetryFrame(i: 7, t: 1.5, exposureS: 0.004, iso: 64, lensPos: 0.8, K: nil))
      writer.finish(makeEnd())
    }

    let frame = try #require(lines.first { $0["type"] as? String == "frame" })
    #expect(frame["K"] == nil)
    #expect(frame["i"] as? Int == 7)
    #expect(frame["t"] as? Double == 1.5)
  }

  @Test func frameWithIntrinsicsHasFourNumbers() throws {
    let k: [Double] = [1503.2, 1503.2, 539.6, 959.1]
    let lines = try writeAndRead { writer in
      writer.writeHeader(makeHeader())
      writer.append(TelemetryFrame(i: 0, t: 1.0, exposureS: nil, iso: nil, lensPos: nil, K: k))
      writer.finish(makeEnd())
    }

    let frame = try #require(lines.first { $0["type"] as? String == "frame" })
    let values = try #require(frame["K"] as? [NSNumber])
    #expect(values.count == 4)
    #expect(values.map(\.doubleValue) == k)
  }

  // MARK: - IMU

  @Test func imuHasVectorKeysAndNoMagWhenNil() throws {
    let lines = try writeAndRead { writer in
      writer.writeHeader(makeHeader())
      writer.append(makeIMU(mag: nil))
      writer.finish(makeEnd())
    }

    let imu = try #require(lines.first { $0["type"] as? String == "imu" })
    #expect(imu["acc"] != nil)
    #expect(imu["grav"] != nil)
    #expect(imu["gyro"] != nil)
    #expect(imu["q"] != nil)
    #expect(imu["mag"] == nil)
  }

  @Test func imuWritesMagWhenPresent() throws {
    let lines = try writeAndRead { writer in
      writer.writeHeader(makeHeader())
      writer.append(makeIMU(mag: [12.0, -30.1, -40.2]))
      writer.finish(makeEnd())
    }

    let imu = try #require(lines.first { $0["type"] as? String == "imu" })
    let mag = try #require(imu["mag"] as? [NSNumber])
    #expect(mag.map(\.doubleValue) == [12.0, -30.1, -40.2])
  }

  // MARK: - Finish

  @Test func finishWritesEndAsLastLine() throws {
    let lines = try writeAndRead { writer in
      writer.writeHeader(makeHeader())
      writer.append(makeIMU())
      writer.finish(makeEnd())
    }

    let end = try #require(lines.last)
    #expect(end["type"] as? String == "end")
    #expect(end["frames"] as? Int == 1)
    #expect(end["imu"] as? Int == 1)
  }
}
