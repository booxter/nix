package dashboards

import (
	"encoding/json"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"

	"github.com/grafana/grafana-foundation-sdk/go/dashboard"
)

type Definition struct {
	Path      string
	Dashboard dashboard.Dashboard
}

type FileWriter interface {
	MkdirAll(path string, perm fs.FileMode) error
	WriteFile(name string, data []byte, perm fs.FileMode) error
}

type OSFileWriter struct{}

func (OSFileWriter) MkdirAll(path string, perm fs.FileMode) error {
	return os.MkdirAll(path, perm)
}

func (OSFileWriter) WriteFile(name string, data []byte, perm fs.FileMode) error {
	return os.WriteFile(name, data, perm)
}

func All(config Config) ([]Definition, error) {
	scrapeHealth, err := ScrapeHealth(config)
	if err != nil {
		return nil, fmt.Errorf("build scrape health dashboard: %w", err)
	}

	definitions := []Definition{
		{
			Path:      "Fleet/scrape-health.json",
			Dashboard: scrapeHealth,
		},
	}
	generated := []struct {
		path  string
		build func(Config) (dashboard.Dashboard, error)
	}{
		{path: "Fleet/overview.json", build: FleetOverview},
		{path: "Fleet/logs.json", build: LogsOverview},
		{path: "Infrastructure/backups.json", build: BackupOverview},
		{path: "Infrastructure/resolver-health.json", build: ResolverProbeOverview},
		{path: "Infrastructure/pki.json", build: PKIOverview},
		{path: "Infrastructure/network.json", build: NetworkOverview},
		{path: "Infrastructure/nix-builders.json", build: NixBuildersOverview},
		{path: "Infrastructure/power.json", build: PowerOverview},
		{path: "Infrastructure/proxmox.json", build: ProxmoxOverview},
		{path: "Infrastructure/sso.json", build: SSOOverview},
		{path: "Infrastructure/ssd.json", build: SSDOverview},
		{path: "Infrastructure/storage.json", build: StorageOverview},
		{path: "Infrastructure/thermals.json", build: ThermalsOverview},
		{path: "Infrastructure/unifi.json", build: UnifiOverview},
		{path: "Infrastructure/wireguard.json", build: WireGuardOverview},
		{path: "Infrastructure/workloads.json", build: WorkloadsOverview},
		{path: "Services/llm.json", build: LLMOverview},
		{path: "Services/lolek.json", build: LolekOverview},
		{path: "Services/media-pipeline.json", build: MediaOverview},
		{path: "Services/paperless.json", build: PaperlessOverview},
		{path: "Services/services.json", build: ServiceProbeOverview},
		{path: "Services/vikunja.json", build: VikunjaOverview},
		{path: "Services/agent-workstations.json", build: AgentWorkstations},
	}
	for _, item := range generated {
		model, err := item.build(config)
		if err != nil {
			return nil, fmt.Errorf("build %s dashboard: %w", item.path, err)
		}
		definitions = append(definitions, Definition{Path: item.path, Dashboard: model})
	}
	for _, host := range config.Hosts {
		hostDashboard, err := HostDashboard(config, host)
		if err != nil {
			return nil, fmt.Errorf("build host %s dashboard: %w", host.Name, err)
		}
		definitions = append(definitions, Definition{
			Path:      filepath.Join("Hosts", host.Name+".json"),
			Dashboard: hostDashboard,
		})
	}
	return definitions, nil
}

func WriteAll(writer FileWriter, config Config, output string) error {
	definitions, err := All(config)
	if err != nil {
		return err
	}

	for _, definition := range definitions {
		path := filepath.Join(output, definition.Path)
		if err := writer.MkdirAll(filepath.Dir(path), 0o755); err != nil {
			return fmt.Errorf("create dashboard directory: %w", err)
		}
		contents, err := json.MarshalIndent(definition.Dashboard, "", "  ")
		if err != nil {
			return fmt.Errorf("encode %s: %w", definition.Path, err)
		}
		contents = append(contents, '\n')
		if err := writer.WriteFile(path, contents, 0o644); err != nil {
			return fmt.Errorf("write %s: %w", definition.Path, err)
		}
	}

	return nil
}
