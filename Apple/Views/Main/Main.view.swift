//
//  ContentView.swift
//  HackEye
//
//  Created by Bruno Pinto on 23/02/2026.
//

import SwiftUI

struct MainView: View {
  @StateObject var viewModel = MainViewModel()
  @State private var needsReload = false

  var body: some View {
    Group() {
      if viewModel.cameras.isEmpty {
        VStack {
          CaptureFeedSettingsView()
          Spacer()
          ProgressView()
            .progressViewStyle(.circular)
            .scaleEffect(5)
          Text("Finding cameras")
          Spacer()
        }
      } else {
        NavigationStack {
          VStack {
            CaptureFeedSettingsView()
            ForEach(viewModel.cameras) { camera in
              NavigationLink {
                CameraView(
                  viewModel: CameraViewModel(
                    camera: camera
                  )
                )
                .onDisappear {
                  if camera.isRegistration {
                    needsReload = true
                  }
                }
              } label: {
                HStack(alignment: .center, spacing: 2) {
                  Text(camera.name).font(.title)
                  if !camera.zoom.isEmpty {
                    Text(camera.zoom).font(.callout)
                  }
                }
                .padding(.vertical, 20)
                .frame(maxWidth: .infinity, alignment: .center)
              }
              .buttonStyle(.bordered)
              .background(Color(.darkGray).opacity(0.2))
              .clipShape(RoundedRectangle(cornerRadius: 20, style: .continuous))
              .foregroundStyle(.primary)
            }
          }
          .frame(maxHeight: .infinity, alignment: .top)
          .onChange(of: needsReload) {
            guard needsReload else { return }
            needsReload = false
            Task {
              await viewModel.reload()
            }
          }
        }
      }
    }
    .task {
      await viewModel.load()
    }
  }
}

/// The Capture feed switch and, when it is on, where the camera is worn and the wearer's height.
/// Saved in UserDefaults with the keys of `CaptureSettings.Key`.
private struct CaptureFeedSettingsView: View {
  @AppStorage(CaptureSettings.Key.enabled) private var enabled = false
  @AppStorage(CaptureSettings.Key.location) private var location = MountLocation.chest.rawValue
  @AppStorage(CaptureSettings.Key.side) private var side = MountSide.center.rawValue
  /// Metres; 0 means not set.
  @AppStorage(CaptureSettings.Key.userHeightM) private var userHeightM = 0.0
  @AppStorage(CaptureSettings.Key.arkit) private var arkit = false
  /// HKA26.2: the Lab default run live, audio only (on by default).
  @AppStorage(LiveSettings.key) private var liveGuidance = true

  /// Height the stepper starts from when no height is set yet.
  private let defaultStartHeightM = 1.70

  var body: some View {
    VStack(alignment: .leading, spacing: 12) {
      Toggle("Capture feed", isOn: $enabled)
        .accessibilityHint("Records the camera feed for the HackEye Lab when a camera starts")
        .onChange(of: enabled) { _, isOn in
          if isOn {
            LocationRecorder.requestAuthorizationIfNeeded()
          }
        }

      if enabled {
        Toggle("ARKit", isOn: $arkit)
          .accessibilityLabel("ARKit recording")
          .accessibilityHint(
            "Records through ARKit with world tracking, depth and planes instead of the plain camera. Applies to the Wide camera."
          )
      }

      Toggle("Live guidance", isOn: $liveGuidance)
        .accessibilityHint("Speaks and beeps about obstacles ahead while a camera runs")
        .onChange(of: liveGuidance) { _, isOn in
          if isOn {
            LocationRecorder.requestAuthorizationIfNeeded()
          }
        }

      if enabled || liveGuidance {

        Picker("Location", selection: $location) {
          ForEach(MountLocation.allCases, id: \.rawValue) { option in
            Text(locationLabel(option)).tag(option.rawValue)
          }
        }
        .pickerStyle(.segmented)

        Picker("Side", selection: $side) {
          ForEach(MountSide.allCases, id: \.rawValue) { option in
            Text(sideLabel(option)).tag(option.rawValue)
          }
        }
        .pickerStyle(.segmented)

        HStack {
          Stepper(value: heightBinding, in: 1.00...2.30, step: 0.01) {
            if userHeightM > 0 {
              Text("Height \(userHeightM.formatted(.number.precision(.fractionLength(2)))) m")
            } else {
              Text("Height not set")
            }
          }
          if userHeightM > 0 {
            Button("Clear") {
              userHeightM = 0
            }
            .accessibilityHint("Removes the height")
          }
        }
      }
    }
    .padding()
    .background(Color(.darkGray).opacity(0.2))
    .clipShape(RoundedRectangle(cornerRadius: 20, style: .continuous))
    .padding(.horizontal)
  }

  /// Reads 1.70 while no height is set, so the first step starts from there.
  private var heightBinding: Binding<Double> {
    Binding(
      get: { userHeightM > 0 ? userHeightM : defaultStartHeightM },
      set: { userHeightM = $0 }
    )
  }

  private func locationLabel(_ location: MountLocation) -> LocalizedStringKey {
    switch location {
      case .chest: "Chest"
      case .head: "Head"
      case .hand: "Hand"
    }
  }

  private func sideLabel(_ side: MountSide) -> LocalizedStringKey {
    switch side {
      case .left: "Left"
      case .center: "Center"
      case .right: "Right"
    }
  }
}

#Preview {
  MainView()
}
