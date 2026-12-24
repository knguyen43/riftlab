import test from "node:test";
import assert from "node:assert/strict";
import { cardActions, mulliganOption, createSimulatorView } from "../src/lib/simulator.js";

const own = {key:45, owner:1, id:"unit", zone:"hand"};
const enemy = {key:5, owner:0, id:"unit", zone:"field0"};
test("card actions distinguish duplicate copies and use the human seat", () => {
  const game = {human_seat:1, decision:{kind:"window", options:[{action:105},{action:106},{action:285},{action:465},{action:1}]}};
  assert.deepEqual(cardActions(game,own),[{action:105},{action:285}]);
  assert.deepEqual(cardActions(game,{...own,key:46}),[{action:106}]);
  assert.deepEqual(cardActions(game,enemy),[]);
});
test("target actions distinguish both owners without guessing from card names", () => {
  const game = {human_seat:1,decision:{kind:"cast_target",options:[{action:605},{action:645},{action:3}]}};
  assert.deepEqual(cardActions(game,own),[{action:605}]);
  assert.deepEqual(cardActions(game,enemy),[{action:645}]);
});
test("masked cards and unrelated decision kinds never acquire direct actions", () => {
  const game = {human_seat:1,decision:{kind:"mulligan",options:[{action:105}]}};
  assert.deepEqual(cardActions(game,own),[]);
  assert.deepEqual(cardActions({...game,decision:{kind:"window",options:[{action:105}]}},{...own,id:null}),[]);
  assert.deepEqual(cardActions(game,{...own,key:"hidden-0-0"}),[]);
});

const esc = text => String(text).replaceAll("&","&amp;").replaceAll('"',"&quot;").replaceAll("<","&lt;").replaceAll(">","&gt;");
const cards = Object.fromEntries(["unit","field","sfd-195-221","sfd-057-221"].map(id => [id,{id,name:id === "unit" ? "Irelia <Fervent>" : id,type:"Unit"}]));
const render = createSimulatorView({cards,esc,cardImage:c=>`<img alt="${esc(c.name)}" src="${c.id}.png">`,budgetControl:()=>'<select id="ai-simulations"></select>',decisionTitle:()=>"Choose an action",analysisPanel:()=>""});
const player = (seat,objects=[]) => ({seat,cards:objects,hand_count:seat===0?7:1,score:2,deck_count:31,rune_deck_count:8,runes:[],pool:{energy:0,calm:0,chaos:0}});
function state() {
  return {human_seat:1,turn_player:0,to_move:1,turn:2,mode:"neutral",over:false,players:[player(0,[{key:"hidden-0-0",owner:0,id:null,zone:"hidden0"}]),player(1,[own])],fields:[{id:"field",controller:null},{id:null,controller:null}],chain:[],log:[],decision:{kind:"window",options:[{action:1,label:"End turn"},{action:105,label:"Play Irelia <Fervent>"},{action:460,label:"Float Energy"}]}};
}
const base = {caps:{model:{iteration:136,run:"farm"},engine:"reference",device:"cpu"},error:"",tab:"actions",selected:null,busy:false,autoPass:true};
test("board keeps opponent hand masked and does not turn unknown cards into controls", () => {
  const html=render({...base,game:state()});
  assert.match(html,/Opponent hand: 7 cards/);
  assert.equal((html.match(/class="sim-mini-back"/g)||[]).length,7);
  assert.match(html,/aria-label="Hidden card"/);
  assert.doesNotMatch(html,/data-sim-card="hidden/);
  assert.match(html,/Battlefield not revealed/);
  assert.doesNotMatch(html,/>undefined</);
});
test("all legal actions survive rendering and selected cards only filter their own controls", () => {
  const game=state();
  const html=render({...base,game});
  for (const action of game.decision.options) assert.match(html,new RegExp(`data-ai-action="${action.action}"`));
  assert.match(html,/Irelia &lt;Fervent&gt;/);
  const focused=render({...base,game,selected:"45"});
  assert.match(focused,/data-ai-action="105"/);
  assert.doesNotMatch(focused.split('class="sim-actions"')[1].split('</details>')[0],/data-ai-action="1"/);
  assert.match(focused,/class="sim-pass-button" data-ai-action="1"/);
  assert.match(focused,/Show all legal choices/);
  assert.match(focused,/Read card/);
});
test("terminal capped games do not read a null result or offer replay as a scored game", () => {
  const game={...state(),over:true,aborted:true,result:null,decision:null};
  const html=render({...base,game});
  assert.match(html,/Game capped/);
  assert.doesNotMatch(html,/id="ai-export"/);
  assert.doesNotMatch(html,/data-ai-action=/);
});
test("lobby requires a compatible checkpoint and preserves seat and busy state", () => {
  const html=render({...base,game:null,caps:{engine:"reference",device:"cpu",model:null},human:1});
  assert.match(html,/data-ai-seat="1" aria-pressed="true"/);
  assert.match(html,/id="ai-start" disabled/);
  const busy=render({...base,game:state(),busy:true});
  assert.match(busy,/data-ai-action="105"[^>]*disabled/);
});

test("mulligan maps each physical hand selection to the engine's legal mask", () => {
  const game=state();
  game.players[1].cards=[40,45,48,53].map(key=>({...own,key}));
  game.decision={kind:"mulligan",options:Array.from({length:16},(_,mask)=>({action:16+mask})).filter(o=>(o.action-16).toString(2).replaceAll("0","").length<=2)};
  assert.equal(mulliganOption(game,[]).action,16);
  assert.equal(mulliganOption(game,["45","53"]).action,26);
  assert.equal(mulliganOption(game,["40","48"]).action,21);
  assert.equal(mulliganOption(game,["40","45","48"]),null);
  assert.equal(mulliganOption(game,["40","40"]),null);
  assert.equal(mulliganOption(game,[40,"40"]),null);
  assert.equal(mulliganOption(game,["5"]),null);
  const html=render({...base,game,mulligan:["45","53"]});
  assert.match(html,/data-ai-action="26"/);
  assert.match(html,/Replace 2 selected cards/);
  assert.equal((html.match(/class="sim-card [^"]*is-selected/g)||[]).length,2);
});

test("mandatory payment choices remain directly visible instead of being collapsed as optional floating", () => {
  const game=state();
  game.decision={kind:"payment",summary:"Find Your Center",options:[{action:460,label:"Exhaust Calm rune: add 1 Energy"},{action:480,label:"Recycle Calm rune: add 1 Power"}]};
  const html=render({...base,game});
  assert.match(html,/data-ai-action="460"/);
  assert.match(html,/data-ai-action="480"/);
  assert.doesNotMatch(html,/sim-resource-actions/);
});

test("Hidden cards expose Hide directly and explain unavailable Hide choices",()=>{
  cards.hidden={id:"hidden",name:"Edge of Night",type:"Gear",rules:"[Hidden]"};
  const game=state();game.turn_player=1;game.players[1].cards[0]={...own,id:"hidden"};
  game.decision.options=[{action:105,label:"Play Edge of Night"},{action:285,label:"Hide Edge of Night"}];
  let html=render({...base,game,menu:{key:"45",x:100,y:100}});
  assert.match(html,/aria-label="Card actions"/);
  assert.match(html,/data-ai-action="285"[^>]*>Hide Edge of Night/);
  game.decision.kind="priority";game.decision.options=[{action:105,label:"Play Edge of Night"}];
  html=render({...base,game,menu:{key:"45",x:100,y:100}});
  assert.match(html,/<button disabled>Hide card/);
  assert.match(html,/Finish resolving the chain first/);
  assert.doesNotMatch(html,/data-ai-action="285"/);
});
test("masked cards cannot open an inspect menu or get a hover preview image",()=>{
  const html=render({...base,game:state(),menu:{key:"hidden-0-0",x:100,y:100}});
  assert.doesNotMatch(html,/aria-label="Card actions"/);
  assert.doesNotMatch(html,/data-sim-inspect="hidden/);
});
test("board overlays only expose destinations in the current legal decision",()=>{
  const game=state();game.decision={kind:"cast_location",options:[{action:701,label:"Play to field 0"}]};
  const html=render({...base,game});
  assert.match(html,/class="sim-location-target" data-ai-action="701"/);
  assert.doesNotMatch(html,/class="sim-location-target" data-ai-action="700"/);
  assert.doesNotMatch(html,/class="sim-location-target" data-ai-action="702"/);
});
