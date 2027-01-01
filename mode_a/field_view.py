"""Make an offline sortable checkpoint heatmap from the validated report."""
import csv
import json
import sys
from pathlib import Path


def render(folder):
    with (folder/"rankings.csv").open(encoding="utf8") as f:
        rows = list(csv.DictReader(f))
    info = json.loads((folder/"summary.json").read_text())
    html = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>RiftLab | Pilot strength and deck rankings</title>
<style>
*{box-sizing:border-box}body{margin:0 auto;padding:3vw;max-width:1450px;color:#172b35;background:#f7f8f5;font:15px/1.5 system-ui}
header{color:#136c63;letter-spacing:2px;font-weight:700;font-size:12px}h1{font-size:clamp(26px,4vw,46px);line-height:1.1;margin:14px 0}
p{max-width:900px}select,button{font:inherit;color:inherit;cursor:pointer}select{padding:7px;border:1px solid #b5cccb;border-radius:6px;background:white}
.wrap{overflow:auto;max-height:75vh;border:1px solid #ccd9d9;margin-top:14px}
table{width:100%;border-spacing:0;background:white;font:14px system-ui;font-variant-numeric:tabular-nums;white-space:nowrap}
td,th{padding:8px;text-align:right;border-bottom:1px solid #eff2ef}td:first-child,th:first-child{position:sticky;left:0;text-align:left;background:white;font-weight:600}
th{background:#153140!important;position:sticky;top:0;color:white;z-index:1}th:first-child{z-index:2}
button{background:none;border:0;padding:0;font-weight:600}small{color:#58737d}tr:hover td{box-shadow:inset 0 -2px #143746}
#detail{font-size:14px;color:#345361;margin-top:10px}#detail b{color:#006b61}
</style>
<header>RIFTLAB &nbsp; / &nbsp; RADIANCE &nbsp; / &nbsp; GAME ONE</header>
<h1>How deck rankings change with the pilot</h1>
<p>Each checkpoint plays both sides of every matchup. Compare the first three checkpoints (10–30k) with the last three (80–100k). Each header sorts the table. Hover a score to see its rank and approximate 95% margin.</p>
<label>Opponents <select id="panel"><option value="na">Projected North America</option><option value="equal">Equal weight per other list</option></select></label>
<div id="detail"></div><div class="wrap"><table><thead></thead><tbody></tbody></table></div>
<p>Cells show win percentages. Teal indicates above 50%, amber below. Δ shows the late minus early change in percentage points, with a paired 95% margin. Intervals describe deal and play variation for this panel, without multiple-comparison correction. A star marks changes with Holm-adjusted p below 0.05 across the 29 lists in this view. Ranks use midpoints for ties. List numbers identify tournament registrations.</p>
<p>North America weights cover MASS% of the forecast and split Kennen equally. Exact mirrors count as 50% in this view. No search, sideboarding or human opponents. A higher checkpoint number means more training, with no guarantee that every intermediate pilot improved.</p>
<script>
const rows=DATA,info=INFO,select=document.querySelector('select');
const keys=['legend',...Array.from({length:10},(_,i)=>(i+1)*10+'k'),'early','late','change'];
let key='late',dir=-1;
function draw(){
 const panel=select.value, a=rows.filter(r=>r.panel===panel);
 a.sort((x,y)=>dir*(key==='legend'?x.legend.localeCompare(y.legend):x[key]-y[key]));
 document.querySelector('#detail').innerHTML='<b>'+info.games.toLocaleString()+' games</b> · Early vs late rank correlation <b>'+info[panel].correlation.toFixed(2)+'</b> · Rank column follows the late window';
 document.querySelector('thead').innerHTML='<tr>'+keys.map(k=>'<th><button data-k="'+k+'">'+({legend:'List',early:'Early',late:'Late',change:'Δ ± margin'}[k]||k)+(k===key?(dir===1?' ↑':' ↓'):'')+'</button></th>').join('')+'<th>Late rank</th></tr>';
 document.querySelector('tbody').innerHTML=a.map(r=>'<tr>'+keys.map(k=>{
 if(k==='legend')return '<td>'+r.legend+' <small>#'+r.registration+'</small></td>';
 const change=k==='change',v=+r[k],d=change?v:v-50,m=(+r[k+'_margin']).toFixed(1);
 const bg=(d>0?'26,160,144':'235,150,45')+','+Math.min(.7,Math.abs(d)/37);
 return '<td style="background:rgba('+bg+')" title="'+(change?'Change':'Rank '+(+r[k+'_rank']))+' ± '+m+' pp">'+(change&&v>0?'+':'')+v.toFixed(1)+(change?' ± '+m+(+r.holm_p<.05?' ★':''):'')+'</td>';
 }).join('')+'<td>'+ (+r.late_rank)+'</td></tr>').join('');
}
select.onchange=draw;
document.querySelector('thead').onclick=e=>{const k=e.target.dataset.k;if(k){dir=k===key?-dir:k==='legend'?1:-1;key=k;draw()}};
draw();
</script></html>"""
    page = html.replace("MASS", f"{100*info['panel_mass']:.1f}").replace("INFO", json.dumps(info))
    (folder/"rankings.html").write_text(page.replace("DATA", json.dumps(rows)), encoding="utf8")


if __name__ == "__main__":
    render(Path(sys.argv[1]))
