//
//  ProcessResources.swift
//  HackEye
//
//  HKA26.3 A0.7: what the app can read about its own cost: the memory footprint jetsam uses, the memory still
//  available, the CPU time of the calling thread and of every thread of the process.
//

import Darwin
import Foundation
import os

public nonisolated enum ProcessResources {
  /// `task_vm_info.phys_footprint` in bytes: the figure jetsam uses. 0 when the call fails.
  public static func footprintBytes() -> UInt64 {
    var info = task_vm_info_data_t()
    var count = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.size / MemoryLayout<integer_t>.size)
    let kr = withUnsafeMutablePointer(to: &info) {
      $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) {
        task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), $0, &count)
      }
    }
    return kr == KERN_SUCCESS ? info.phys_footprint : 0
  }

  public static func footprintMB() -> Double { Double(footprintBytes()) / 1_048_576 }

  /// `os_proc_available_memory()` in MB: what the app may still allocate before jetsam.
  public static func availableMB() -> Double { Double(os_proc_available_memory()) / 1_048_576 }

  /// CPU time used so far by the calling thread, in milliseconds (`CLOCK_THREAD_CPUTIME_ID`).
  public static func threadCPUMs() -> Double {
    Double(clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID)) / 1_000_000
  }

  /// Monotonic seconds (`CLOCK_UPTIME_RAW`), the wall clock of the CPU percentages.
  public static func uptimeSeconds() -> Double {
    Double(clock_gettime_nsec_np(CLOCK_UPTIME_RAW)) / 1_000_000_000
  }

  /// The CPU seconds the process has used up to `wall`, in total and for the threads the app names itself.
  public struct CPUSnapshot: Sendable {
    public var wall: Double
    /// user + system time of every live thread plus the totals of the threads that ended (`TASK_BASIC_INFO`).
    public var totalSeconds: Double
    /// The live threads whose name starts with the prefix, summed by name.
    public var named: [String: Double]
  }

  private static func seconds(_ t: time_value_t) -> Double {
    Double(t.seconds) + Double(t.microseconds) / 1_000_000
  }

  /// Walks `task_threads()` and reads `THREAD_BASIC_INFO` of each, adds `TASK_BASIC_INFO` (the threads
  /// that already ended), and frees the thread list and the ports.
  /// `namePrefix`: a thread counts as named only when the app gave it a name with this prefix
  /// (`Thread.name` / `pthread_setname_np`).
  public static func cpuSnapshot(namePrefix: String = "hackeye.") -> CPUSnapshot {
    var total = 0.0
    var named: [String: Double] = [:]
    var list: thread_act_array_t?
    var count: mach_msg_type_number_t = 0
    if task_threads(mach_task_self_, &list, &count) == KERN_SUCCESS, let list {
      for i in 0..<Int(count) {
        let port = list[i]
        var info = thread_basic_info_data_t()
        var infoCount = mach_msg_type_number_t(MemoryLayout<thread_basic_info_data_t>.size / MemoryLayout<integer_t>.size)
        let kr = withUnsafeMutablePointer(to: &info) {
          $0.withMemoryRebound(to: integer_t.self, capacity: Int(infoCount)) {
            thread_info(port, thread_flavor_t(THREAD_BASIC_INFO), $0, &infoCount)
          }
        }
        if kr == KERN_SUCCESS {
          let s = seconds(info.user_time) + seconds(info.system_time)
          total += s
          if let name = threadName(port), name.hasPrefix(namePrefix) { named[name, default: 0] += s }
        }
        mach_port_deallocate(mach_task_self_, port)
      }
      vm_deallocate(
        mach_task_self_, vm_address_t(UInt(bitPattern: list)),
        vm_size_t(count) * vm_size_t(MemoryLayout<thread_act_t>.stride))
    }
    // The threads that ended: `task_basic_info.user_time` / `system_time` are the totals of terminated threads.
    // (`TASK_THREAD_TIMES_INFO`, which the plan named, is the total of the *live* threads, so adding it to the
    // thread walk would count every live thread twice.)
    var dead = task_basic_info_data_t()
    var deadCount = mach_msg_type_number_t(MemoryLayout<task_basic_info_data_t>.size / MemoryLayout<integer_t>.size)
    let kr = withUnsafeMutablePointer(to: &dead) {
      $0.withMemoryRebound(to: integer_t.self, capacity: Int(deadCount)) {
        task_info(mach_task_self_, task_flavor_t(TASK_BASIC_INFO), $0, &deadCount)
      }
    }
    if kr == KERN_SUCCESS { total += seconds(dead.user_time) + seconds(dead.system_time) }
    return CPUSnapshot(wall: uptimeSeconds(), totalSeconds: total, named: named)
  }

  private static func threadName(_ port: thread_act_t) -> String? {
    guard let pt = pthread_from_mach_thread_np(port) else { return nil }
    var buffer = [CChar](repeating: 0, count: 64)
    guard pthread_getname_np(pt, &buffer, buffer.count) == 0, buffer[0] != 0 else { return nil }
    return String(cString: buffer)
  }

  /// CPU percentages between two snapshots, 100 = every core busy the whole time. Named threads are keyed by
  /// name; `other` is the rest of the process. A named thread that ended in between counts in `other`.
  public static func cpuPercent(from a: CPUSnapshot, to b: CPUSnapshot, cores: Int = ProcessInfo.processInfo.activeProcessorCount)
    -> (total: Double, named: [String: Double])
  {
    let dt = b.wall - a.wall
    guard dt > 0, cores > 0 else { return (0, ["other": 0]) }
    let scale = 100.0 / (dt * Double(cores))
    let total = max(0, b.totalSeconds - a.totalSeconds) * scale
    var named: [String: Double] = [:]
    var namedSum = 0.0
    for (name, s) in b.named {
      let pct = max(0, s - (a.named[name] ?? 0)) * scale
      named[name] = pct
      namedSum += pct
    }
    named["other"] = max(0, total - namedSum)
    return (total, named)
  }
}
