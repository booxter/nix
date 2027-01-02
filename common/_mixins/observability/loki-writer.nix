{
  client,
  certificatePath,
  keyPath,
}:
''
  loki.write "default" {
    endpoint {
      url = "${client.writeUrl}"
      tls_config {
        ca_file = "${client.trustedCaCertificate}"
        cert_file = "${certificatePath}"
        key_file = "${keyPath}"
        server_name = "${client.serverName}"
      }
    }
  }
''
