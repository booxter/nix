package dashboards

import (
	"github.com/grafana/grafana-foundation-sdk/go/dashboard"
	"github.com/grafana/grafana-foundation-sdk/go/units"
)

func workloadFilter(config Config, name, label, query string) *dashboard.QueryVariableBuilder {
	return dashboard.NewQueryVariableBuilder(name).
		Label(label).
		Datasource(config.DataSources.Prometheus.reference()).
		Query(dashboard.StringOrMap{String: ptr(query)}).
		Refresh(dashboard.VariableRefreshOnDashboardLoad).
		Multi(true).IncludeAll(true).AllValue(".*").
		Current(dashboard.VariableOption{
			Text:  dashboard.StringOrArrayOfString{String: ptr("All")},
			Value: dashboard.StringOrArrayOfString{String: ptr("$__all")},
		})
}

// Services already include their children, including individual Nix builds.
const workloadSelector = `{job="cgroup",instance=~"$host",cgroup=~".*[.](service|scope)"}`

func WorkloadsOverview(config Config) (dashboard.Dashboard, error) {
	builder := newDashboard(DashboardOptions{
		Title: "Linux workloads", UID: "fana-workloads", Tags: []string{"linux", "workloads"},
		From: "now-6h", Refresh: "30s",
	}).
		WithVariable(workloadFilter(config, "host", "Host", `label_values(up{job="cgroup"}, instance)`)).
		WithVariable(workloadFilter(config, "workload", "Service or VM",
			"label_values(cgroup_memory_current_bytes"+workloadSelector+", cgroup)"))

	const selector = `{job="cgroup",instance=~"$host",cgroup=~"$workload",cgroup=~".*[.](service|scope)"}`
	rate := func(metric string) string {
		return "rate(cgroup_" + metric + "_total" + selector + "[5m])"
	}
	const workload = "{{instance}} / {{cgroup}}"
	const device = workload + " / {{device}}"
	series := []resourceSeries{
		{"Writes by device", rate("io_write_bytes"), units.BytesPerSecondSI, device},
		{"Reads by device", rate("io_read_bytes"), units.BytesPerSecondSI, device},
		{"CPU cores used", rate("cpu_usage_seconds"), units.Short, workload},
		{"CPU throttling (seconds per second)", rate("cpu_throttled_seconds"), units.Short, workload},
		{"Memory charged", "cgroup_memory_current_bytes" + selector, units.BytesIEC, workload},
		{"Swap used", "cgroup_memory_swap_current_bytes" + selector, units.BytesIEC, workload},
		{"Time waiting for CPU", "100 * " + rate("cpu_pressure_waiting_seconds"), units.Percent, workload},
		{"Time waiting for I/O", "100 * " + rate("io_pressure_waiting_seconds"), units.Percent, workload},
		{"Time waiting for memory", "100 * " + rate("memory_pressure_waiting_seconds"), units.Percent, workload},
		{"OOM kills in the last hour", "increase(cgroup_memory_events_oom_kill_total" + selector + "[1h])", units.Short, workload},
		{"Write operations", rate("io_write_operations"), units.IOOpsPerSecond, device},
		{"Retained anonymous VM memory", `memory_reclaim_bytes{kind="unmapped_anon",instance=~"$host",cgroup=~"$workload"}`, units.BytesIEC, workload},
	}
	for index := range series {
		series[index].expression = "topk(10, " + series[index].expression + ")"
	}
	addResourceSeries(builder, config, newPanelLayout(), series)
	return builder.Build()
}

type resourceSeries struct {
	title, expression, unit, legend string
}

func addResourceSeries(builder *dashboard.DashboardBuilder, config Config, layout *panelLayout, series []resourceSeries) {
	for offset := 0; offset < len(series); offset += 2 {
		for index, placement := range layout.row(9, 12, 12) {
			item := series[offset+index]
			builder.WithPanel(timeSeries(TimeseriesOptions{
				ID: placement.ID, Grid: placement.Grid, Title: item.title,
				Unit: item.unit, DataSource: config.DataSources.Prometheus.reference(), Min: ptr(0.0),
				Targets: []PrometheusTarget{{
					RefID: "A", Expression: item.expression, Legend: item.legend,
				}},
			}))
		}
	}
}
