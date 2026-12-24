// Measured local ratings only. Missing checkpoints never receive synthetic Elo.
export function eloChart(checkpoints, esc) {
  const rows = checkpoints.filter(r => Number.isFinite(r.iteration) && Number.isFinite(r.elo) && r.interval95?.every(Number.isFinite));
  if (!rows.length) return '<p class="panel-hint">No anchor-connected checkpoints have been rated yet.</p>';
  const W=900, H=280, left=70, right=28, top=22, bottom=44;
  const loX=Math.min(...rows.map(r=>r.iteration)), hiX=Math.max(loX+1,...rows.map(r=>r.iteration));
  const loY=Math.floor(Math.min(1000,...rows.map(r=>r.interval95[0]))/100)*100-30;
  const hiY=Math.ceil(Math.max(1000,...rows.map(r=>r.interval95[1]))/100)*100+30;
  const x=i=>left+(i-loX)/(hiX-loX)*(W-left-right), y=e=>H-bottom-(e-loY)/(hiY-loY)*(H-top-bottom);
  const ticks=Array.from({length:4},(_,i)=>loY+(hiY-loY)*i/3);
  const ordered=rows.slice().sort((a,b)=>a.iteration-b.iteration);
  return `<svg class="elo-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Checkpoint Elo by training iteration, with approximate 95 percent intervals. Random play is fixed at 1000.">
    ${ticks.map(e=>`<line class="elo-grid" x1="${left}" y1="${y(e)}" x2="${W-right}" y2="${y(e)}"/><text x="${left-12}" y="${y(e)+4}" text-anchor="end">${Math.round(e)}</text>`).join("")}
    <line class="elo-anchor" x1="${left}" y1="${y(1000)}" x2="${W-right}" y2="${y(1000)}"/>
    <text class="elo-anchor-label" x="${W-right}" y="${y(1000)-7}" text-anchor="end">Random · 1000</text>
    <polyline class="elo-line" points="${ordered.map(r=>`${x(r.iteration)},${y(r.elo)}`).join(" ")}"/>
    ${ordered.map(r=>`<g tabindex="0"><title>${esc(`Checkpoint ${r.iteration}: ${r.elo.toFixed(1)} Elo; approximate 95% interval ${r.interval95[0].toFixed(0)}–${r.interval95[1].toFixed(0)}; ${r.games} games`)}</title><line class="elo-interval" x1="${x(r.iteration)}" x2="${x(r.iteration)}" y1="${y(r.interval95[0])}" y2="${y(r.interval95[1])}"/><circle class="elo-point" cx="${x(r.iteration)}" cy="${y(r.elo)}" r="5"/></g>`).join("")}
    <text x="${left}" y="${H-17}">${loX}</text><text x="${W-right}" y="${H-17}" text-anchor="end">${hiX===loX+1 && rows.length===1 ? "" : hiX}</text><text x="${W/2}" y="${H-5}" text-anchor="middle">Training iteration</text>
  </svg>`;
}

export function eloPanel(ladder, esc, run = {}) {
  if (!ladder) return `<section class="panel elo-panel"><div class="panel-title"><h2>Elo progress</h2><span class="small-badge">Not started</span></div><p class="panel-hint">Start the independent evaluator to rate checkpoints and preserve the strongest rated model.</p><code>${esc(run.accelerated ? ".\\track-gpu-elo.cmd" : ".\\track-elo.cmd")}${run.name ? ` --run runs/${esc(run.name)}` : ""}</code><p class="panel-hint"><a href="/docs/elo.md" target="_blank">Elo setup and interpretation ↗</a></p></section>`;
  if (ladder.error) return `<section class="panel elo-panel"><h2>Elo progress</h2><p class="ai-error">${esc(ladder.error)}</p></section>`;
  const best=ladder.best, rows=ladder.checkpoints || [], tracker=ladder.tracker;
  const current=tracker?.pool===ladder.pool ? tracker : null;
  const phase=current?.phase || "No tracker status";
  const detail=phase==="evaluating" ? `${current.candidate} · ${current.completed_pairs}/${current.planned_pairs} seed pairs` : phase==="waiting" ? `Next candidate at checkpoint ${current.next_after} or later` : current?.error || current?.reason || "";
  const ranked=rows.slice().sort((a,b)=>b.elo-a.elo);
  return `<section class="panel elo-panel"><div class="panel-title"><h2>Elo progress</h2><span class="small-badge">${esc(phase)} · ${ladder.protocol.simulations} simulations</span></div>
    <div class="elo-overview"><div><span>STRONGEST RATED CHECKPOINT</span><strong>${best ? `#${best.iteration} <b>${best.elo.toFixed(0)} Elo</b>` : "Waiting for 32 games"}</strong><small>${best ? `${best.games} rated games · approximate 95% interval ${best.interval95[0].toFixed(0)}–${best.interval95[1].toFixed(0)}` : "Only complete, anchor-connected results qualify"}</small></div><div><span>RATING POOL</span><strong>${ladder.total_games} <b>games</b></strong><small>${rows.length} rated checkpoints · ${ladder.excluded_pairs} excluded pairs</small></div></div>
    ${detail ? `<p class="panel-hint">${esc(detail)}</p>` : ""}
    ${current?.at ? `<p class="elo-updated">Tracker last update: ${esc(new Date(current.at).toLocaleString())}. Status is the last saved heartbeat.</p>` : ""}
    ${eloChart(rows,esc)}
    <p class="panel-hint">Random legal play = 1000 Elo. Higher is better within this rules/search pool. Older ratings are refitted as evidence grows. The leader is the highest estimate among models with at least ${ladder.min_best_games} games; overlapping intervals leave its lead uncertain. These are local ratings, with approximate model-based intervals; paired games can be correlated.</p>
    <details class="elo-ranking"><summary>Checkpoint rankings · ${ranked.length}</summary><div class="training-table-wrap"><table class="training-table"><thead><tr><th>Checkpoint</th><th>Elo</th><th>Approx. 95% interval</th><th>Games</th><th>Status</th></tr></thead><tbody>${ranked.map(r=>`<tr><td><strong>${r.iteration}</strong></td><td>${r.elo.toFixed(1)}</td><td>${r.interval95[0].toFixed(0)}–${r.interval95[1].toFixed(0)}</td><td>${r.games}</td><td>${best?.name===r.name ? "Strongest rated" : r.eligible ? "Rated" : "Provisional · fewer than 32 games"}</td></tr>`).join("")}</tbody></table></div></details>
    <a href="/docs/elo.md" class="button ghost small" target="_blank">Elo setup and interpretation ↗</a></section>`;
}
