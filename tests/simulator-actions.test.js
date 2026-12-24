import test from "node:test";
import assert from "node:assert/strict";
import {dropPlan,dropFollowup,locationOption,runeOptions,primaryOption,hideReason,findObject} from "../src/lib/simulator-actions.js";

function state(kind="window", actions=[105,285,1]) {
  return {human_seat:1,turn_player:1,to_move:1,over:false,players:[{cards:[],runes:[]},{cards:[{key:45,id:"edge",owner:1,zone:"hand"}],runes:[{domain:"calm",exhausted:false},{domain:"chaos",exhausted:true}]}],fields:[{controller:1},{controller:0}],decision:{kind,options:actions.map(action=>({action,label:`Action ${action}`}))}};
}
test("drag hide only offers an empty controlled battlefield and a legal source action",()=>{
  const game=state(), object=game.players[1].cards[0];
  assert.deepEqual(dropPlan(game,object,"field0",true),{action:285,zone:"field0",finishMove:false});
  assert.equal(dropPlan(game,object,"field1",true),null);
  assert.equal(dropPlan(game,object,"base",true),null);
  game.players[0].cards.push({zone:"hidden0",id:null,key:"hidden"});
  assert.equal(dropPlan(game,object,"field0",true),null);
  assert.equal(dropPlan(state("priority",[105]),object,"field0",true),null);
});
test("drop followups validate the new decision rather than replaying a guessed location",()=>{
  const plan={action:105,zone:"field0",finishMove:false};
  assert.equal(dropFollowup(state("cast_location",[700]),plan),null);
  assert.equal(dropFollowup(state("payment",[701]),plan),null);
  assert.equal(dropFollowup(state("cast_location",[701]),plan).action,701);
  assert.equal(locationOption(state("cast_location",[700]),"base").action,700);
  assert.equal(locationOption(state("cast_location",[701]),"field9"),null);
});
test("movement drags cannot move the opponent or reuse the current zone",()=>{
  const game=state("window",[405]);
  const object={...game.players[1].cards[0],zone:"base"};
  assert.deepEqual(dropPlan(game,object,"field1"),{action:405,zone:"field1",finishMove:true});
  assert.equal(dropPlan(game,object,"base"),null);
  assert.equal(dropPlan(game,{...object,owner:0},"field1"),null);
  assert.equal(dropPlan(game,{...object,id:null},"field1"),null);
});
test("initial drops respect unit placement, gear placement and Ganking",()=>{
  const game=state(), object=game.players[1].cards[0];
  const definitions={edge:{type:"Gear",name:"Edge of Night"}};
  assert.equal(dropPlan(game,object,"field0",false,definitions),null);
  assert.equal(dropPlan(game,object,"base",false,definitions).action,105);
  definitions.edge={type:"Unit",name:"Irelia"};
  assert.equal(dropPlan(game,object,"field0",false,definitions).action,105);
  assert.equal(dropPlan(game,object,"field1",false,definitions),null);
  game.decision=state("window",[405]).decision;
  object.zone="field0";
  assert.equal(dropPlan(game,object,"field1"),null);
  game.players[1].cards.push({key:46,id:"sfd-133-221",owner:1,zone:"field0",attached_to:45});
  assert.equal(dropPlan(game,object,"field1").action,405);
});
test("rune controls only expose actual legal resource choices for the human seat",()=>{
  const game=state("payment",[460,480,481,900]);
  assert.deepEqual(runeOptions(game,1,0).map(o=>o.action),[460,480]);
  assert.deepEqual(runeOptions(game,1,1).map(o=>o.action),[481]);
  assert.deepEqual(runeOptions(game,0,0),[]);
  assert.deepEqual(runeOptions(game,1,2),[]);
  game.decision.kind="rune_target";
  assert.deepEqual(runeOptions(game,1,0),[]);
});
test("pass control never turns a payment, optional cost or target choice into a default action",()=>{
  assert.equal(primaryOption(state("priority",[0,105])).action,0);
  assert.equal(primaryOption(state("window",[1,105])).action,1);
  assert.equal(primaryOption(state("move_group",[2,605])).action,2);
  for(const kind of ["payment","optional_cost","cast_target","mulligan"]) assert.equal(primaryOption(state(kind,[0,1,2,3])),null);
});
test("hide guidance distinguishes response windows, control and occupied fields",()=>{
  const game=state(), object=game.players[1].cards[0];
  game.decision.kind="priority";assert.match(hideReason(game,object),/chain/);
  game.decision.kind="window";game.fields[0].controller=0;assert.match(hideReason(game,object),/Control a battlefield/);
  game.fields[0].controller=1;game.players[1].cards.push({zone:"hidden0"});assert.match(hideReason(game,object),/already have hidden/);
});
test("unknown hidden keys have no inspectable object",()=>{
  const game=state();game.players[0].cards.push({key:"hidden-0-0",id:null,zone:"hidden0"});
  assert.equal(findObject(game,"hidden-0-0"),undefined);
  assert.equal(findObject(game,"45").id,"edge");
});
