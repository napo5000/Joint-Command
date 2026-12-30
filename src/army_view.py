"""Bind GoH's page, overview and unit inspector to the co-op army editor."""
from xml.etree import ElementTree as ET
from campaign_layout import read_view, resource
from campaign_labels import menu_labels
from goh_layout import Layout, flag, number
from goh_controls import caption, decoration, text_style
from menu_material import artwork
from planner_theme import VIEW

PAGE = 'layout/pagedynamiccampaign.xml'
LIBRARY = 'layout/views/multiplayerlibraryview.xml'
SCALE = 1.5  # GoH 2560x1440 logical layout -> builder's 3840x2160 drawing surface
GRID = {'store':'reinforcements_tabs', 'army':'veterans', 'stage':'stage_container'}
# The game supplies these from its runtime dialog classes, not the XML.
INTRINSIC = {
    'battles_played':(166,35), 'army_score':(166,23),
    'battles_won':(165,20), 'battles_lost':(165,20),
    'own_flag':(84,35), 'enemy_flag':(84,35),
    'available_mp':(80,32), 'available_sp':(46,32), 'available_rp':(46,32),
    'available_ap':(80,32), 'available_cp':(83,32), 'available_stage_cp':(90,32),
    'btn_buy_reinforcements':(175,32), 'btn_open_research':(140,32),
    'btn_resupply_all_veterans':(130,32), 'btn_resupply_veterans':(103,32),
    'btn_sell_veterans':(185,32), 'btn_unstage_veterans':(130,32),
    'btn_stage_veterans':(110,32), 'jc_share':(144,32), 'jc_repair':(100,32),
    'jc_reinforce':(122,32), 'jc_deploy':(110,32),
    'unit_title':(360,52), 'entry_title':(860,48),
    'hint_stage':(280,45), 'hint_veterans':(280,45),
    'btn_save':(200,42), 'btn_start':(130,42), 'btn_open_progress':(130,42),
}
ACTIONS = {
    'Research tree':'btn_open_research', 'Recruit':'btn_buy_reinforcements',
    'Resupply all':'btn_resupply_all_veterans', 'Resupply':'btn_resupply_veterans',
    'Repair':'jc_repair', 'Reinforce':'jc_reinforce', 'Share unit':'jc_share',
    'Retry share':'jc_share', 'Dismiss':'btn_sell_veterans', 'Release':'btn_sell_veterans',
    'Undeploy':'btn_unstage_veterans', 'Deploy':'jc_deploy',
}


def inset(box, dx, dy):
    x,y,w,h = box
    return x+dx, y+dy, max(0,w-2*dx), max(0,h-2*dy)


def corners(box):
    x,y,w,h = box
    return x,y,x+w,y+h


def contains(box,x,y):
    l,t,w,h = box
    return l<=x<l+w and t<=y<t+h


def view(files,key):
    try:
        root = read_view(files,key)
        if root is not None:
            # Reject excessively deep views before modifying or walking them.
            Layout(root).measure()
        return root
    except (KeyError, OSError, ValueError, RecursionError):
        return None


def _add_actions(root):
    """Place JC-only actions in the corresponding native action bar."""
    parents = {c:p for p in root.iter() for c in p}
    for ref, additions in [('btn_resupply_all_veterans',['jc_reinforce','jc_share','jc_repair']),
                           ('btn_unstage_veterans',['jc_deploy'])]:
        btn = root.find(f'.//*[@id="{ref}"]')
        if btn is None:
            continue
        items = parents[btn]
        flow = parents.get(items)
        if flow is None:
            continue
        if ref == 'btn_unstage_veterans':
            if root.find('.//*[@id="btn_stage_veterans"]') is not None:
                continue
            if parents.get(flow) is not None and parents[flow].tag == 'Children':
                bar = ET.SubElement(parents[flow],'FlowPanel',direction='horizontal',placement='left')
                items = ET.SubElement(bar,'Children')
        for key in additions:
            ET.SubElement(items,'FrameButton',id=key)


class ArmyView:
    def __init__(self, files, skin=None):
        self.skin = skin
        self.boxes = {}
        self.elements = {}
        self.disabled = set()
        self.labels = menu_labels(files)
        self.frames = {}
        self.heights = {}
        self.fixed = []
        self.actions = dict(ACTIONS)
        self.support = True
        self.regular = True
        self.counter_icons = {}
        page = view(files,PAGE)
        if page is not None:
            self._arrange(page, (0,0,3840,2160))
        # Leave the top navigation to GoH. Co-op Ready, Exit and Undo occupy
        # the page footer; they must remain reachable when a mod hides Save.
        self.overview = self.boxes.get('overview',(42,16,3756,1260))
        self.inspector = self.boxes.get('inspector',(42,1280,3756,766))
        self.footer = self.boxes.get('btn_save',(42,2055,300,60))
        if self.footer[0]+self.footer[2]>3200:
            self.footer = (42,self.footer[1],300,self.footer[3])
        self.panels = {}
        self.counters = {}
        self.day = None
        root = view(files,VIEW)
        if 'overview' in self.elements and 'overview' not in self.boxes:
            self.overview=(0,0,0,0)
        elif root is not None:
            _add_actions(root)
            self._overview(root)
        else:
            self._standard()
        lib = view(files,LIBRARY)
        if 'inspector' in self.elements and 'inspector' not in self.boxes:
            self.inspector=(0,0,0,0)
        else:
            self._library(lib)
        self.preview = self.boxes.get('display',(0,0,0,0))
        self.cards = {}
        for kind,(x,y,w,h) in self.panels.items():
            if w >= 214 and h >= 150 and (kind!='store' or self.regular or self.support):
                top = self.header(kind)[3]
                if h-top>=60:
                    self.cards[kind] = x, y+top, w, h-top-8, max(1,(w-16)//195)

    def _arrange(self, root, rect):
        x,y,w,h = rect
        for parent in root.iter():
            if parent.find('HeaderContent') is None and parent.find('ExtraDialog') is None:
                continue
            if parent.find('HeaderHeight') is None:
                stem = resource(parent) or 'skin/game/frame/window'
                image = artwork(self.skin,stem+'/header') if self.skin else None
                ET.SubElement(parent,'HeaderHeight',value=str(min(150,image.height if image else 60)))
        engine = Layout(root)
        def measure(el):
            if el.tag == 'DialogRef' and el.get('resource','').lower().endswith('pageheader.xml'):
                return 0,12
            if el.tag == 'PictureDialog' and resource(el):
                return (6,28) if 'stripline' in resource(el) else (21,21)
            if el.tag == 'StaticText':
                return (120,32)
            return 0,0
        boxes = engine.arrange(w/SCALE,h/SCALE,sizes=INTRINSIC,measure=measure)
        self.disabled.update(engine.disabled)
        self.elements.update((el.get('id'),el) for el in root.iter() if el.get('id'))
        for key,(l,t,bw,bh) in boxes.items():
            left,top = max(0,round(l*SCALE)),max(0,round(t*SCALE))
            right,bottom = min(w,round((l+bw)*SCALE)),min(h,round((t+bh)*SCALE))
            if right>left and bottom>top:
                self.boxes[key] = (x+left,y+top,right-left,bottom-top)

    def _overview(self, root):
        self._arrange(root,self.overview)
        parents = {c:p for p in root.iter() for c in p}
        def frame(node):
            while node is not None and node.tag not in ('FrameView','FramedTabPanel'):
                node = parents.get(node)
            return node
        self.regular = 'tab_reinforcements' in self.boxes or 'tab_reinforcements' not in self.elements
        self.support = any(k in self.boxes for k in ('tab_airstrikes','tab_emplacements'))
        if 'btn_stage_veterans' in self.elements:
            self.actions['Deploy'] = 'btn_stage_veterans'
        self.day = self.boxes.get(frame(self.elements.get('battles_played')))
        for kind,key in GRID.items():
            el = self.elements.get(key)
            if key in self.boxes:
                outer = frame(el) if kind=='army' else el
                self.frames[kind] = resource(outer)
                self.panels[kind] = inset(self.boxes.get(outer,self.boxes[key]),10,9)
                if outer is not None:
                    height = self.panels[kind][3]
                    bar = outer.find('HeaderHeight')
                    if bar is not None:
                        self.heights[kind] = max(24,min(height,round(number(bar,'value',60)*SCALE)))
        for el in root.iter():
            if el not in self.boxes:
                continue
            key = el.get('id','')
            if key.startswith('available_'):
                field = key[10:]
                self.counters[field] = self.boxes[el]
                siblings = list(parents[el])
                i = siblings.index(el)+1
                if i < len(siblings) and siblings[i].tag=='PictureDialog':
                    self.counter_icons[field] = siblings[i]
            elif (el.tag=='StaticText' and el.find('Text') is not None and
                  key not in INTRINSIC and not key.startswith('available_')):
                self.fixed.append(el)
            elif (el.tag=='PictureDialog' and resource(el) and el not in self.counter_icons.values()
                  and key not in ('own_flag','enemy_flag','veterans_background','stage_background')):
                self.fixed.append(el)

    def _library(self,root):
        if root is not None:
            self._arrange(root,self.inspector)
            parents = {c:p for p in root.iter() for c in p}
            for kind,key in [('members','lb_entries'),('preview','display'),('specs','pnl_info')]:
                el = self.elements.get(key)
                if key not in self.boxes:
                    continue
                while el in parents and el.tag!='FrameView':
                    el = parents[el]
                self.frames[kind] = resource(el)
                self.boxes[kind] = inset(self.boxes[el],10,8)
                if kind=='preview':
                    self.boxes['display'] = inset(self.boxes[kind],5,5)
        else:
            x,y,w,h = self.inspector
            for name,left,width in [('members',0,.175),('preview',.175,.605),('specs',.78,.22)]:
                self.boxes[name] = inset((x+round(w*left),y,round(w*width),h),10,8)
            self.boxes['display'] = inset(self.boxes['preview'],5,5)

    def _standard(self):
        """Recovery geometry for installations with a missing or unreadable view."""
        self.day = 46,22,3748,222
        self.panels = {'store':(50,267,1453,947),'army':(1520,267,1453,947),'stage':(2990,267,800,947)}
        self.boxes.update(battles_played=(92,85,270,48),army_score=(92,140,275,48),
                          progress_bar=(363,99,3180,68),own_flag=(380,102,110,60),enemy_flag=(3400,102,110,60))
        for key,x in zip(('btn_open_research','btn_buy_reinforcements','btn_resupply_all_veterans',
                          'jc_reinforce','jc_share','jc_repair','btn_resupply_veterans',
                          'btn_sell_veterans','jc_deploy','btn_unstage_veterans'),
                         (46,1235,1520,1730,2040,2340,2520,2690,2990,3590)):
            self.boxes[key] = (x,1220,round(INTRINSIC[key][0]*SCALE),53)
        for key,x in zip(('mp','sp','rp','ap','cp','stage_cp'),(1184,1314,1444,2712,2918,3735)):
            self.counters[key] = (x-100,287,92,52)

    def header(self,kind):
        x,y,w,h = self.panels[kind]
        return x,y,w,min(h,self.heights.get(kind,90))

    def target(self,x,y):
        return next((kind for kind,box in self.panels.items() if kind in self.cards
                     and GRID[kind] not in self.disabled and contains(box,x,y)),None)

    def active(self,key):
        el = self.elements.get(key)
        return key in self.boxes and key not in self.disabled and (
            el is None or el.find('Ables') is None or flag(el.find('Ables'),'mouse'))

    def text(self,key,default):
        return caption(self.elements.get(key),self.labels,default)

    def style(self,skin,key,size,color,font):
        return text_style(self.elements.get(key),skin,size,color,font,scale=1.06)

    def decorations(self,a):
        for el in self.fixed:
            text = el.find('Text')
            veteran = text is not None and text.get('key','').endswith('/veterans')
            x,y,w,h=self.boxes[el]
            if veteran and 'army' in self.panels:
                x+=10
                y+=9
            decoration(a,el,(x,y,w,h),self.labels,'Veterans' if veteran else '',scale=1.06)
