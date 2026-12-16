"""Plans use observed prices, inventory stacks, and reserved fare, never resale prices."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Item:
    id: int
    name: str
    price: int
    limit: int
    protected: bool = True
    healing: int = 0


def supply_defaults(level):
    if level <= 6:
        return {"Apple": 10}, 80
    if level <= 8:
        return {"Apple": 10, "Red Potion": 5}, 200
    return {"Apple": 10, "Red Potion": 10}, 300


def purchase_plan(catalog, stacks, targets, mesos, reserve, money_limit):
    if min(mesos,reserve,money_limit) < 0:
        raise ValueError("Negative money bound")
    budget = min(max(0,mesos-reserve),money_limit)
    result = []
    for identifier,target in targets.items():
        item = catalog[identifier]
        if type(target) is not int or target < 0 or item.price <= 0 or item.limit <= 0:
            raise ValueError("Unverified price, quantity or limit")
        needed = max(0,target-sum(q for i,q in stacks if i == identifier))
        count = min(needed,budget//item.price)
        budget -= count*item.price
        cap = min(item.limit,100) if item.name.casefold() == "lemon" else item.limit
        while count:
            batch = min(count,cap)
            result.append((identifier,batch,item.price))
            count -= batch
    satisfied = all(sum(q for i,q in stacks if i == k)+sum(q for i,q,_ in result if i == k) >= v for k,v in targets.items())
    return result, "supplied" if satisfied else "budget recovery near Amherst"


def sale_plan(catalog, stacks, rules, approved_protected=frozenset()):
    """Return per-slot quantities: one-item and partial-stack sales are explicit."""
    result=[]
    for identifier,target in rules.items():
        if identifier not in catalog:
            raise ValueError("Unknown item cannot be sold")
        if catalog[identifier].protected and identifier not in approved_protected:
            raise ValueError("Protected item requires explicit configured approval")
        if target != "all" and (type(target) is not int or target < 1):
            raise ValueError("Invalid sale amount")
        remaining = sum(q for i,q in stacks if i==identifier) if target == "all" else target
        for slot,(item,quantity) in enumerate(stacks):
            if item==identifier and remaining:
                quantity=min(quantity,remaining)
                result.append((slot,identifier,quantity))
                remaining-=quantity
    return result


def verify_shop_selection(shop, npc, item, quantity, price, limit):
    if (shop.get("npc") != npc or shop.get("tab") != "All" or
            shop.get("selected") != item or shop.get("quantity") != quantity or
            shop.get("price") != price or not 1 <= quantity <= limit):
        raise ValueError("Shop/All tab/item/quantity/price readback mismatch")
