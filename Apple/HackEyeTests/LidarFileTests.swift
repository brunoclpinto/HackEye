//
//  LidarFileTests.swift
//  HackEyeTests
//
//  `LidarFileWriter` byte layout (Lab spec section 5): header, records, confidence, and the writer's state.
//

import Foundation
import Testing
@testable import HackEye

@Suite("LiDAR .lidar.bin format")
struct LidarFileTests {

  // MARK: - Little-endian readers

  private func u16(_ b: [UInt8], _ o: Int) -> UInt16 {
    UInt16(b[o]) | (UInt16(b[o + 1]) << 8)
  }

  private func u32(_ b: [UInt8], _ o: Int) -> UInt32 {
    (0..<4).reduce(UInt32(0)) { $0 | (UInt32(b[o + $1]) << (8 * $1)) }
  }

  private func u64(_ b: [UInt8], _ o: Int) -> UInt64 {
    (0..<8).reduce(UInt64(0)) { $0 | (UInt64(b[o + $1]) << (8 * $1)) }
  }

  private func f32(_ b: [UInt8], _ o: Int) -> Float {
    Float(bitPattern: u32(b, o))
  }

  private func f64(_ b: [UInt8], _ o: Int) -> Double {
    Double(bitPattern: u64(b, o))
  }

  // MARK: - Fixtures

  private func makeHeader() -> LidarFileHeader {
    LidarFileHeader(
      name: "Chest-center-iphone-0001", depthW: 3, depthH: 2,
      orientation: .portrait, rotationAppliedDeg: 90
    )
  }

  /// A 3x2 record with no confidence: 56 bytes.
  private func makeRecord(confidence: [UInt8]? = nil) -> LidarRecord {
    LidarRecord(
      t: 1234.5678, videoT: .nan, w: 3, h: 2,
      fx: 1500, fy: 1501, cx: 960, cy: 540,
      depthBits: [1, 2, 3, 4, 5, 6], confidence: confidence
    )
  }

  private func makeTempURL() -> URL {
    FileManager.default.temporaryDirectory
      .appendingPathComponent("lidar-\(UUID().uuidString).lidar.bin")
  }

  // MARK: - File header

  @Test func headerStartsWithMagicAndLengthOfJSON() throws {
    let b = [UInt8](try LidarFileWriter.encodeHeader(makeHeader()))

    #expect(String(decoding: b[0..<8], as: UTF8.self) == "HELIDAR1")
    let n = Int(u32(b, 8))
    #expect(b.count == 12 + n)

    let json = try #require(JSONSerialization.jsonObject(with: Data(b[12...])) as? [String: Any])
    #expect(json["spec"] as? String == "hackeye-iphone-lidar/1")
    #expect(json["units"] as? String == "m")
    #expect((json["filtered"] as? Bool) == false)
    #expect(json["depthW"] as? Int == 3)
    #expect(json["depthH"] as? Int == 2)
    #expect(json["orientation"] as? String == "portrait")
    #expect(json["rotationAppliedDeg"] as? Int == 90)
  }

  // MARK: - Records

  @Test func recordWithoutConfidenceIs56Bytes() {
    let b = [UInt8](LidarFileWriter.encodeRecord(makeRecord()))

    #expect(b.count == 4 + 8 + 8 + 2 + 2 + 16 + 4 + 3 * 2 * 2)
    #expect(b.count == 56)
    #expect(String(decoding: b[0..<4], as: UTF8.self) == "DFRM")
  }

  @Test func recordFieldsReadBackAsWritten() {
    let b = [UInt8](LidarFileWriter.encodeRecord(makeRecord()))

    #expect(f64(b, 4) == 1234.5678)
    #expect(f64(b, 12).isNaN)
    #expect(u16(b, 20) == 3)
    #expect(u16(b, 22) == 2)
    #expect(f32(b, 24) == 1500)
    #expect(f32(b, 28) == 1501)
    #expect(f32(b, 32) == 960)
    #expect(f32(b, 36) == 540)
    #expect(b[40] == 0)
    #expect(b[41] == 0 && b[42] == 0 && b[43] == 0)
  }

  @Test func depthValuesAreRowMajorFloat16Bits() {
    let b = [UInt8](LidarFileWriter.encodeRecord(makeRecord()))

    for i in 0..<6 {
      #expect(u16(b, 44 + 2 * i) == UInt16(i + 1))
    }
  }

  @Test func finiteVideoTimeIsWritten() {
    var record = makeRecord()
    record.videoT = 99.25
    let b = [UInt8](LidarFileWriter.encodeRecord(record))

    #expect(f64(b, 12) == 99.25)
    #expect(!f64(b, 12).isNaN)
  }

  @Test func confidenceAddsOneBytePerPixel() {
    let confidence: [UInt8] = [0, 1, 2, 0, 1, 2]
    let b = [UInt8](LidarFileWriter.encodeRecord(makeRecord(confidence: confidence)))

    #expect(b.count == 56 + 6)
    #expect(b[40] == 1)
    #expect(Array(b[56..<62]) == confidence)
  }

  @Test func confidenceOfWrongCountIsDropped() {
    let b = [UInt8](LidarFileWriter.encodeRecord(makeRecord(confidence: [0, 1, 2])))

    #expect(b.count == 56)
    #expect(b[40] == 0)
  }

  // MARK: - Writer

  @Test func writerCountsRecordsAndRejectsAppendBeforeHeader() throws {
    let url = makeTempURL()
    defer { try? FileManager.default.removeItem(at: url) }
    let writer = try LidarFileWriter(url: url)

    #expect(throws: (any Error).self) {
      try writer.append(makeRecord())
    }
    #expect(writer.recordCount == 0)

    try writer.writeHeader(makeHeader())
    try writer.append(makeRecord())
    try writer.append(makeRecord())
    #expect(writer.recordCount == 2)
    writer.finish()

    let headerSize = try LidarFileWriter.encodeHeader(makeHeader()).count
    let fileSize = try Data(contentsOf: url).count
    #expect(fileSize == headerSize + 2 * 56)
  }
}
