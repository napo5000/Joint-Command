"""Transactional edits to a personal roster. No map or game controls."""
from copy import copy, deepcopy
from decimal import Decimal
import re

from capacity import shared_unit, unit_cp, within_cp
from conquest import Army, MID, HEX, DEAD, refs, check
from slots import replace


def amount(value):
    return format(value.normalize(),'f')


def label(name):
    return re.sub(r'^(squad_|single_)|_con$','',name.split('(')[0]).replace('_',' ').title()


class Builder:
    def __init__(self,local,catalog,testing=False):
        self.testing=testing
        self.local=local
        self.draft=copy(local)
        self.draft.info=local.info.copy()
        self.draft.army=deepcopy(local.army)
        self.economy=catalog['economy']
        self.ammo=catalog['ammo']
        faction=catalog['factions'].get(local.info['army'])
        check(faction,'This faction is unavailable with the host’s rules.')
        self.units={k:u for k,u in faction['units'].items() if not u.get('offmap')}
        self.sharing=False
        for key,_,_ in local.army.rows:
            if key not in self.units and (spec:=shared_unit(catalog,key)):
                self.units[key]=spec
        self.tech=faction['tech']
        self.skipped=faction['skipped']
        # Only charge RP for usable units, campaign upgrades and their prerequisites.
        # A missing unit can still connect a valid branch of a mod's research tree.
        useful={k for k,u in self.units.items() if not u.get('owned_only') and (testing or 'sp' not in u)}
        useful.update(k for k,t in self.tech.items() if t.get('upgrade') or
                      k.startswith(('reinforcement_stage_','defense_level_')))
        pending=list(useful)
        while pending:
            for req in self.tech.get(pending.pop(),{}).get('requires',[]):
                if req not in useful:
                    useful.add(req)
                    pending.append(req)
        self.unavailable=self.tech.keys()-useful
        self.history=[]
        self.version=0

    @property
    def army(self):
        return self.draft.army

    @property
    def info(self):
        return self.draft.info

    def checkpoint(self):
        check(not self.sharing,'Waiting for squad delivery. Retry the share to confirm it.')
        self.version+=1
        self.history.append((self.info.copy(),self.army.rows.copy(),self.army.parts.copy()))
        self.history=self.history[-50:]

    def undo(self):
        check(not self.sharing,'Waiting for squad delivery.')
        check(self.history,'No changes to undo.')
        self.version+=1
        self.draft.info,self.army.rows,self.army.parts=self.history.pop()

    def known(self):
        from research_rules import unlocked
        return unlocked(self.tech,self.unavailable,self.units,self.army.rows,
                        self.info.get('unlockedResearch',''))

    def path(self,name):
        return self.research_plan([name])

    def research_plan(self,names):
        from research_rules import plan
        return plan(self.tech,self.unavailable,self.known(),names)

    def research(self,name):
        order,cost=self.research_plan([name] if isinstance(name,str) else name)
        check(order,'Already researched.')
        check(cost<=Decimal(self.info['rp']),'Not enough RP for the research path.')
        self.checkpoint()
        self.info['rp']=amount(Decimal(self.info['rp'])-cost)
        entries=[self.info.get('unlockedResearch','')]+['{"'+k+'"}' for k in order]
        self.info['unlockedResearch']='\r\n\t\t'.join(filter(None,entries))

    def used(self,stage=None,omit=None):
        """Count a specific slot or the numbered stages sent into battle."""
        total=0
        for i,(key,wave,ids) in enumerate(self.army.rows):
            if i==omit or (wave in (0,6) if stage is None else stage!=wave):
                continue
            unit=self.units.get(key)
            if unit is None or wave==6 and 'sp' not in unit:
                continue
            total+=unit_cp(unit,key)
        return total

    def fits(self,key,stage,omit=None):
        check(key in self.units,'Unsupported unit '+key)
        cp=unit_cp(self.units[key],key)
        if 'sp' in self.units[key]:
            check(self.testing,'Support is preview-only online. Joint battles do not yet transfer special call-ins.')
            check(stage in (0,6),'Place support in the star stage.')
            if stage:
                check(within_cp(self.economy,self.used(6,omit)+cp,6),'Support CP limit exceeded.')
            return
        check(0<=stage<=len(self.economy['caps']),'Select reserve or an available stage.')
        if stage:
            check(stage==1 or 'reinforcement_stage_'+str(stage) in self.known(),'Research this stage first.')
            check(within_cp(self.economy,self.used(stage,omit)+cp,stage),'Stage CP limit exceeded.')
            check(within_cp(self.economy,self.used(None,omit)+cp),'Army CP limit exceeded.')

    def new_entities(self,entries):
        scene=self.army.text()
        taken=refs(scene)
        ids=iter(hex(i) for i in range(0x8000,0xffff) if hex(i) not in taken)
        mid=max(map(int,MID.findall(scene)),default=0)
        members=[]
        records=[]
        # New entities use the installed breed/vehicle defaults. Never synthesize
        # inventory overrides for new soldiers or clear a returning unit's items.
        for kind,breed in entries:
            code=next(ids,None)
            check(code,'No free unit IDs.')
            mid+=1
            members.append(code)
            extra='{FsmState "stand_noaim"}' if kind=='Human' else ''
            records.append('{%s "%s" %s {Position 0 0} {TexMod "auto"} {SpawnedInFog} {Player 0} {MID %d} %s}'%
                           (kind,breed,code,mid,extra))
        return members,records

    def recruitment_cost(self,key):
        """Return the displayed price, resource and exact balance after purchase."""
        spec=self.units[key]
        currency='sp' if 'sp' in spec else 'mp'
        price=str(spec[currency])
        return price,currency,Decimal(self.info[currency])-Decimal(price)

    def recruit(self,key,stage):
        check(not self.units.get(key,{}).get('owned_only'),'This unit is unavailable for recruitment.')
        self.fits(key,stage)
        check(key in self.known(),'Research this unit first.')
        spec=self.units[key]
        _,currency,balance=self.recruitment_cost(key)
        if balance<0:
            raise ValueError(f'Not enough {currency.upper()}. You need {amount(-balance)} more.')
        entries=[('Human',p) for p in spec['crew']]
        for index,vehicle in spec['vehicles']:
            entries.insert(index,('Entity',vehicle))
        members,records=self.new_entities(entries)
        addition=Army()
        addition.rows=[(key,stage,' '+' '.join(members))]
        addition.parts=records
        combined=self.army.combine(addition)
        self.checkpoint()
        self.draft.army=combined
        self.info[currency]=amount(balance)

    def _replacements(self,index,budget=None):
        key,stage,raw=self.army.rows[index]
        ids=HEX.findall(raw)
        if stage==6 or DEAD not in ids:
            return 0,[]
        spec=self.units.get(key)
        check(spec,'No replacement roster available for '+label(key)+'.')
        slots=list(zip(spec['crew'],spec['crew_cost'],strict=True))
        for position,_ in spec['vehicles']:
            slots.insert(position,None)
        check(len(ids)==len(slots),'Squad composition has changed. Cannot identify casualties.')
        lost=[i for i,member in enumerate(ids) if member==DEAD and slots[i]]
        if not lost:
            return 0,[]
        from replacement_crew import replacements
        price,recruits=replacements(self,spec,ids,slots,lost)
        entries=list(zip(lost,recruits,strict=True))
        if budget is None or price<=budget:
            return price,entries
        # The resolved roster includes local crew prices for captured guns.
        # Fill as many whole seats as possible, keeping the saved slot indices.
        picked=[]
        price=Decimal(0)
        for pos,entry in sorted(entries,key=lambda pair:Decimal(str(slots[pair[0]][1]))):
            cost=Decimal(str(slots[pos][1]))
            if price+cost>budget:
                break
            picked.append((pos,entry))
            price+=cost
        return price,picked

    def _apply_restoration(self,mp,ap,parts,casualties):
        balances={key:Decimal(self.info[key])-cost for key,cost in [('mp',mp),('ap',ap)] if cost}
        for key,value in balances.items():
            check(value>=0,f'Not enough {key.upper()}. You need {amount(-value)} more.')
        draft=copy(self.army)
        draft.rows=self.army.rows.copy()
        draft.parts=parts
        if casualties:
            members,records=self.new_entities([entry for _,slots in casualties for _,entry in slots])
            replacements=iter(members)
            for index,slots in casualties:
                key,stage,raw=draft.rows[index]
                ids=HEX.findall(raw)
                for position,_ in slots:
                    ids[position]=next(replacements)
                draft.rows[index]=(key,stage,' '+' '.join(ids))
            draft.parts=records+draft.parts
        draft.validate()
        self.checkpoint()
        self.draft.army=draft
        self.info.update({key:amount(value) for key,value in balances.items()})

    def reinforce(self,index,apply=False):
        price,slots=self._replacements(index)
        check(slots,'No missing personnel in this squad.')
        if apply:
            self._apply_restoration(price,0,self.army.parts,[(index,slots)])
        return price

    def _restoration(self,indices,apply,issues):
        from maintenance import repair_parts,resupply
        indices=tuple(dict.fromkeys(indices))
        casualties=[]
        money=Decimal(self.info['mp']) if apply else None
        supply=Decimal(self.info['ap']) if apply else None
        crew=Decimal(0)
        for i in indices:
            try:
                price,slots=self._replacements(i,money-crew if apply else None)
            except ValueError as exc:
                # An unknown breed must not block known ammo or other cards.
                if issues is None:
                    raise
                issues.append(str(exc))
                continue
            if slots:
                casualties.append((i,slots))
                crew+=price
        budgets=(money-crew,supply) if apply else None
        (mp,ap),parts=repair_parts(self.army,indices,self.economy,allow_empty=True,budgets=budgets)
        mp+=crew
        repaired=copy(self.army)
        repaired.parts=parts
        ammo,parts=resupply(repaired,indices,self.economy,self.ammo,allow_empty=True,
                            budget=supply-ap if apply else None)
        ap+=ammo
        return (mp,ap),parts,casualties

    def resupply_quote(self,indices,issues):
        """None means no work. A zero price can still restore worn components."""
        price,parts,casualties=self._restoration(indices,False,issues)
        return price if casualties or parts!=self.army.parts else None

    def resupply(self,indices,apply=False,*,issues=None):
        """Quote full restoration or buy affordable crew, repairs and rounds in one edit."""
        (mp,ap),parts,casualties=self._restoration(indices,apply,issues)
        if apply and (casualties or parts!=self.army.parts):
            self._apply_restoration(mp,ap,parts,casualties)
        return mp,ap

    def move(self,index,stage):
        index=range(len(self.army.rows))[index]
        key,previous,ids=self.army.rows[index]
        check(self.testing or previous!=6,'Special call-ins stay in their original slot.')
        if previous==stage:
            return
        if stage:
            check(refs(ids),'No surviving members. Resupply or sell this squad.')
            self.fits(key,stage,index)
        # A soldier can finish a battle operating another card's gun. Move
        # only the selected card, preserving seats occupied by its own crew.
        moved=self.army.separate(index)
        check(len(moved.group(index))==1,'Cannot safely detach this unit from its linked equipment.')
        moved.rows=self.army.rows.copy()
        moved.rows[index]=(key,stage,ids)
        self.checkpoint()
        self.draft.army=moved

    def refund(self,index):
        key,stage,ids=self.army.rows[index]
        unit=self.units.get(key,{})
        if 'sp' in unit:
            check(self.testing,'Existing support is preserved.')
            return Decimal(unit['sp'])
        check(stage!=6 and unit.get('mp') is not None,'No sale price available for this unit.')
        from sale import sale_credit
        return sale_credit(self.army,index,unit,self.economy)

    def _remove(self,index):
        # Keep any visiting soldiers and their equipment in the army.
        index=range(len(self.army.rows))[index]
        source=self.army.separate(index)
        kept=source.subset([None if i==index else row[1] for i,row in enumerate(source.rows)])
        self.checkpoint()
        self.draft.army=kept

    def releasable(self,index):
        key,stage,_=self.army.rows[index]
        if stage==6 or 'sp' in self.units.get(key,{}):
            return False
        try:
            return not self.refund(index)
        except ValueError:
            return True

    def release(self,index):
        check(self.releasable(index),'Only unpriced or damaged units can be released without a refund.')
        self._remove(index)

    def dismiss(self,index):
        credit=self.refund(index)
        key=self.army.rows[index][0]
        self._remove(index)
        currency='sp' if 'sp' in self.units[key] else 'mp'
        self.info[currency]=amount(Decimal(self.info[currency])+credit)

    def supplies(self,indices,apply=False):
        from maintenance import resupply
        cost,parts=resupply(self.army,indices,self.economy,self.ammo)
        if apply:
            balance=Decimal(self.info['ap'])-cost
            check(balance>=0,'Not enough ammo points.')
            self.checkpoint()
            self.info['ap']=amount(balance)
            self.army.parts=parts
        return cost

    def repair(self,indices,apply=False):
        from maintenance import repair_parts
        (mp,ap),parts=repair_parts(self.army,indices,self.economy)
        if apply:
            money=Decimal(self.info['mp'])-mp
            ammo=Decimal(self.info['ap'])-ap
            check(money>=0 and ammo>=0,'Not enough MP or AP for repairs.')
            self.checkpoint()
            self.info.update(mp=amount(money),ap=amount(ammo))
            self.army.parts=parts
        return mp,ap

    def validate(self,ready=True):
        check(not ready or any(s==1 for _,s,_ in self.army.rows),'Place at least one squad in stage I.')
        check(within_cp(self.economy,self.used()),'Army CP limit exceeded.')
        check(all(stage==6 or 0<=stage<=len(self.economy['caps']) for _,stage,_ in self.army.rows),
              'Move units from unavailable stages to reserve.')
        for i in range(1,len(self.economy['caps'])+1):
            check(within_cp(self.economy,self.used(i),i),'Stage '+str(i)+' exceeds its CP limit.')
        if ready:
            for key,stage,ids in self.army.rows:
                check(stage in (0,6) or key in self.units,'Unknown CP for '+key+'. Move it to reserve before readying up.')
                check(stage in (0,6) or refs(ids),'No survivors in '+key+'. Reinforce it or move it to reserve.')
        self.army.validate()

    def save(self,backups,ready=True):
        self.validate(ready)
        return replace(self.local,self.draft,backups)
