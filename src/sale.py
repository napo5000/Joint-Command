"""Value only the surviving contents of the selected veteran row."""
from decimal import Decimal
import re

from conquest import DEAD, HEX, check
from maintenance import ENTITY, NUM


def _price(raw):
    check(re.fullmatch(NUM,str(raw)),'No sale price available for this unit.')
    return Decimal(str(raw))


def sale_credit(army,index,unit,economy):
    ids=HEX.findall(army.rows[index][2])
    live=set(ids)-{DEAD}
    if not live:
        return Decimal(0)
    # A soldier from a separate linked squad may be operating the equipment.
    # Only this row's chassis can select the scavenged factor.
    vehicles={m[3]:(m[2],'{CapturedByUser}' in part) for part in army.parts
              if (m:=ENTITY.match(part)) and m[1]=='Entity' and m[3] in live}
    captured=any(flag for _,flag in vehicles.values())
    factor=economy.get('scavenged_sell',economy['sell']) if captured else economy['sell']
    price=_price(unit['mp'])
    if DEAD in ids:
        # The displayed price already includes crew, squad discounts and rounding.
        # Never pay for soldiers or equipment lost before the sale.
        slots=list(unit.get('crew_cost',()))
        chassis=dict(unit.get('vehicles',()))
        for pos in sorted(chassis):
            slots.insert(pos,None)
        check(len(slots)==len(ids),'Cannot value a squad with missing members.')
        for pos,member in enumerate(ids):
            if member==DEAD:
                cost=(economy.get('chassis_mp',{}).get(chassis[pos])
                      if pos in chassis else slots[pos])
                missing=_price(cost)
                check(missing>0,'Cannot value a squad with missing members.')
                price-=missing
            elif pos in chassis:
                check(member in vehicles and vehicles[member][0].casefold()==chassis[pos].casefold(),
                      'Cannot identify the surviving vehicle.')
            else:
                check(member not in vehicles,'Cannot identify the surviving crew.')
    return max(Decimal(0),price)*_price(factor)
