//
//  Camera.controller.iphone.swift
//  HackEye
//
//  Created by Bruno Pinto on 24/02/2026.
//

import AVFoundation

public actor CameraControllerIphone: CameraController {
  public private(set) var cameras: [any Camera] = []
  
  public init() async {
    let devices = allLocalVideoCameras()
    let lidar = lidarCamera()
    if let lidar {
      // The Lab wants this list (spec section 5).
      lidar.lidarFormatsReport().forEach { print($0) }
    }
    for device in devices {
      // Only the Wide entry can record with LiDAR (the LiDAR device pairs the wide camera with the sensor).
      let isWide = device.deviceType == .builtInWideAngleCamera
      cameras.append(await CameraIphone(device: device, lidarDevice: isWide ? lidar : nil))
    }
  }

  private func lidarCamera() -> AVCaptureDevice? {
    AVCaptureDevice.default(.builtInLiDARDepthCamera, for: .video, position: .back)
  }
  
  private func allLocalVideoCameras() -> [AVCaptureDevice] {
    let types: [AVCaptureDevice.DeviceType] = [
      .builtInWideAngleCamera,
      .builtInUltraWideCamera,
      .builtInTelephotoCamera
    ]
    
    let discovery = AVCaptureDevice.DiscoverySession(
      deviceTypes: types,
      mediaType: .video,
      position: .back
    )
    
    return discovery.devices
  }
}
