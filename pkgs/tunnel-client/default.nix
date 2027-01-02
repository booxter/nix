{
  lib,
  buildGoModule,
  fetchFromGitHub,
}:
buildGoModule (finalAttrs: {
  pname = "tunnel-client";
  version = "0.0.23";
  src = fetchFromGitHub {
    owner = "openai";
    repo = "tunnel-client";
    tag = "v${finalAttrs.version}";
    hash = "sha256-TApZt1K3jn0NGGT/bgE3WkNtJZUxBvfj6V4jncyVj+c=";
  };

  vendorHash = "sha256-XhGvIzFIJY9RLnUcK52IETfSfr9N4nFZ31G7NGGyGwk=";
  subPackages = [ "cmd/client" ];
  env.CGO_ENABLED = 0;
  postInstall = ''
    mv "$out/bin/client" "$out/bin/tunnel-client"
    install -Dm644 -t "$out/share/doc/tunnel-client" LICENSE NOTICE
  '';

  meta = {
    description = "OpenAI Secure MCP Tunnel client without the optional Cloudflare companion";
    homepage = "https://github.com/openai/tunnel-client";
    license = lib.licenses.asl20;
    mainProgram = "tunnel-client";
    platforms = [ "x86_64-linux" ];
  };
})
