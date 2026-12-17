import Foundation
import HomeSplitDNS

struct CheckFailure: Error {
  let message: String
}

func expect(_ condition: @autoclosure () throws -> Bool, _ message: String) throws {
  guard try condition() else {
    throw CheckFailure(message: message)
  }
}

// Keep canceled results deliverable to exercise late callbacks during roaming.
final class FakeProbe: ServiceProbing {
  var replies: [(Bool) -> Void] = []

  func check(completion: @escaping (Bool) -> Void) {
    replies.append(completion)
  }

  func cancel() {}

  func reply(_ reachable: Bool) {
    replies.removeFirst()(reachable)
  }
}

func testRoaming(_ root: URL) throws {
  let path = root.appendingPathComponent("hosts")
  let original = "127.0.0.1 localhost\n# operator comment"
  try original.write(to: path, atomically: true, encoding: .utf8)
  try FileManager.default.setAttributes([.posixPermissions: 0o640], ofItemAtPath: path.path)
  let hosts = HostsFile(url: path)
  let services = try configuration([
    ["hostname": "cache.example.com", "address": "192.168.16.3"],
    ["hostname": "dash.example.com", "address": "192.168.20.2"],
  ]).services
  let cache = FakeProbe()
  let dash = FakeProbe()
  var errors: [Error] = []
  let controller = ResolverController(probes: [(services[0], cache), (services[1], dash)]) { reachable in
    do {
      _ = try hosts.update(reachable)
    } catch {
      errors.append(error)
    }
  }
  func contents() throws -> String {
    try String(contentsOf: path, encoding: .utf8)
  }

  controller.refresh()
  dash.reply(true)
  try expect(contents() == original, "do not publish partial probe results")
  cache.reply(true)
  let home = try contents()
  try expect(home.contains("192.168.16.3 cache.example.com\n"), "cache must use LAN address")
  try expect(home.contains("192.168.20.2 dash.example.com\n"), "dashboard must use LAN address")
  try expect(home.hasSuffix(original), "operator entries must survive")
  try expect(!hosts.update(services), "unchanged addresses need no write")
  let attributes = try FileManager.default.attributesOfItem(atPath: path.path)
  try expect(attributes[.posixPermissions] as? Int == 0o640, "preserve file permissions")

  let extra = "\n::1 localhost\n"
  try (home + extra).write(to: path, atomically: true, encoding: .utf8)
  controller.refresh()
  cache.reply(false)
  dash.reply(true)
  try expect(!contents().contains("cache.example.com"), "failed service must lose its override")
  try expect(contents().contains("dash.example.com"), "reachable service must keep its override")

  controller.refresh()
  controller.refresh()
  cache.replies.removeLast()(false)
  dash.replies.removeLast()(false)
  cache.reply(true)
  dash.reply(true)
  try expect(contents() == original + extra, "late success must not override the new network")

  controller.refresh()
  cache.reply(true)
  dash.reply(true)
  try expect(contents() == home + extra, "returning home must restore LAN addresses")
  controller.refresh()
  controller.cancel()
  _ = try hosts.update([])
  cache.reply(true)
  dash.reply(true)
  try expect(contents() == original + extra, "shutdown must restore operator entries")
  try expect(errors.isEmpty, "roaming should not report errors")
}

func testExistingFiles(_ root: URL) throws {
  let path = root.appendingPathComponent("existing")
  let hosts = HostsFile(url: path)
  let begin = "# BEGIN home-split-dns\n"
  let end = "# END home-split-dns\n"
  let stale = begin + "192.168.0.2 old.example.com\n" + end
  try ("# before\n" + stale + "# after\n").write(to: path, atomically: true, encoding: .utf8)
  try expect(hosts.update([]), "empty inventory must remove stale entries")
  try expect(String(contentsOf: path) == "# before\n# after\n", "preserve surrounding lines")

  for invalid in [begin, end, end + begin, stale + stale] {
    try invalid.write(to: path, atomically: true, encoding: .utf8)
    var rejected = false
    do {
      _ = try hosts.update([])
    } catch {
      rejected = true
    }
    try expect(rejected, "ambiguous markers must be rejected")
    try expect(String(contentsOf: path) == invalid, "malformed file must remain intact")
  }
}

func configuration(_ services: [[String: String]]) throws -> Configuration {
  let data = try JSONSerialization.data(withJSONObject: [
    "services": services,
    "interfaces": ["en0"],
  ])
  return try JSONDecoder().decode(Configuration.self, from: data)
}

func testConfiguration() throws {
  try configuration([]).validate()
  try configuration([
    ["hostname": "cache.example.com", "address": "192.168.16.3"],
    ["hostname": "dash.example.com", "address": "192.168.20.2"],
  ]).validate()

  let invalidServices = [
    [["hostname": "cache.example.com\n", "address": "192.168.16.3"]],
    [["hostname": "../cache", "address": "192.168.16.3"]],
    [["hostname": "cache.example.com", "address": "invalid"]],
    [
      ["hostname": "cache.example.com", "address": "192.168.16.3"],
      ["hostname": "CACHE.example.com", "address": "192.168.20.2"],
    ],
  ]
  for services in invalidServices {
    var rejected = false
    do {
      try configuration(services).validate()
    } catch {
      rejected = true
    }
    try expect(rejected, "unsafe or duplicate service configuration must be rejected")
  }
}

do {
  let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
  try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
  defer {
    try? FileManager.default.removeItem(at: root)
  }
  try testRoaming(root)
  try testExistingFiles(root)
  try testConfiguration()
  print("Home split DNS behavior checks passed.")
} catch {
  FileHandle.standardError.write(Data("\(error)\n".utf8))
  exit(1)
}
