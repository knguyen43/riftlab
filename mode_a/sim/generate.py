"""Generate only simulator metadata from RiftLab's pinned supplied definitions."""
import json, csv, sys
from pathlib import Path
from hashlib import sha256

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1]
effects = (BASE / "research/verified-card-effects.json").read_bytes()
cards = sorted(json.loads(effects)["cards"], key=lambda c: c["id"])
source = json.loads((BASE / "src/cards.json").read_bytes())["deck"]
ids = [c["id"] for c in cards]
assert len(set(ids)) == len(ids) == 30

def slots(key):
    return [ids.index(row["id"]) for row in source[key] for _ in range(row["count"])]

# Expand after the stable 30 legacy IDs. Only enable reviewed effect implementations.
extras = ["En Garde", "Gust", "Rebuke", "Switcheroo"]
gallery = json.loads((Path(sys.argv[1]) if len(sys.argv)>1 else BASE/"research/tmp/gallery.json").read_text(encoding="utf-8-sig"))
for name in extras:
    c = next(c for c in gallery if c["name"] == name)
    cards.append(dict(name=name, type="Spell", equipment=False,
                      domains=[c["domain"]["values"][0]["label"]],
                      effectiveText=c["text"]["richText"]["body"],
                      energy=c["energy"]["value"]["id"],
                      power=c.get("power",{}).get("value",{}).get("id",0)))
# Stable native IDs 34..52. Use the supplied snapshot for keyword and printed data.
competitive = ["An Offer You Can't Refuse", 'Astral Heron', "Bandle Scouts' Academy", 'Bedeviling Stranger', 'Crumbling Sands', 'Decree of Focus', 'Fortified Position', 'Gutter Guardian', "Hunters' Circle", 'Hunting Blind', 'Hush', 'Janna, Savior', 'Meditation', 'Mutated Mouser', 'Pyke, Returned', 'Reckless Innovator', 'Sneaky Deckhand', 'Vex, Cheerless', 'Vex, Gloomist']
competitive += ['Grove of the God-Willow', 'Rockfall Path', "Vilemaw's Lair", 'Packed Amphitheater', 'Trifarian War Camp', 'Windswept Hillock', "Doran's Blade", 'Hand Hammer', 'Soul Sword', 'Body Rune', 'Fury Rune', 'Mind Rune', 'Order Rune', 'The Ruination', 'Supernova', 'Avalanche', 'Mobilize', 'Raucous Anthem', 'Thermo Beam', 'Unchecked Power', 'Demacian Diplomat', 'Pit Crew', 'Draven, Showboat', 'Treasure Hunter', 'Ruin Runner', 'Plundering Poro', 'Watchful Sentry', 'Ravenbloom Student', 'Ember Monk', 'Soaring Scout', 'Kinkou Initiate', 'Lecturing Yordle']
competitive += ['Minefield', 'Seat of Power', 'Heisho, Shell of the World', 'Frozen Fortress', "Ornn's Forge", 'Forbidding Waste', 'Void Gate', 'Falling Comet', 'Hextech Ray', 'Punch First', 'Flurry of Blades', 'Unyielding Spirit', 'Honest Broker', 'Dunebreaker', 'Seraphic Wyvern', 'Dune Drake', 'Pouty Poro', 'Herald of Scales', 'Noxus Hopeful', 'Ferrous Forerunner']
competitive += ['Riven, The Exile', 'Master Yi, Wuju Bladesman', 'Lux, Lady of Luminosity', 'Rumble, Mechanized Menace', 'Blazing Scorcher', 'Legion Rearguard', 'Fiora, Victorious', 'Kadregrin the Infernal']
competitive += ['Zaun Warrens', 'Forge of the Fluft', 'Blade of the Exile', 'Life from Stone', 'Traveling Merchant', 'Riven, Deserter', 'Blitzcrank, Impassive', 'First Mate', 'Bubble Bot', 'Pit Rookie', 'Smoke Screen', 'Stupefy', 'Sky Splitter', 'Thousand-Tailed Watcher', 'Onslaught', 'Brittle Steel']
competitive += ['Baron Nashor']
competitive += ['Time Warp', 'Decree of Unity', 'Lilting Lullaby', 'Drag Under', 'Retreat', 'Up from the Deep', 'Show of Strength', 'Consult the Past', 'Against the Odds', "Hold 'Em", 'Eclipse', 'Hidden Blade', 'Decree of Insight', 'Wages of Pain', 'Back Off', 'Disarming Rake', 'Sett, Kingpin', 'Black Rose Dignitary', "Kai'Sa, Survivor", 'Stalwart Goatherd', 'Pickpocket', 'Teemo, Scout', 'Incorrigible Construct']
competitive += ['Dusk Rose Lab', 'Frigid Jewel', 'Sprite Fountain', 'Lillia, Bashful Bloom', 'Sprite Burst', 'Smoke and Mirrors', 'Dr. Mundo, Expert', 'Tomb-Raider Barbara', 'Lillia, Fae Fawn', 'Viktor, Herald of the Arcane']
competitive += ['Sigil of the Storm', 'Risen Altar', 'Nasus, Curator of the Sands', 'Temporal Breach', 'Bellows Breath', 'Lonely Poro', 'Steel Paws', 'Kayle, Justified', 'Nasus, Ascended', 'The Empyrean', 'Falling Star', 'Singularity', 'Icathian Rain', 'Bilgewater Tracker']
competitive += ["Kai'Sa, Daughter of the Void", 'Get Excited!', 'Perfect Execution']
competitive += ['Startipped Peak', "Evelynn, Agony's Embrace", 'Sabotage', 'Decree of Strength', 'Rampage', 'Mindsplitter', "K'Sante, Courageous", 'Rengar, Trophy Hunter', 'Elnuk Herd', 'Master Yi, Tempered']
competitive += ['Alpha Strike']
competitive += ['Long Sword', 'Rengar, Pridestalker', 'Thrill of the Hunt', 'Repulse', 'Irresistible Faefolk', 'Inferna', 'Nidalee, Cat Form', 'Grim Apothecary', 'Amateur Recital', 'Spinning Axe', 'Draven, Glorious Executioner', 'Cleave', 'Hard Bargain', 'Beast Below', "Kha'Zix, Mutating Horror", "Rek'Sai, Breacher", 'Jhin, Murderous Artist', 'Cloth Armor', "Sterak's Gage", 'Brutalizer', 'Counter Strike', 'Salvage', 'Maddened Marauder']
competitive += ['Sandswept Tomb', 'Portable Portal', 'Jax, Grandmaster at Arms', 'Lucian, Merciless', 'Jax, Unmatched', 'Dragon Roost', 'Volibear, Relentless Storm', 'Gentle Gemdragon', 'Dragonsoul Sage', 'Elder Dragon', 'Volibear, Furious']
competitive += ['Garbage Grabber', 'Seal of Insight', 'Lux, Crownguard', 'Zaun Punk', 'Trifarian Captain', 'Kennen, Keeper of Balance', 'Monastery of Hirana', 'Valley of Idols', 'Pillaged Armory', 'Sett, The Boss', 'Showstopper', 'Call to Glory', 'Mordekaiser, Dominating', 'Vi, Peacekeeper']
competitive += ["Kha'Zix, Voidreaver", 'Void Assault', 'Fizz, Trickster', 'Zed, Without a Sound', 'Tail-Cloaked Matriarch', 'Treasure Hoard', 'Pack of Wonders', 'Ezreal, Prodigal Explorer', 'Arcane Shift', 'Bewitching Spirit', 'Ezreal, Prodigy', 'Soulgorger', 'Rift Herald', 'Carrion Dredger', 'Hunting Dog']
competitive += ['Ruined Monastery', 'Kennen, Heart of the Tempest', 'The Harrowing', 'Lightning Rush', 'Illaoi, Prophet of the Great Kraken', 'Seal of Discord', 'Shadows of the Past', 'Tornado Warrior', 'Kennen, Storm of Shuriken', 'Kharox']
competitive += ["Shepherd's Heirloom", 'Fiora, Grand Duelist', 'Riposte', 'Sacrifice', 'Poppy, Paragon', 'Akshan, Mischievous']
competitive += ["Ripper's Bay", 'Diana, Scorn of the Moon', 'Moonfall', 'Mega-Mech', 'Hwei, Brooding Painter', 'Diana, Lunari']
competitive += ['Trapping Grounds', 'Pendulum Blade', 'Trinity Force', 'Skyfall of Areion', 'Lucian, Purifier', 'Relentless Pursuit', 'Noxian Demolitionist']
competitive += ['Blighted Battleaxe', 'Angle Shot', 'Danger Zone', 'Gem Jammer', 'Forecaster', 'Breakneck Mech', 'Rumble, Hotheaded', 'Patched Porobot']
competitive += ['The List', 'Pyke, Bloodharbor Ripper', 'Lost to the Sands', 'Death from Below', 'Amateur Demolitionist', 'Pyke, Dockside Butcher']
competitive += ['Threshold of the Gray', 'Shady Spectacles', 'Deathgrip', 'Viktor, Leader', 'Escaped Grayback', 'Chakram Dancer', 'Dune Devourer']
competitive += ['Veiled Temple', 'Mask of Foresight', 'Poro Snax', 'Seal of Focus', 'Ornn, Fire Below the Mountain', 'Aspiring Engineer', 'Clockwork Keeper', 'Ornn, Blacksmith']
competitive += ['Hall of Legends', "Doran's Shield", 'Eye of the Herald', 'B.F. Sword', 'Azir, Emperor of the Sands', 'Arise!', 'Guards!', 'Azir, Sovereign', 'Ashe, Focused']
competitive += ['The Candlelit Sanctum', 'Concert Poster', "Rek'Sai, Void Burrower", 'Cull the Weak', 'Imperial Decree', 'Smite', 'Blood Rush', 'Lingering Animus', 'Faithful Manufactor', 'Undertitan', 'Mischievous Marai']
competitive += ['Seal of Unity', 'Vanguard Armory', 'Seraphine, Starry-Eyed Songstress', 'Encore', 'Seraphine, Not Alone', 'Jayce, Man of Progress']
competitive += ['Forgotten Monument', 'Energy Conduit', 'LeBlanc, Deceiver', 'Mirror Image', 'Karthus, Eternal', 'LeBlanc, Everywhere at Once', 'Meticulous Restorationist', 'Clocktower Guardian', 'Sprite Queen']
prints = {c["id"]: c for c in gallery}
with (HERE/"catalog.tsv").open(encoding="utf8") as src:
    codes = {r[0]:r[1].split(",")[0] for r in csv.reader(src,delimiter="\t")}
# Some gallery type tags are absent or inconsistent. Use the pinned
# independently checked pool for type, domain and numeric metadata.
with (HERE/"pool.tsv").open(encoding="utf8") as src:
    records = {r[0]:r for r in csv.reader(src,delimiter="\t")}
assert len(set(competitive))==len(competitive)
for name in competitive:
    c=prints[codes[name]]
    row=records[name]
    body = (c.get("text") or {}).get("richText",{}).get("body","")
    assert (body or row[2]=="rune" or name=="Mega-Mech") and c["name"].lower() in name.lower()
    cards.append(dict(name=name,type=row[2].title(),equipment="Equipment" in row[5].split(","),
                      domains=[d.title() for d in row[4].split(",")],
                      effectiveText=body.split("(It has")[0],
                      energy=row[6],power=row[7],might=row[8] or row[9]))
rows = [
    "// Generated by generate.py from the supplied RiftLab research snapshot.",
    "// Effect metadata sha256 " + sha256(effects).hexdigest(),
    "use super::*;",
    "#[rustfmt::skip]",
    f"pub(super) static DEFS: [Def;{len(cards)}] = [",
]
for card in cards:
    text = card["effectiveText"]
    typ = card["type"]
    domain = f'Some(Domain::{card["domains"][0]})' if len(card["domains"]) == 1 and card["domains"][0] in {"Calm","Chaos","Fury","Mind","Order","Body"} else "None"
    flags = dict(unit="Unit" in typ, gear="Gear" in typ, spell="Spell" in typ, equipment=card["equipment"],
                 action="[Action]" in text, reaction="[Reaction]" in text, hidden="[Hidden]" in text)
    # Timing symbols inside granted or activated abilities do not change card speed.
    if card["name"] in {"Jax, Unmatched","Dragonsoul Sage","Energy Conduit","Seal of Unity","Seal of Focus","Seal of Discord","Seal of Insight","Lux, Crownguard","Zed, Without a Sound"}:
        flags.update(reaction=False,action=False)
    fields = [f'name:{json.dumps(card["name"])}', f'domain:{domain}']
    fields += [f"{k}:{card.get(k) or 0}" for k in ("energy","power","might")]
    fields += [f"{k}:{str(v).lower()}" for k,v in flags.items()]
    rows.append("    Def { " + ", ".join(fields) + " },")
rows.append("];")
for key, indices in [("LEGENDS",[str(i) for i,c in enumerate(cards) if records[c["name"]][2]=="legend"]),("MECHS",[str(i) for i,c in enumerate(cards) if "Mech" in records[c["name"]][5].split(",")])]:
    rows.append("#[rustfmt::skip]\npub(super) const "+key+": &[usize] = &["+", ".join(indices)+"];")
for d in ["mind","fury"]:
    domain_ids = [str(i) for i,c in enumerate(cards) if d in records[c["name"]][4].split(",")]
    rows.append("#[rustfmt::skip]\npub(super) const "+d.upper()+"_CARDS: &[usize] = &["+", ".join(domain_ids)+"];")
chaos = [str(i) for i,c in enumerate(cards) if "chaos" in records[c["name"]][4].split(",")]
rows.append("#[rustfmt::skip]\npub(super) const CHAOS_CARDS: &[usize] = &["+", ".join(chaos)+"];")
dragons = [str(i) for i,c in enumerate(cards) if "Dragon" in records[c["name"]][5].split(",")]
rows.append("#[rustfmt::skip]\npub(super) const DRAGONS: &[usize] = &["+", ".join(dragons)+"];")
champions = [str(i) for i,c in enumerate(cards) if records[c["name"]][3]=="champion"]
rows.append("#[rustfmt::skip]\npub(super) const CHAMPIONS: &[usize] = &["+", ".join(champions)+"];")
for name,key,n in [("MAIN","main",39),("CHAMPION","champion",1),("FIELDS","battlefields",3),("SIDE","sideboard",10)]:
    assert len(slots(key)) == n
    rows.append(f"#[rustfmt::skip]\npub(super) const {name}: [usize; {n}] = {slots(key)};")
(HERE / "src/data.rs").write_text("\n".join(rows)+"\n",encoding="utf-8", newline="\n")

