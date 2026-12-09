using System.Diagnostics;
using System.Text.Json;
using System.Text.Json.Nodes;

var output = args[0];
var architecture = args[1].Split('-')[^1];
var net = Path.Combine(output, "net");
var frameworks = new[] { "net8.0", "net9.0", "net10.0" };

CreateRuleManifest(net, frameworks);
foreach (var framework in frameworks)
{
    CreateHostDependencies(output, framework, architecture);
}

static void CreateRuleManifest(string net, string[] frameworks)
{
    var latest = Path.Combine(net, frameworks[^1]);
    var entries = new List<Rule>();

    foreach (var file in Directory.GetFiles(latest, "*.dll").Order())
    {
        var name = Path.GetFileNameWithoutExtension(file);
        if (name != "System.Diagnostics.DiagnosticSource" &&
            !(name.StartsWith("OpenTelemetry.", StringComparison.Ordinal) &&
              !name.StartsWith("OpenTelemetry.Api", StringComparison.Ordinal) &&
              !name.StartsWith("OpenTelemetry.AutoInstrumentation", StringComparison.Ordinal)))
        {
            continue;
        }

        // Upstream generates this manifest from assemblies shared by every framework.
        var bytes = File.ReadAllBytes(file);
        if (frameworks.SkipLast(1).Any(framework =>
            !File.Exists(Path.Combine(net, framework, Path.GetFileName(file))) ||
            !bytes.SequenceEqual(File.ReadAllBytes(Path.Combine(net, framework, Path.GetFileName(file))))))
        {
            continue;
        }

        entries.Add(new Rule(name, FileVersionInfo.GetVersionInfo(file).FileVersion));
    }

    File.WriteAllText(Path.Combine(net, "ruleEngine.json"), JsonSerializer.Serialize(entries));
}

static void CreateHostDependencies(string output, string framework, string architecture)
{
    var directory = Path.Combine(output, "net", framework);
    var manifestPath = Path.Combine(directory, "OpenTelemetry.AutoInstrumentation.Assemblies.deps.json");
    var context = JsonNode.Parse(File.ReadAllText(manifestPath))!.AsObject();
    var targetName = context["runtimeTarget"]!["name"]!.GetValue<string>();
    var target = context["targets"]![targetName]!.DeepClone().AsObject();
    context["targets"] = new JsonObject { [targetName] = target };
    var libraries = context["libraries"]!.AsObject();

    // Follow upstream's AdditionalDeps packaging: only NuGet runtime assets
    // belong in the host graph; agent project assemblies use its own loader.
    foreach (var library in libraries.ToArray())
    {
        var metadata = library.Value!.AsObject();
        if (metadata["type"]!.GetValue<string>() != "package")
        {
            libraries.Remove(library.Key);
            target.Remove(library.Key);
            continue;
        }

        if (target[library.Key]!["runtime"] is not JsonObject assets)
        {
            continue;
        }

        var packagePath = metadata["path"]!.GetValue<string>();
        foreach (var asset in assets)
        {
            var localPath = asset.Value?["localPath"]?.GetValue<string>() ?? Path.GetFileName(asset.Key);
            var destination = Path.Combine(
                output, "store", architecture, framework, packagePath, asset.Key);
            LinkRuntimeAsset(Path.Combine(directory, localPath), destination);
        }
    }

    var version = framework[3..] + ".0";
    var depsDirectory = Path.Combine(
        output, "AdditionalDeps", "shared", "Microsoft.NETCore.App", version);
    Directory.CreateDirectory(depsDirectory);
    File.WriteAllText(
        Path.Combine(depsDirectory, "OpenTelemetry.AutoInstrumentation.deps.json"),
        context.ToJsonString(new JsonSerializerOptions { WriteIndented = true }));
}

static void LinkRuntimeAsset(string source, string destination)
{
    if (!File.Exists(source))
    {
        throw new FileNotFoundException("Missing published runtime assembly", source);
    }

    Directory.CreateDirectory(Path.GetDirectoryName(destination)!);
    File.CreateSymbolicLink(destination, source);
}

internal sealed record Rule(string FileName, string? FileVersion);
