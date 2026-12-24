export function phaseTimingPanel(report, esc) {
  if (!report || !report.phase_seconds || !Number.isFinite(report.iteration_total_seconds)) return "";
  const rows = Object.entries(report.phase_seconds)
    .filter(([, seconds]) => Number.isFinite(seconds) && seconds >= 0)
    .sort((a, b) => b[1] - a[1]);
  const total = report.iteration_total_seconds;
  const row = ([phase, seconds]) => `<tr><td>${esc(phase.replaceAll("_", " "))}</td><td>${seconds.toFixed(2)} s</td><td>${total > 0 ? (100 * seconds / total).toFixed(1) : "0.0"}%</td></tr>`;
  return `<section class="panel"><div class="panel-title"><h2>Iteration timing</h2><span class="small-badge">#${esc(String(report.iteration))} · ${esc(report.status)}</span></div><p>Coordinator wall time: ${total.toFixed(1)} seconds.</p><details><summary>Time by phase</summary><table><thead><tr><th>Phase</th><th>Elapsed</th><th>Share</th></tr></thead><tbody>${rows.map(row).join("")}</tbody></table></details></section>`;
}
