using System.Diagnostics;
using System.Text.Json;

var net = args[0];
var frameworks = new[] { "net8.0", "net9.0", "net10.0" };
var latest = Path.Combine(net, frameworks[^1]);
var entries = new List<object>();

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

    entries.Add(new { FileName = name, FileVersion = FileVersionInfo.GetVersionInfo(file).FileVersion });
}

File.WriteAllText(Path.Combine(net, "ruleEngine.json"), JsonSerializer.Serialize(entries));
