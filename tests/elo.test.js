import test from "node:test";
import assert from "node:assert/strict";
import { eloChart, eloPanel } from "../src/lib/elo.js";
const esc = text => String(text).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll('"',"&quot;");

test("empty and disconnected pools do not invent ratings or curves", () => {
  assert.match(eloPanel(null, esc), /Not started/);
  assert.doesNotMatch(eloChart([], esc), /<svg/);
});

test("Elo chart uses real checkpoint positions and displays uncertainty", () => {
  const data=[{iteration:168,elo:1150,interval95:[1060,1240],games:64}, {iteration:336,elo:1250,interval95:[1200,1300],games:192}];
  const output=eloChart(data,esc);
  assert.equal((output.match(/class="elo-point"/g)||[]).length,2);
  assert.match(output,/Random · 1000/);
  assert.match(output,/Checkpoint 168: 1150.0 Elo/);
  assert.match(output,/approximate 95% interval/);
  assert.doesNotMatch(output,/NaN|Infinity/);
  assert.doesNotMatch(eloChart([data[0]],esc),/NaN|Infinity/);
});

test("leader, provisional rankings and tracker text use measured data and escape text", () => {
  const best={name:"iter_0335",iteration:335,elo:1300,se:40,interval95:[1222,1378],games:64,eligible:true};
  const small={...best,name:"iter_0400",iteration:400,elo:1400,games:4,eligible:false};
  const output=eloPanel({pool:"pool",protocol:{simulations:16},best,checkpoints:[best,small],total_games:68,
    excluded_pairs:1,min_best_games:32,tracker:{pool:"pool",phase:"error",error:'<script>alert("bad")</script>'}},esc);
  assert.match(output,/#335/);
  assert.match(output,/Provisional · fewer than 32 games/);
  assert.match(output,/&lt;script>/);
  assert.doesNotMatch(output,/<script>/);
  assert.match(output,/overlapping intervals/);
});
