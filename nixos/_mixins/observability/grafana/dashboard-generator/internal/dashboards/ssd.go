package dashboards

import (
	"github.com/grafana/grafana-foundation-sdk/go/dashboard"
	"github.com/grafana/grafana-foundation-sdk/go/units"
)

func SSDOverview(config Config) (dashboard.Dashboard, error) {
	builder := newDashboard(DashboardOptions{
		Title: "SSD endurance", UID: "fana-ssd", Tags: []string{"storage", "nvme"},
		From: "now-7d", Refresh: "5m",
	}).WithVariable(workloadFilter(config, "host", "Host", `label_values({__name__=~"ssd:info|host_observability_disk_rated_bytes"}, instance)`))

	// Estimate time to rated TBW only for drives with a known manufacturer
	// rating. A zero write rate gives no finite estimate.
	const host = `{instance=~"$host"}`
	const lifetime = "ssd:bytes_written_total" + host
	const remaining = "clamp_min(ssd:rated_bytes" + host + " - " + lifetime + ", 0)"
	const days = remaining + " / (rate(" + lifetime + "[7d]) > 0) / 86400"
	const drive = "{{instance}} / {{device}} / {{model_name}} / {{serial_number}}"

	// Match the kernel major:minor ID to physical namespaces. Excluding
	// dm and md here avoids counting writes again at each stacked device.
	const disks = `label_join(label_replace(node_disk_info{scrape_profile="node",instance=~"$host",device=~"nvme[0-9]+n[0-9]+"}, "namespace", "$1", "device", "(.+)"), "device", ":", "major", "minor")`
	const writes = "cgroup_io_write_bytes_total" + workloadSelector
	const join = " * on(instance,device) group_left(namespace) " + disks

	series := []resourceSeries{
		{"Endurance used", "ssd:percentage_used" + host, units.Percent, drive},
		{"Lifetime host writes", lifetime, units.BytesSI, drive},
		{"Writes in the last 24 hours", "ssd:written_bytes:increase1d" + host, units.BytesSI, drive},
		{"Write rate over 15 minutes", "ssd:write_bytes_per_second:rate15m" + host, units.BytesPerSecondSI, drive},
		{"Daily write budget (inventory)", "host_observability_disk_daily_write_budget_bytes" + host, units.BytesSI, "{{instance}} · {{serial}}"},
		{"Days to rated TBW at the 7-day rate", days, units.Days, drive},
	}
	layout := newPanelLayout()
	addResourceSeries(builder, config, layout, series)

	// Rank once at the end of the dashboard range. A range query would
	// repeat the day-long scan and show every past member of the top ten.
	for _, ranking := range []struct{ title, expression, unit string }{
		{"Top writers over 15 minutes", "rate(" + writes + "[15m])", units.BytesPerSecondSI},
		{"Top writers over 24 hours", "increase(" + writes + "[1d])", units.BytesSI},
	} {
		placement := layout.row(9, 24)[0]
		builder.WithPanel(metricTable(MetricTableOptions{
			ID: placement.ID, Grid: placement.Grid, Title: ranking.title, Unit: ranking.unit,
			Expression: "topk(10, max by(instance, namespace, cgroup) (" + ranking.expression + join + "))",
			DataSource: config.DataSources.Prometheus.reference(),
		}))
	}
	return builder.Build()
}
