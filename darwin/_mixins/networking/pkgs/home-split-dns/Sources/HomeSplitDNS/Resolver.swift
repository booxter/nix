import Foundation

public protocol ServiceProbing: AnyObject {
  func check(completion: @escaping (Bool) -> Void)
  func cancel()
}

public struct HostsFile {
  private let url: URL
  private let begin = "# BEGIN home-split-dns"
  private let end = "# END home-split-dns"

  public init(url: URL) {
    self.url = url
  }

  private func unmanagedContents(_ contents: String) throws -> String {
    let lines = contents.components(separatedBy: "\n")
    let markers = lines.indices.filter {
      let line = lines[$0].trimmingCharacters(in: .whitespaces)
      return line.hasPrefix(begin) || line.hasPrefix(end)
    }
    guard !markers.isEmpty else {
      return contents
    }
    guard markers.count == 2, lines[markers[0]] == begin, lines[markers[1]] == end else {
      throw HostsError.invalidMarkers
    }
    return (lines[..<markers[0]] + lines[(markers[1] + 1)...]).joined(separator: "\n")
  }

  public func update(_ services: [Service]) throws -> Bool {
    let manager = FileManager.default
    let attributes = try manager.attributesOfItem(atPath: url.path)
    guard attributes[.type] as? FileAttributeType == .typeRegular else {
      throw HostsError.notRegularFile
    }
    let original = try String(contentsOf: url, encoding: .utf8)
    var contents = try unmanagedContents(original)
    if !services.isEmpty {
      // Prepend so even an unterminated last line survives a round trip.
      let entries = services.map { "\($0.address) \($0.hostname)" }
      contents = ([begin] + entries + [end, contents]).joined(separator: "\n")
    }
    guard contents != original else {
      return false
    }

    let temporary = url.deletingLastPathComponent().appendingPathComponent(UUID().uuidString)
    try Data(contents.utf8).write(to: temporary, options: .withoutOverwriting)
    defer {
      try? manager.removeItem(at: temporary)
    }
    let permissions = attributes.filter {
      [.ownerAccountID, .groupOwnerAccountID, .posixPermissions].contains($0.key)
    }
    try manager.setAttributes(permissions, ofItemAtPath: temporary.path)
    guard try String(contentsOf: url, encoding: .utf8) == original else {
      throw HostsError.concurrentEdit
    }
    _ = try manager.replaceItemAt(url, withItemAt: temporary)
    return true
  }
}

enum HostsError: Error {
  case invalidMarkers
  case notRegularFile
  case concurrentEdit
}

// All callbacks run on the main queue. Publish one snapshot per network path,
// ignoring late replies from checks started before a path change or shutdown.
public final class ResolverController {
  private let probes: [(Service, ServiceProbing)]
  private let publish: ([Service]) -> Void
  private var generation = 0

  public init(probes: [(Service, ServiceProbing)], publish: @escaping ([Service]) -> Void) {
    self.probes = probes
    self.publish = publish
  }

  public func refresh() {
    cancel()
    let currentGeneration = generation
    var remaining = probes.count
    var reachable = Set<String>()
    if remaining == 0 {
      publish([])
      return
    }
    for (service, probe) in probes {
      probe.check { [weak self] success in
        guard let self, self.generation == currentGeneration else {
          return
        }
        if success {
          reachable.insert(service.hostname)
        }
        remaining -= 1
        if remaining == 0 {
          let services = self.probes.map { $0.0 }
          self.publish(services.filter { reachable.contains($0.hostname) })
        }
      }
    }
  }

  public func cancel() {
    generation += 1
    for (_, probe) in probes {
      probe.cancel()
    }
  }
}
