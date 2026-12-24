"""Independent resource receipts for complete-game audits; never used to train.

Costs below are transcribed from the supplied printed cards, CR356--359,
CR430.3, CR811 (Hidden), CR818 (Equip), and FAQ Irelia/Deflect rulings.
This deliberately does not call Game._cost to decide what should be spent.
"""
from collections import Counter

from riftbound_zero.game import Game


# name: (Energy, required Power domain or 'any', amount)
PRINTED_COSTS = {
    "Irelia, Fervent": (5, None, 0), "Boots of Swiftness": (3, None, 0),
    "Edge of Night": (3, None, 0), "Evelynn, Entrancing": (2, None, 0),
    "Guardian Angel": (2, None, 0), "Orianna, Exquisite": (3, None, 0),
    "Scuttle Crab": (2, None, 0), "The Good Stuff": (3, "chaos", 1),
    "Tideturner": (2, None, 0), "Vex, Apathetic": (4, None, 0),
    "Adaptatron": (4, None, 0), "Battle Preparations": (2, None, 0),
    "Charm": (1, "calm", 1), "Defiant Dance": (1, "any", 1),
    "Defy": (1, "calm", 1), "Discipline": (2, None, 0),
    "Find Your Center": (3, None, 0), "Flash": (2, None, 0),
    "Hunker Down": (1, None, 0), "Ride the Wind": (2, "chaos", 1),
    "Twilight Shroud": (1, None, 0), "Abandon": (2, None, 0),
    "Not So Fast": (2, "calm", 1), "Star-Crossed": (3, "chaos", 1),
}
EQUIP_DOMAIN = {"Boots of Swiftness": "chaos", "Edge of Night": "chaos", "Guardian Angel": "calm"}


def expected_cost(game, item):
    name, player = item["name"], item["controller"]
    energy, colored, rainbow = 0, {}, 0
    if item["kind"] in {"permanent", "spell"}:
        energy, domain, amount = PRINTED_COSTS[name]
        if item.get("flow"):
            assert name == "Twilight Shroud"
            energy = 2
        elif item["data"].get("hidden"):
            energy, amount = 0, 0
        if domain == "any":
            rainbow = amount
        elif amount:
            colored[domain] = amount
        if name == "Find Your Center" and game.scores[1-player] >= 5:
            energy = max(0, energy-2)
    elif name == "equip":
        colored[EQUIP_DOMAIN[game.name(item["source"])]] = 1
    elif name == "legend_ready":
        rainbow = 1
    elif name in {"legend_conquer", "temple"}:
        energy = 1
    rainbow += sum(game.card(cid)["owner"] != player and game.name(cid) in {"Irelia, Fervent", "Vex, Apathetic"}
                   for cid in item["targets"])
    return energy, colored, rainbow


class LedgerGame(Game):
    """Observe actual pool debits, including resource production during payment."""
    def __init__(self, *args, **kwargs):
        self.payment_receipts = {}
        self.payment_checks = Counter()
        super().__init__(*args, **kwargs)

    def _ask_payment(self, player, energy, power, rainbow, then):
        for event in then:
            if event["kind"] == "finalize_item":
                item = event["item"]
                expected = expected_cost(self, item)
                assert (energy, {d:n for d,n in power.items() if n}, rainbow) == expected, (item["name"], "cost differs", expected, (energy,power,rainbow))
                key, label = ("item", item["serial"]), item["name"]
            elif event["kind"] == "hide":
                expected = (0, {}, 1)
                assert (energy,power,rainbow) == expected
                key, label = ("hide", event["id"]), "hide"
            else:
                continue
            if key not in self.payment_receipts:
                self.payment_receipts[key] = {"player":player,"initial":dict(self.pools[player]),
                    "produced":{"energy":0,"calm":0,"chaos":0},"cost":expected,"label":label}
        return super()._ask_payment(player, energy, power, rainbow, then)

    def _window_action(self, player, value):
        resource = "energy" if value["type"] == "rune_energy" else self.runes[player][value["index"]]["domain"] if value["type"] == "rune_power" else None
        if resource:
            for receipt in self.payment_receipts.values():
                if receipt["player"] == player:
                    receipt["produced"][resource] += 1
        return super()._window_action(player, value)

    def _check_receipt(self, key):
        receipt = self.payment_receipts.pop(key)
        current = self.pools[receipt["player"]]
        spent = {d:receipt["initial"][d]+receipt["produced"][d]-current[d] for d in current}
        energy, colored, rainbow = receipt["cost"]
        assert all(n>=0 for n in spent.values()), (receipt,spent)
        assert spent["energy"] == energy, (receipt["label"],"energy not spent",spent,receipt)
        assert all(spent[d]>=n for d,n in colored.items()), (receipt["label"],"colored power not spent",spent,receipt)
        assert spent["calm"]+spent["chaos"] == sum(colored.values())+rainbow, (receipt["label"],"power not spent",spent,receipt)
        self.payment_checks[receipt["label"]] += 1

    def _finalize_item(self, item):
        key = ("item", item["serial"])
        paid_abilities={"equip","legend_ready","legend_conquer","temple","hall","tideturner","evelynn_hidden","edge_hidden","adaptatron"}
        if item["kind"] in {"permanent", "spell"} or item["name"] in paid_abilities:
            assert key in self.payment_receipts, (item["name"],"finalized without a payment receipt")
        if key in self.payment_receipts:
            self._check_receipt(key)
        return super()._finalize_item(item)

    def _event(self, event):
        if event["kind"] == "hide":
            key = ("hide",event["id"])
            assert key in self.payment_receipts, "Hid a card without paying"
            self._check_receipt(key)
        return super()._event(event)
