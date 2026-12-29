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
    TabView {
      Tab("Cameras", systemImage: "camera") {
        camerasTab
      }
      Tab("Settings", systemImage: "gearshape") {
        SettingsView()
      }
    }
    .task {
      await viewModel.load()
    }
  }

  /// The Capture feed switch and the camera list.
  private var camerasTab: some View {
    Group {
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
  }
}

/// The Capture feed switch (recording on or off; Live guidance always runs). Saved in UserDefaults with the
/// key of `CaptureSettings.Key`.
private struct CaptureFeedSettingsView: View {
  @AppStorage(CaptureSettings.Key.enabled) private var enabled = false

  var body: some View {
    VStack(alignment: .leading, spacing: 12) {
      Toggle("Capture feed", isOn: $enabled)
        .accessibilityHint("Records the camera feed for the HackEye Lab when a camera starts. Live guidance always runs.")
    }
    .padding()
    .background(Color(.darkGray).opacity(0.2))
    .clipShape(RoundedRectangle(cornerRadius: 20, style: .continuous))
    .padding(.horizontal)
  }
}

/// Where the camera is worn, the wearer's height and the app version. The keys, defaults, ranges and labels are
/// those of the former Capture feed settings; opening a camera reads `CaptureSettings.current()` as before.
private struct SettingsView: View {
  @AppStorage(CaptureSettings.Key.location) private var location = MountLocation.chest.rawValue
  @AppStorage(CaptureSettings.Key.side) private var side = MountSide.center.rawValue
  /// Metres; 0 means not set.
  @AppStorage(CaptureSettings.Key.userHeightM) private var userHeightM = 0.0

  /// Height the stepper starts from when no height is set yet.
  private let defaultStartHeightM = 1.70
  private let version = AppVersionInfo.current()

  var body: some View {
    VStack(alignment: .leading, spacing: 12) {
      Picker("Location", selection: $location) {
        ForEach(MountLocation.allCases, id: \.rawValue) { option in
          Text(locationLabel(option)).tag(option.rawValue)
        }
      }
      .pickerStyle(.segmented)
      .accessibilityIdentifier("settings.location")

      Picker("Side", selection: $side) {
        ForEach(MountSide.allCases, id: \.rawValue) { option in
          Text(sideLabel(option)).tag(option.rawValue)
        }
      }
      .pickerStyle(.segmented)
      .accessibilityIdentifier("settings.side")

      HStack {
        Stepper(value: heightBinding, in: 1.00...2.30, step: 0.01) {
          if userHeightM > 0 {
            Text("Height \(userHeightM.formatted(.number.precision(.fractionLength(2)))) m")
          } else {
            Text("Height not set")
          }
        }
        .accessibilityIdentifier("settings.height")
        if userHeightM > 0 {
          Button("Clear") {
            userHeightM = 0
          }
          .accessibilityHint("Removes the height")
        }
      }

      Spacer()

      // One element for VoiceOver: "App version 26.3, build 1, Lab v26.5.22".
      VStack(alignment: .leading, spacing: 2) {
        Text(version.versionLine)
        Text(version.labLine)
      }
      .font(.footnote)
      .foregroundStyle(.secondary)
      .accessibilityElement(children: .ignore)
      .accessibilityLabel(version.spokenLabel)
      .accessibilityIdentifier("settings.version")
    }
    .padding()
    .frame(maxHeight: .infinity, alignment: .top)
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
