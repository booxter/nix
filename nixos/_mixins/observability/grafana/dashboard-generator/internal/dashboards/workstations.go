package dashboards

import (
	"github.com/grafana/grafana-foundation-sdk/go/dashboard"
	"github.com/grafana/grafana-foundation-sdk/go/units"
)

func AgentWorkstations(config Config) (dashboard.Dashboard, error) {
	builder := newDashboard(DashboardOptions{
		Title: "Agent Workstations", UID: "agent-workstations", Tags: []string{"workstation"},
		From: "now-6h", Refresh: "30s",
	})
	layout := newPanelLayout()
	panels := []struct {
		title, unit, expression, legend string
	}{
		{"Tunnel scrape", units.Short, `up{job="workstation-tunnel"}`, "{{instance}}"},
		{"Last successful poll", units.Seconds, "time() - commands_poll_last_successful_timestamp_seconds", "{{instance}}"},
		{"Dispatcher utilization", units.PercentUnit, "commands_queue_length / commands_queue_capacity", "{{instance}}"},
		{"Dropped commands", units.Short, "increase(commands_queue_drops_total[10m])", "{{instance}} {{drop_reason}}"},
		{"Local checks", units.Short, "workstation_probe_success", "{{instance}} {{check}}"},
		{"Last local probe", units.Seconds, "time() - workstation_probe_timestamp_seconds", "{{instance}}"},
		{"Running jobs", units.Short, "workstation_jobs_running", "{{instance}}"},
		{"Waiting jobs", units.Short, "workstation_jobs_queued", "{{instance}}"},
		{"Oldest queued job", units.Seconds, "workstation_jobs_oldest_wait_seconds", "{{instance}}"},
		{"Free job log space", units.BytesIEC, "workstation_job_log_free_bytes", "{{instance}}"},
	}
	for offset := 0; offset < len(panels); offset += 2 {
		for index, placement := range layout.row(7, 12, 12) {
			panel := panels[offset+index]
			builder.WithPanel(timeSeries(TimeseriesOptions{
				ID: placement.ID, Grid: placement.Grid, Title: panel.title,
				Unit: panel.unit, DataSource: config.DataSources.Prometheus.reference(),
				Targets: []PrometheusTarget{{
					RefID: "A", Expression: panel.expression, Legend: panel.legend,
				}},
			}))
		}
	}
	model, err := builder.Build()
	if err != nil {
		return model, err
	}
	model.Links = []dashboard.DashboardLink{
		{Title: "Host resources", Type: "link", Url: ptr("/d/host-zoltar"), KeepTime: true},
		{Title: "Services", Type: "link", Url: ptr("/d/fana-workloads"), KeepTime: true},
		{Title: "Logs", Type: "link", Url: ptr("/d/fana-logs-overview"), KeepTime: true},
	}
	return model, nil
}
