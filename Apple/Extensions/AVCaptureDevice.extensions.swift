//
//  AVCaptureDevice.extensions.swift
//  HackEye
//
//  Created by Bruno Pinto on 27/02/2026.
//

import AVFoundation

public extension AVCaptureDevice.DeviceType {
  var humanReadable: String {
    switch self {
      case .builtInWideAngleCamera:
        return "Wide Angle".localizedCapitalized
      case .builtInTelephotoCamera:
        return "Telephoto".localizedCapitalized
      case .builtInUltraWideCamera:
        return "Ultra Wide".localizedCapitalized
      default:
        return "Unknown".localizedCapitalized
    }
  }
  
  var zoom: String {
    switch self {
      case .builtInWideAngleCamera:
        return "(1x)"
      case .builtInTelephotoCamera:
        return "(2.5x)"
      case .builtInUltraWideCamera:
        return "(0.5x)"
      default:
        return "?x"
    }
  }
}

public extension AVCaptureDevice.DeviceType {
  /// The device type's name without the framework prefix, as written in recording headers.
  nonisolated var captureName: String {
    switch self {
      case .builtInWideAngleCamera:
        return "builtInWideAngleCamera"
      case .builtInUltraWideCamera:
        return "builtInUltraWideCamera"
      case .builtInTelephotoCamera:
        return "builtInTelephotoCamera"
      case .builtInLiDARDepthCamera:
        return "builtInLiDARDepthCamera"
      default:
        return rawValue
    }
  }
}

public extension AVCaptureColorSpace {
  nonisolated var captureName: String {
    switch self {
      case .sRGB: return "sRGB"
      case .P3_D65: return "P3_D65"
      case .HLG_BT2020: return "HLG_BT2020"
      case .appleLog: return "appleLog"
      default: return "other"
    }
  }
}

public extension AVCaptureDevice.Format {
  nonisolated var videoDimensions: CMVideoDimensions {
    CMVideoFormatDescriptionGetDimensions(formatDescription)
  }

  nonisolated var pixelArea: Int {
    Int(videoDimensions.width) * Int(videoDimensions.height)
  }

  nonisolated var is16x9: Bool {
    let d = videoDimensions
    return Int(d.width) * 9 == Int(d.height) * 16
  }

  nonisolated var isFullRange420: Bool {
    CMFormatDescriptionGetMediaSubType(formatDescription) == kCVPixelFormatType_420YpCbCr8BiPlanarFullRange
  }

  nonisolated func supports(fps: Double) -> Bool {
    videoSupportedFrameRateRanges.contains { $0.minFrameRate <= fps && fps <= $0.maxFrameRate }
  }

  /// The media subtype as four characters, for example `420f` or `fdep`.
  nonisolated var subtypeName: String {
    let code = CMFormatDescriptionGetMediaSubType(formatDescription)
    let bytes = [24, 16, 8, 0].map { UInt8((code >> UInt32($0)) & 0xFF) }
    return String(bytes: bytes, encoding: .ascii) ?? String(code)
  }
}

/// Capture format selection (Lab spec section 2 and 5)
public extension AVCaptureDevice {
  /// The format to record with. LiDAR device: only formats that support depth. Otherwise skips formats that
  /// cannot do sRGB (HDR only). Largest 16:9 first, else the largest; full range 420f wins a tie.
  nonisolated func recordingFormat(lidar: Bool, fps: Double) -> AVCaptureDevice.Format? {
    var candidates = formats.filter { $0.supports(fps: fps) }
    if lidar {
      candidates = candidates.filter { !$0.supportedDepthDataFormats.isEmpty }
    } else {
      let sdr = candidates.filter { $0.supportedColorSpaces.contains(.sRGB) }
      if !sdr.isEmpty { candidates = sdr }
    }
    let wide = candidates.filter { $0.is16x9 }
    let pool = wide.isEmpty ? candidates : wide
    return pool.max { a, b in
      (a.pixelArea, a.isFullRange420 ? 1 : 0) < (b.pixelArea, b.isFullRange420 ? 1 : 0)
    }
  }

  /// The largest Float16 (metres) depth format of the active format, preferring one that runs at `fps`.
  nonisolated func recordingDepthFormat(fps: Double) -> AVCaptureDevice.Format? {
    let float16 = activeFormat.supportedDepthDataFormats.filter {
      CMFormatDescriptionGetMediaSubType($0.formatDescription) == kCVPixelFormatType_DepthFloat16
    }
    let atRate = float16.filter { $0.supports(fps: fps) }
    return (atRate.isEmpty ? float16 : atRate).max { $0.pixelArea < $1.pixelArea }
  }

  /// Locks the capture configuration for recording: format, fixed frame rate, zoom 1.0, focus, HDR off, sRGB.
  /// Returns false when the device could not be locked.
  @discardableResult
  nonisolated func configureForRecording(lidar: Bool, fps: Double = 30) -> Bool {
    do {
      try lockForConfiguration()
    } catch {
      print("[Camera] lockForConfiguration failed: \(error)")
      return false
    }
    defer { unlockForConfiguration() }

    if let format = recordingFormat(lidar: lidar, fps: fps) {
      activeFormat = format
    }
    if lidar, let depth = recordingDepthFormat(fps: fps) {
      activeDepthDataFormat = depth
    }
    let duration = CMTime(value: 1, timescale: Int32(fps.rounded()))
    activeVideoMinFrameDuration = duration
    activeVideoMaxFrameDuration = duration

    videoZoomFactor = 1.0
    if isFocusModeSupported(.continuousAutoFocus) {
      focusMode = .continuousAutoFocus
    }
    if isAutoFocusRangeRestrictionSupported {
      autoFocusRangeRestriction = .far
    }
    if activeFormat.isVideoHDRSupported {
      automaticallyAdjustsVideoHDREnabled = false
      isVideoHDREnabled = false
    }
    if activeFormat.supportedColorSpaces.contains(.sRGB) {
      activeColorSpace = .sRGB
    }
    return true
  }

  /// One `LIDARFORMATS|` line per format that supports depth (video size, pixel format, fps, depth formats).
  nonisolated func lidarFormatsReport() -> [String] {
    formats.filter { !$0.supportedDepthDataFormats.isEmpty }.map { format in
      let d = format.videoDimensions
      let fps = format.videoSupportedFrameRateRanges
        .map { "\($0.minFrameRate)-\($0.maxFrameRate)" }.joined(separator: "/")
      let depth = format.supportedDepthDataFormats.map {
        "\($0.videoDimensions.width)x\($0.videoDimensions.height):\($0.subtypeName)"
      }.joined(separator: ",")
      return "LIDARFORMATS|video=\(d.width)x\(d.height)|pixel=\(format.subtypeName)|fps=\(fps)|depth=\(depth)"
    }
  }
}
