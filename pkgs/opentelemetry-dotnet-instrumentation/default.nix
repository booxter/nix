{
  buildDotnetModule,
  dotnetCorePackages,
  fetchFromGitHub,
  lib,
}:
buildDotnetModule (finalAttrs: {
  pname = "opentelemetry-dotnet-instrumentation";
  # 1.20 removed .NET 8 support, which is still needed by some consumers.
  version = "1.19.1";

  src = fetchFromGitHub {
    owner = "open-telemetry";
    repo = "opentelemetry-dotnet-instrumentation";
    tag = "v${finalAttrs.version}";
    hash = "sha256-l9tscI8/WNk7U3LOTxmJYtVlenxVdRMe2SgM3f86gpk=";
  };

  dotnet-sdk = dotnetCorePackages.sdk_10_0;
  dotnetFlags = [ "-p:MinVerVersionOverride=${finalAttrs.version}" ];
  nugetDeps = ./deps.json;
  projectFile = [
    "src/OpenTelemetry.AutoInstrumentation.Assemblies/OpenTelemetry.AutoInstrumentation.Assemblies.csproj"
    "prepare-distribution/PrepareDistribution.csproj"
  ];
  executables = [ ];
  postPatch = ''
    rm .config/dotnet-tools.json
    mkdir prepare-distribution
    cp ${./PrepareDistribution.csproj} prepare-distribution/PrepareDistribution.csproj
    cp ${./Program.cs} prepare-distribution/Program.cs
  '';

  installPhase = ''
    runHook preInstall

    for framework in net8.0 net9.0 net10.0; do
      dotnet publish src/OpenTelemetry.AutoInstrumentation.Assemblies/OpenTelemetry.AutoInstrumentation.Assemblies.csproj \
        --configuration Release --framework "$framework" \
        --runtime "$dotnetRuntimeIds" --no-build --no-restore \
        --output "$out/net/$framework"
    done
    # Non-isolating startup loads the common loader beside the startup hook.
    cp "$out/net/net8.0/OpenTelemetry.AutoInstrumentation.Loader.dll" "$out/net/"
    cp "$out/net/net8.0/OpenTelemetry.AutoInstrumentation.StartupHook.dll" "$out/net/"
    dotnet prepare-distribution/bin/Release/net10.0/$dotnetRuntimeIds/PrepareDistribution.dll \
      "$out" "$dotnetRuntimeIds"
    cp LICENSE "$out/"

    runHook postInstall
  '';

  meta = {
    description = "Managed startup-hook instrumentation for OpenTelemetry .NET";
    homepage = "https://github.com/open-telemetry/opentelemetry-dotnet-instrumentation";
    changelog = "https://github.com/open-telemetry/opentelemetry-dotnet-instrumentation/releases/tag/v${finalAttrs.version}";
    license = lib.licenses.asl20;
    platforms = lib.platforms.linux;
  };
})
