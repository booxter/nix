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

  # Build with SDK 10 and use the older SDKs only for their targeting packs.
  dotnet-sdk =
    with dotnetCorePackages;
    sdk_10_0
    // {
      inherit
        (combinePackages [
          sdk_10_0
          sdk_9_0
          sdk_8_0
        ])
        packages
        targetPackages
        ;
    };

  env = {
    MinVerVersionOverride = finalAttrs.version;
    NUKE_TELEMETRY_OPTOUT = "1";
  };
  nugetDeps = ./deps.json;
  projectFile = [
    "build/_build.csproj"
    "src/OpenTelemetry.AutoInstrumentation.Assemblies/OpenTelemetry.AutoInstrumentation.Assemblies.csproj"
    "src/OpenTelemetry.AutoInstrumentation.BuildTasks/OpenTelemetry.AutoInstrumentation.BuildTasks.csproj"
  ];
  executables = [ ];

  configurePhase = ''
    runHook preConfigure

    # Nuke publishes portable dependency contexts, without a runtime-specific graph.
    local -a projects
    concatTo projects dotnetProjectFiles
    for project in "''${projects[@]}"; do
      dotnet restore "$project" --property:Configuration=Release --property:NuGetAudit=false
    done

    runHook postConfigure
  '';

  buildPhase = ''
    runHook preBuild

    dotnet build build/_build.csproj --configuration Release --no-restore
    dotnet run --project build/_build.csproj --configuration Release --no-build -- \
      --target CompileManagedSrc PrepareAdditionalDeps PublishRuleEngineJson CopyScripts CopyLegalFiles \
      --no-restore

    runHook postBuild
  '';

  installPhase = ''
    runHook preInstall

    mkdir -p "$out"
    cp -r bin/tracer-home/. "$out/"
    bash "$out/generate-additional-deps.sh" --output "$out"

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
