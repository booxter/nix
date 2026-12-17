import Darwin
import Foundation
import HomeSplitDNS
import Network

func log(_ message: String) {
  FileHandle.standardError.write(Data("home-split-dns: \(message)\n".utf8))
}

func fail(_ error: Error) -> Never {
  log(String(describing: error))
  exit(1)
}

func updateHosts(_ services: [Service]) {
  let hosts = HostsFile(url: URL(fileURLWithPath: "/etc/hosts"))
  do {
    if try hosts.update(services) {
      log("updated /etc/hosts with \(services.count) LAN services")
    }
  } catch {
    log("cannot update /etc/hosts: \(error)")
  }
}

func run(_ configuration: Configuration, checkOnly: Bool) -> Never {
  let probes = configuration.services.map { service in
    (service, LANProbe(service: service, interfaces: configuration.interfaces))
  }
  let controller = ResolverController(probes: probes) { reachable in
    if checkOnly {
      for service in configuration.services {
        let available = reachable.contains { $0.hostname == service.hostname }
        print("\(service.hostname): \(available ? "LAN TLS identity verified" : "unavailable over LAN")")
      }
      exit(reachable.count == probes.count ? 0 : 1)
    }
    updateHosts(reachable)
  }

  let monitor = NWPathMonitor()
  monitor.pathUpdateHandler = { path in
    for (_, probe) in probes {
      probe.interfaces = path.availableInterfaces
    }
    controller.refresh()
  }
  monitor.start(queue: .main)
  if checkOnly {
    dispatchMain()
  }

  // Retry transient outages even if the network path itself has not changed.
  let retry = DispatchSource.makeTimerSource(queue: .main)
  retry.schedule(deadline: .now() + 30, repeating: 30)
  retry.setEventHandler {
    controller.refresh()
  }
  retry.resume()

  let signals = [SIGTERM, SIGINT].map { number in
    signal(number, SIG_IGN)
    let source = DispatchSource.makeSignalSource(signal: number, queue: .main)
    source.setEventHandler {
      monitor.cancel()
      retry.cancel()
      controller.cancel()
      updateHosts([])
      exit(0)
    }
    source.resume()
    return source
  }
  withExtendedLifetime((monitor, retry, signals)) {
    dispatchMain()
  }
}

let usage = "usage: home-split-dns --config PATH [--check]"
let arguments = Array(CommandLine.arguments.dropFirst())
if arguments == ["--help"] {
  print(usage)
  exit(0)
}
guard (arguments.count == 2 || arguments.count == 3), arguments[0] == "--config",
  arguments.count == 2 || arguments[2] == "--check"
else {
  log(usage)
  exit(1)
}

do {
  let configuration = try JSONDecoder().decode(
    Configuration.self, from: Data(contentsOf: URL(fileURLWithPath: arguments[1]))
  )
  try configuration.validate()
  run(configuration, checkOnly: arguments.count == 3)
} catch {
  fail(error)
}
