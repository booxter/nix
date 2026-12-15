{
  fetchurl,
  stdenvNoCC,
}:
# PinePods runs on Alpine. Use the same standalone musl build as its image
# so the container needs neither the host Python runtime nor its Nix store.
stdenvNoCC.mkDerivation (finalAttrs: {
  pname = "pinepods-yt-dlp";
  version = "2026.12.12";

  src = fetchurl {
    url = "https://github.com/yt-dlp/yt-dlp/releases/download/${finalAttrs.version}/yt-dlp_musllinux";
    hash = "sha256-7z+iJ51DdpJ/6+ea7K4IjVG17kVJfAJvfN5lDT8K+9w=";
  };

  dontUnpack = true;
  dontFixup = true;
  installPhase = ''
    runHook preInstall
    install -Dm755 "$src" "$out/bin/yt-dlp"
    runHook postInstall
  '';

  meta = {
    description = "Standalone yt-dlp for the PinePods Alpine container";
    homepage = "https://github.com/yt-dlp/yt-dlp";
    changelog = "https://github.com/yt-dlp/yt-dlp/releases/tag/${finalAttrs.version}";
    platforms = [ "x86_64-linux" ];
  };
})
