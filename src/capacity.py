"""Shared battle limits and each commander's independent online allowance."""

from decimal import Decimal, ROUND_DOWN
from math import isfinite

COMMANDERS = 2  # Default for existing campaigns and two-player manifests.
_STAGES = ('I', 'II', 'III', 'IV', 'V')
MICRO = Decimal('0.000001')


def commander_count(value):
    if type(value) is not int or not 2 <= value <= 4:
        raise ValueError('Choose 2, 3 or 4 commanders.')
    return value


def guest_share(balance, commanders):
    """A repeating third leaves the rounding remainder with the host."""
    value = Decimal(balance)
    if not value.is_finite() or value < 0:
        raise ValueError('Cannot share an invalid balance.')
    part = value / commander_count(commanders)
    if commanders == 3 and part.as_tuple().exponent < -6:
        part = part.quantize(MICRO,rounding=ROUND_DOWN)
    return part


def reward_shares(delta, balances):
    """Carry the previous division's rounding remainder into this reward."""
    count=len(balances)
    share=guest_share(delta,count)
    if count==3 and delta:
        # Both guests receive identical thirds, truncated to six places. The
        # host holds 0, 1 or 2 extra micro-points. Recover only that common
        # difference, ignoring independent purchases at coarser precision.
        differences=[balances[0]-balance for balance in balances[1:]]
        residuals={d-d.quantize(MICRO.scaleb(1)) for d in differences}
        if len(residuals)==1:
            carry=residuals.pop()
            if 0<carry<=2*MICRO:
                corrected=guest_share(delta+carry,count)
                if 2*corrected<=delta:
                    share=corrected
    return [delta-(count-1)*share]+[share]*(count-1)


def unit_cp(unit, name):
    """Read the decimal spelling of a JSON number before doing arithmetic."""
    cp = unit.get('cp')
    bonus = unit.get('command_bonus')
    if (type(cp) not in (int, float) or (type(cp) is float and not isfinite(cp))
            or (cp < 0 and (type(bonus) not in (int, float) or bonus != -cp))):
        raise ValueError(f'{name} has an invalid CP cost. Check the host catalog.')
    return Decimal(str(cp))


def within_cp(economy, used, stage=None):
    """Compare against the undivided team cap to avoid rounded thirds."""
    team = economy.get('team_cp')
    limits = team or economy
    count = economy.get('commanders', COMMANDERS) if team else 1
    if stage is None:
        cap = limits['total']
    elif stage == 6:
        cap = limits.get('special', 0)
    elif 1 <= stage <= len(limits['caps']):
        cap = limits['caps'][stage-1]
    else:
        return False
    return Decimal(str(used)) * count <= Decimal(str(cap))


def display_cp(value):
    """Keep every cost digit, including prices smaller than one thousandth."""
    if value == '?':
        return value
    text = format(Decimal(str(value)), 'f')
    return text.rstrip('0').rstrip('.') if '.' in text else text


def display_points(value):
    """Fit recurring shares into the UI without rounding up spendable points."""
    # Fractional CP caps are JSON numbers. Preserve short terminating shares
    # (e.g. 5.125 / 4), while keeping the existing compact resource display.
    text=display_cp(value) if type(value) is float else str(value)
    whole,_,fraction=text.partition('.')
    fraction=fraction.rstrip('0')
    if len(fraction)>(8 if type(value) is float else 3):
        places=2
        if type(value) is float and whole=='0':
            places+=len(fraction)-len(fraction.lstrip('0'))
        fraction=fraction[:places].rstrip('0')
    return whole+'.'+fraction if fraction else whole


def reserved(grant):
    """Each client gets one share. The host reserves all client shares."""
    if not grant:
        return {}
    guests = commander_count(grant.get('commanders', COMMANDERS)) - 1
    return {k: Decimal(v)*guests for k,v in grant.items() if k!='commanders'}


def online_rules(rules, commanders=None):
    """Derive equal shares from the active resource tier, even on repeated syncs."""
    base = rules['economy']
    commanders = commander_count(base.get('commanders',COMMANDERS) if commanders is None else commanders)
    team = base.get('team_cp') or {k: base[k] for k in ('caps', 'total', 'special') if k in base}
    if not 1 <= len(team['caps']) <= len(_STAGES):
        raise ValueError('Invalid campaign stages or commander count.')
    def share(value):
        if type(value) not in (int, float) or value < 0 or (type(value) is float and not isfinite(value)):
            raise ValueError('Invalid campaign CP limit.')
        # JSON-compatible preview. Admission uses the original team limit.
        part = Decimal(str(value)) / commanders
        return int(part) if part == int(part) else float(part)
    economy = dict(base, team_cp=team, caps=[share(cp) for cp in team['caps']], total=share(team['total']))
    if commanders != COMMANDERS:
        economy['commanders']=commanders
    else:
        economy.pop('commanders',None)
    if 'special' in team:
        economy['special']=share(team['special'])
    return dict(rules, economy=economy)


def validate_pair(host, guest, rules):
    """Check both complete armies before combining their numbered stages."""
    validate_party(host,[guest],rules)


def validate_party(host, guests, rules):
    count=commander_count(len(guests)+1)
    players=[('Host',host)]
    players.extend(('Ally' if count==2 else f'P{i}',guest) for i,guest in enumerate(guests,2))
    _validate(players,rules,count)


def host_warning(host,rules,grant):
    """Show saved planning conflicts even before the ally sends a roster."""
    issues=[]
    try:
        _validate((('Host',host),),rules,(grant or {}).get('commanders'))
    except ValueError as exc:
        issues.append(str(exc).replace(' CP. The limit is ','/').split('. ')[0])
    for key,amount in reserved(grant).items():
        if Decimal(host.info[key])<amount:
            issues.append(f'Short {amount-Decimal(host.info[key])} {key.upper()}')
    return ' | '.join(issues)


def shared_unit(rules,key):
    """Only use a foreign definition when the active catalog agrees on it."""
    choices=[f['units'][key] for f in rules['factions'].values() if key in f['units']]
    if key in rules.get('captures',{}):
        choices.append(rules['captures'][key])
    if choices and 'sp' not in choices[0] and not choices[0].get('offmap') and all(u==choices[0] for u in choices):
        return dict(choices[0],owned_only=True)


def _validate(players,rules,commanders=None):
    from conquest import refs
    limits = online_rules(rules,commanders)['economy']
    for player, save in players:
        faction = save.info['army']
        if faction not in rules['factions']:
            raise ValueError(f'{player} faction {faction} is missing from the host catalog.')
        units = rules['factions'][faction]['units']
        stages = [0] * len(limits['caps'])
        total = 0
        for name, stage, ids in save.army.rows:
            if not 0 <= stage <= 6:
                raise ValueError(f'{player} unit {name} is in an unsupported stage.')
            if len(stages) < stage < 6:
                raise ValueError(f'{player} stage {_STAGES[stage-1]} is unavailable. Move {name} to reserve.')
            if 1 <= stage <= 5 and not refs(ids):
                raise ValueError(f'{player} unit {name} has no survivors. Reinforce it or move it to reserve.')
            unit = units.get(name) or shared_unit(rules,name)
            if unit and unit.get('offmap') and 1 <= stage <= 5:
                raise ValueError(f'{player} unit {name} is an off-map action. Move it to reserve.')
            if unit is None and player=='Host':
                costs=rules.get('host_cp',{}).get(faction,{})
                if name in costs:
                    unit={'cp':costs[name]}
            if unit is None:
                # Reserves and special call-ins stay out of the combined battle.
                if stage in (0, 6):
                    continue
                raise ValueError(f'{player} stage {_STAGES[stage-1]} has unknown CP for {name}. '
                                 'Move it to reserve before preparing co-op.')
            cp = unit_cp(unit, f'{player} unit {name}')
            total += cp
            if 1 <= stage <= 5:
                stages[stage-1] += cp
        for stage, (used, cap) in enumerate(zip(stages, limits['caps'], strict=True), 1):
            label = _STAGES[stage-1]
            if not within_cp(limits, used, stage):
                raise ValueError(f'{player} stage {label} uses {display_cp(used)} CP. The limit is {display_points(cap)} CP. '
                                 'Move units to another stage or reserve.')
        if not within_cp(limits, total):
            raise ValueError(f'{player} army uses {display_cp(total)} CP including reserves. '
                             f"The limit is {display_points(limits['total'])} CP. Dismiss units to free up CP.")
