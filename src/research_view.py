"""Place the mounted research view inside Joint Command's closable overlay."""
from types import SimpleNamespace

from campaign_layout import read_view, resource
from campaign_labels import menu_labels
from goh_controls import button, text_style
from goh_layout import Layout, flag, padding
from goh_ui import BODY, WHITE, RED
from menu_material import artwork, popup_material, tiled

VIEW='layout/views/dynamiccampaignresearchtree.xml'
# Reserve the title, notice, and Close action above the game's content.
CONTENT=(240,144,3360,1960)


class ResearchView:
    def __init__(self,files,counter_width=300):
        self.labels=menu_labels(files) if hasattr(files,"layers") else {}
        self.counter_width=counter_width
        self.nodes={}
        self.boxes={}
        self.policies={}
        self.disabled=set()
        self.hidden=set()
        self.icon=None
        self.frame=None
        try:
            root=read_view(files,VIEW)
            if root is not None and root.find('.//*[@id="scrollPane"]') is not None:
                self.arrange(root)
                return
        except (ValueError,KeyError,OSError,OverflowError,RecursionError):
            pass
        self.nodes={}
        self.disabled.clear()
        self.hidden.clear()
        self.frame=self.icon=None
        self.viewport=(305,179,3195,1858)
        self.boxes={'btn_clear':(300,2050,242,53),'btn_research':(3170,2050,370,53),
                    'available_rp':(1894-counter_width,2050,2*counter_width,54),
                    'icon':(1906+counter_width,2055,44,44),
                    'frame':(300,154,3240,1891)}

    def arrange(self,root):
        self.nodes={el.get('id'):el for el in root.iter() if el.get('id')}
        pane=self.nodes['scrollPane']
        self.frame=root.find('.//FrameView')
        self.icon=root.find('.//Children/StaticText[@id="available_rp"]/../PictureDialog')
        # Give anonymous decorations stable names for intrinsic sizing and painting.
        for key,node in [('frame',self.frame),('icon',self.icon)]:
            if node is not None:
                self.nodes[key]=node
        x,y,w,h=CONTENT
        sizes={'btn_clear':(121,32),'btn_research':(185,32),'available_rp':(self.counter_width,22)}
        if self.icon is not None:
            sizes[self.icon]=(22,22)
        engine=Layout(root)
        layout=engine.arrange(w//2,h//2,sizes=sizes)
        self.disabled=engine.disabled
        for key,el in self.nodes.items():
            box=layout.get(el)
            if not box:
                continue
            l,t,bw,bh=box
            left,top=max(0,round(2*l)),max(0,round(2*t))
            right,bottom=min(w,round(2*(l+bw))),min(h,round(2*(t+bh)))
            if right>left and bottom>top:
                self.boxes[key]=(x+left,y+top,right-left,bottom-top)
        if 'scrollPane' not in self.boxes:
            self.viewport=(x,y,0,0)
            return
        x,y,w,h=self.boxes['scrollPane']
        left,top,right,bottom=(max(0,round(2*k)) for k in padding(pane))
        self.viewport=self.boxes.get('unitsContainer',
            (x+left,y+top,max(0,w-left-right),max(0,h-top-bottom)))
        if not all(self.viewport[2:]):
            self.viewport=(x,y,0,0)
        bars=pane.find('ScrollBars')
        if bars is not None:
            self.policies={'tree':bars.get('vertical'),'horizontal':bars.get('horizontal')}
        for key in ('linesContainer','unitsContainer'):
            if key in self.nodes and key not in self.boxes:
                self.hidden.add(key)

    def graph(self,tech):
        _,_,w,h=self.viewport
        if not w or not h or 'unitsContainer' in self.hidden:
            return {},{'horizontal':0,'tree':0}
        # Coordinates are local to the scrolling canvas, including fractional rows.
        coords={key:(105+t['pos'][0]*215,105+t['pos'][1]*258) for key,t in tech.items()}
        limits={kind:max(0,max((p[i]+pad for p in coords.values()),default=0)-length)
                for i,(kind,length,pad) in enumerate((('horizontal',w,110),('tree',h,137)))}
        if 'scrollPane' in self.disabled:
            limits={'horizontal':0,'tree':0}
        return coords,limits

    def tracks(self,limits):
        x,y,w,h=self.viewport
        for kind,box in [('tree',(x+w,y,28,h)),('horizontal',(x,y-24,w,24))]:
            policy=self.policies.get(kind)
            horizontal=kind=='horizontal'
            start,length=(box[0],w) if horizontal else (box[1],h)
            if length>45 and policy!='never' and (limits[kind] or policy=='always'):
                yield box,(kind,start,length,horizontal)

    def background(self,a,theme):
        banner=None
        if 'banner' in self.boxes:
            banner=artwork(a.skin,resource(self.nodes['banner']))
            if banner and banner.getbbox():
                a.picture(banner,*self.boxes['banner'])
            else:
                banner=None
        if 'frame' in self.boxes:
            x,y,w,h=self.boxes['frame']
            path=resource(self.frame) or (theme.frame if self.frame is None and theme.mounted else '')
            client=path and artwork(a.skin,path+'/client')
            if client:
                frame=SimpleNamespace(frame=path,header=self.frame is not None and flag(self.frame,'header'))
                # popup_material flattens translucent tiles onto a solid background.
                # Preserve the artwork beneath the client inside the scroll pane.
                vx,vy,vw,vh=self.viewport
                if banner and vw and vh:
                    box=tuple(map(a.u,(vx,vy,vx+vw,vy+vh)))
                    under=a.img.crop(box)
                a.picture(popup_material(a.skin,frame,max(1,w//2),max(1,h//2)),x,y,w,h)
                if banner and vw and vh:
                    tile=tiled(client,max(1,w//2),max(1,h//2))
                    dx,dy=(vx-x)//2,(vy-y)//2
                    tint=tile.crop((dx,dy,dx+max(1,vw//2),dy+max(1,vh//2))).resize(under.size)
                    a.img.paste(under,box)
                    a.img.paste(tint,box,tint)
            else:
                a.rect(x,y,w,h,None,theme.edge)

    def controls(self,planner,total,selected):
        a=planner.a
        affordable=planner.remaining>=0
        for key,label,fn,enabled in [('btn_clear','Unselect all',planner.tree,selected),
                                     ('btn_research','Research selected',planner.apply_research,selected and affordable)]:
            if key not in self.boxes:
                continue
            x,y,w,h=self.boxes[key]
            active=enabled and key not in self.disabled
            button(a,self.nodes.get(key),(x,y,w,h),label,active,stem=planner.theme.button,
                   edge=planner.theme.edge,scale=2,labels=self.labels)
            if active:
                planner.hit(x,y,w,h,label,fn)
        if 'available_rp' in self.boxes:
            x,y,w,h=self.boxes['available_rp']
            size,color,font=text_style(self.nodes.get('available_rp'),a.skin,34,WHITE,BODY,scale=2)
            a.text(x+w/2,y+h/2,total,size,color if affordable else RED,font,'c',w)
        if 'icon' in self.boxes:
            x,y,w,h=self.boxes['icon']
            image=artwork(a.skin,resource(self.icon)) if self.icon is not None else None
            if image:
                a.picture(image,x,y,w,h)
            else:
                planner.icon(a,'rp',x,y+h/2,min(w,h))
