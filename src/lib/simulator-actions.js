// These IDs belong to the pinned reference engine. Every gesture is intersected
// with the current legal list; a gesture never edits the game observation.
export function findObject(game, key) {
  return game?.players.flatMap(player => player.cards).find(card => card.id && String(card.key) === String(key));
}

export function cardActions(game, object) {
  if (!object?.id || !Number.isInteger(object.key) || !game?.decision || game.over) return [];
  const {kind, options} = game.decision;
  const slot = object.key % 40;
  if (["window", "priority"].includes(kind)) {
    if (object.owner !== game.human_seat) return [];
    return options.filter(option => [100,160,220,280,340,400].some(base => option.action === base + slot));
  }
  if (!["cast_target","trigger_target","move_group","show_off","guardian","combat_target","discard"].includes(kind)) return [];
  const relative = slot + (object.owner === game.human_seat ? 0 : 40);
  return options.filter(option => option.action === 600 + relative);
}

export function locationOption(game, zone) {
  if (!game?.decision || game.over || !["cast_location","move_destination","hide_location","staged_order"].includes(game.decision.kind)) return null;
  const index = ["base","field0","field1"].indexOf(zone);
  return index < 0 ? null : game.decision.options.find(option => option.action === 700 + index) || null;
}

export function runeOptions(game, seat, index) {
  if (game?.over || !game?.decision || seat !== game.human_seat || !Number.isInteger(index) || index < 0 || index >= game.players[seat].runes.length) return [];
  if (["window","priority","payment"].includes(game.decision.kind)) {
    return game.decision.options.filter(option => [460+index,480+index].includes(option.action));
  }
  // Rune-target prompts use their own relative rune IDs, not resource IDs.
  return [];
}

export function primaryOption(game) {
  if (!game?.decision || game.over) return null;
  const ids = ["window","priority"].includes(game.decision.kind) ? [0,1] : game.decision.kind === "move_group" ? [2] : [];
  return game.decision.options.find(option => ids.includes(option.action)) || null;
}

export function hideReason(game, object) {
  if (!game || game.over) return "This game has ended.";
  if (object.owner !== game.human_seat) return "Only your own cards can be hidden.";
  if (game.turn_player !== game.human_seat) return "Hide during your turn.";
  if (game.decision?.kind === "priority") return "Finish resolving the chain first.";
  if (game.decision?.kind !== "window") return "Finish the current decision first.";
  const controlled = game.fields.map((field,index) => field.controller === game.human_seat ? index : null).filter(index => index != null);
  if (!controlled.length) return "Control a battlefield first.";
  if (controlled.every(index => game.players.some(p => p.cards.some(c => c.zone === `hidden${index}`)))) return "Your controlled battlefields already have hidden cards.";
  return "You need 1 Power to hide this card. Recycle a rune of either domain.";
}

export function dropPlan(game, object, zone, hide = false, definitions = {}) {
  if (!object?.id || object.owner !== game?.human_seat || !["base","field0","field1"].includes(zone)) return null;
  const options = cardActions(game,object), slot = object.key % 40;
  const move = options.find(option => option.action === 400+slot);
  const start = hide ? options.find(option => option.action === 280+slot) : move || options.find(option => [100,160,220].some(base => option.action === base+slot));
  if (!start || (hide && zone === "base") || (move && !hide && object.zone === zone)) return null;
  if (hide) {
    const field=Number(zone.slice(-1));
    if (game.fields[field]?.controller !== game.human_seat || game.players.some(p=>p.cards.some(c=>c.zone===`hidden${field}`))) return null;
  }
  if (!hide && move && object.zone.startsWith("field") && zone.startsWith("field")) {
    const ganking=game.players[object.owner].cards.some(c=>c.attached_to===object.key && (c.id==="sfd-133-221" || definitions[c.id]?.name==="Boots of Swiftness"));
    if(!ganking) return null;
  }
  if (!hide && !move) {
    const definition=definitions[object.id];
    if(object.zone.startsWith("hidden") && zone!==object.zone.replace("hidden","field")) return null;
    if(!object.zone.startsWith("hidden") && definition) {
      if(definition.type.includes("Unit") && zone.startsWith("field") && game.fields[Number(zone.slice(-1))]?.controller!==game.human_seat) return null;
      if(definition.type==="Gear" && (definition.name==="The Good Stuff" ? zone==="base" : zone!=="base")) return null;
    }
  }
  return {action:start.action, zone, finishMove:!hide && !!move};
}

// Called only immediately after the user's explicit drop. No remembered action
// is carried across a new decision, a payment, an AI response, or a refresh.
export function dropFollowup(game, plan) {
  return plan ? locationOption(game,plan.zone) : null;
}
