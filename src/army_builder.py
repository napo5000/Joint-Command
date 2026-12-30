"""Transactional edits to a personal roster. No map or game controls."""
from copy import copy, deepcopy
from decimal import Decimal
import re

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
        self.units=faction['units'].copy()
        self.sharing=False
        from capacity import shared_unit
        for key,_,_ in local.army.rows:
            if key not in self.units and (spec:=shared_unit(catalog,key)):
                self.units[key]=spec
        self.tech=faction['tech']
        self.skipped=faction['skipped']
        # Only charge RP for usable units, campaign upgrades and their prerequisites.
        # A missing unit can still connect a valid branch of a mod's research tree.
        useful={k for k,u in self.units.items() if testing or 'sp' not in u}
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
        result=set(re.findall(r'\{"([^"]+)"\}',self.info.get('unlockedResearch','')))
        result.update(self.units.keys()-self.tech.keys())
        result.update('reinforcement_stage_'+str(s) for _,s,_ in self.army.rows if 2<=s<=5)
        while True:
            free={k for k,t in self.tech.items() if k not in self.unavailable and not Decimal(t['rp'])
                  and not k.startswith('reinforcement_stage_') and set(t['requires'])<=result}
            if free<=result:
                return result
            result.update(free)

    def path(self,name):
        return self.research_plan([name])

    def research_plan(self,names):
        done=self.known()
        order=[]
        def visit(key,parents):
            if key in done:
                return
            check(key not in self.unavailable,'Unavailable for recruitment with these rules: '+key)
            check(key in self.tech and key not in parents,'Unresolved research prerequisite '+key)
            for req in self.tech[key]['requires']:
                visit(req,parents|{key})
            done.add(key)
            order.append(key)
        for name in names:
            visit(name,set())
        return order,sum((Decimal(self.tech[k]['rp']) for k in order),Decimal(0))

    def research(self,name):
        order,cost=self.research_plan([name] if isinstance(name,str) else name)
        check(order,'Already researched.')
        check(cost<=Decimal(self.info['rp']),'Not enough RP for the research path.')
        self.checkpoint()
        self.info['rp']=amount(Decimal(self.info['rp'])-cost)
        entries=[self.info.get('unlockedResearch','')]+['{"'+k+'"}' for k in order]
        self.info['unlockedResearch']='\r\n\t\t'.join(filter(None,entries))

    def used(self,stage=None,omit=None):
        """Count catalogued CP. Unpriced captures can be kept in reserve only."""
        total=0
        for i,(key,wave,ids) in enumerate(self.army.rows):
            if i==omit or stage is not None and stage!=wave:
                continue
            unit=self.units.get(key)
            if unit is None or wave==6 and 'sp' not in unit:
                continue
            total+=unit['cp']
        return total

    def fits(self,key,stage,omit=None):
        check(key in self.units,'Unsupported unit '+key)
        if 'sp' in self.units[key]:
            check(self.testing,'Support is preview-only online. Joint battles do not yet transfer special call-ins.')
            check(stage in (0,6),'Place support in the star stage.')
            cp=self.units[key]['cp']
            if stage:
                check(self.used(6,omit)+cp<=self.economy['special'],'Support CP limit exceeded.')
            check(self.used(None,omit)+cp<=self.economy['total'],'Army CP limit exceeded.')
            return
        check(0<=stage<=5,'Select reserve or stage I–V.')
        cp=self.units[key]['cp']
        if stage:
            check(stage==1 or 'reinforcement_stage_'+str(stage) in self.known(),'Research this stage first.')
            check(self.used(stage,omit)+cp<=self.economy['caps'][stage-1],'Stage CP limit exceeded.')
        if omit is None:
            check(self.used()+cp<=self.economy['total'],'Army CP limit exceeded.')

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

    def recruit(self,key,stage):
        check(not self.units.get(key,{}).get('owned_only'),'This unit is unavailable for recruitment.')
        self.fits(key,stage)
        check(key in self.known(),'Research this unit first.')
        spec=self.units[key]
        currency='sp' if 'sp' in spec else 'mp'
        balance=Decimal(self.info[currency])-Decimal(spec[currency])
        check(balance>=0,'Not enough '+currency.upper()+'.')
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

    def reinforce(self,index,apply=False):
        key,stage,raw=self.army.rows[index]
        spec=self.units.get(key)
        check(spec and stage!=6,'No replacement roster available.')
        slots=list(zip(spec['crew'],spec['crew_cost'],strict=True))
        for position,_ in spec['vehicles']:
            slots.insert(position,None)
        ids=HEX.findall(raw)
        check(len(ids)==len(slots),'Squad composition has changed. Cannot identify casualties.')
        lost=[i for i,member in enumerate(ids) if member==DEAD and slots[i]]
        check(lost,'No missing personnel in this squad.')
        price=sum(Decimal(slots[i][1]) for i in lost)
        if apply:
            balance=Decimal(self.info['mp'])-price
            check(balance>=0,'Not enough MP for replacements.')
            members,records=self.new_entities([('Human',slots[i][0]) for i in lost])
            for i,member in zip(lost,members,strict=True):
                ids[i]=member
            draft=deepcopy(self.army)
            draft.rows[index]=(key,stage,' '+' '.join(ids))
            draft.parts=records+draft.parts
            draft.validate()
            self.checkpoint()
            self.draft.army=draft
            self.info['mp']=amount(balance)
        return price

    def move(self,index,stage):
        group=self.army.group(index)
        previous=self.army.rows
        check(self.testing or all(previous[i][1]!=6 for i in group),'Special call-ins stay in their original slot.')
        if all(previous[i][1]==stage for i in group):
            return
        moved=previous.copy()
        for i in group:
            key,_,ids=previous[i]
            moved[i]=(key,stage,ids)
        if stage:
            # Check research against the current roster. A proposed stage
            # must not count as evidence that it has already been unlocked.
            for i in group:
                check(refs(moved[i][2]),'No surviving members. Reinforce or release this squad.')
                self.fits(moved[i][0],stage,i)
            if len(group)>1:
                extra=sum(self.units[previous[i][0]]['cp'] for i in group if previous[i][1]!=stage)
                cap=self.economy['special'] if stage==6 else self.economy['caps'][stage-1]
                check(self.used(stage)+extra<=cap,'Stage CP limit exceeded.')
        self.checkpoint()
        self.army.rows=moved

    def refund(self,index):
        key,stage,ids=self.army.rows[index]
        if 'sp' in self.units.get(key,{}):
            check(self.testing,'Existing support is preserved.')
            return Decimal(self.units[key]['sp'])
        check(stage!=6 and key in self.units,'No sale price available for this unit.')
        check(DEAD not in HEX.findall(ids),'Cannot value a squad with missing members.')
        return Decimal(self.units[key]['mp'])*Decimal(self.economy['sell'])

    def _remove(self,index):
        # A captured vehicle can have a separate crew row. Break its seating
        # links only on dismissal, keeping the other row and its equipment.
        index=range(len(self.army.rows))[index]
        removed=refs(self.army.rows[index][2])
        source=copy(self.army)
        source.parts=[part for part in self.army.parts
                      if not (part.startswith('{Link ') and refs(part) & removed)]
        kept=source.subset([None if i==index else row[1] for i,row in enumerate(source.rows)])
        self.checkpoint()
        self.draft.army=kept

    def releasable(self,index):
        key,stage,ids=self.army.rows[index]
        return (stage!=6 and 'sp' not in self.units.get(key,{})
                and (key not in self.units or DEAD in HEX.findall(ids)))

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
        """Top up existing loose ammo stacks. Keep captured gear and loaded weapons."""
        rate=self.economy['ammo_rate']
        check(rate is not None,'The host uses an unsupported ammo cost rule.')
        ids=set().union(*(refs(self.army.rows[i][2]) for i in indices))
        humans={HEX.search(p)[0] for p in self.army.parts if p.startswith('{Human ')}
        cost=Decimal(0)
        def refill(match):
            nonlocal cost
            ammo=self.ammo.get(' '.join(re.findall(r'"([^"]+)"',match[1])))
            if not ammo or ammo[0]<=int(match[2]):
                return match[0]
            cost+=Decimal(ammo[1])*(ammo[0]-int(match[2]))*Decimal(rate)/1000
            return match[1]+str(ammo[0])
        parts=[]
        for part in self.army.parts:
            if part.startswith('{Inventory ') and HEX.search(part)[0] in ids & humans:
                part=re.sub(r'(\{item (?:"[^"]+"\s+)+)(\d+)(?=\s+\{cell )',refill,part)
            parts.append(part)
        check(cost>0,'No partially filled infantry ammo stacks found.')
        if apply:
            balance=Decimal(self.info['ap'])-cost
            check(balance>=0,'Not enough ammo points.')
            self.checkpoint()
            self.info['ap']=amount(balance)
            self.army.parts=parts
        return cost

    def validate(self,ready=True):
        check(not ready or any(s==1 for _,s,_ in self.army.rows),'Place at least one squad in stage I.')
        check(self.used()<=self.economy['total'],'Army CP limit exceeded.')
        for i,cap in enumerate(self.economy['caps'],1):
            check(self.used(i)<=cap,'Stage '+str(i)+' exceeds its CP limit.')
        if ready:
            for key,stage,ids in self.army.rows:
                check(stage in (0,6) or key in self.units,'Unknown CP for '+key+'. Move it to reserve before readying up.')
                check(stage in (0,6) or refs(ids),'No survivors in '+key+'. Reinforce it or move it to reserve.')
        self.army.validate()

    def save(self,backups,ready=True):
        self.validate(ready)
        return replace(self.local,self.draft,backups)
