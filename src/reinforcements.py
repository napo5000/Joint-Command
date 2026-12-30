"""A scrolling layer of visible reinforcement cards, plus one look-ahead row."""
from time import perf_counter
import tkinter as tk
from PIL import ImageTk


def window(count,cols,offset,forward,height=849):
    """Return the visible card range and the adjacent row in travel order."""
    # Card rows start eleven units inside the XML viewport.
    top=11-offset
    first=max(0,(-top-213)//237+1)
    stop=min((count+cols-1)//cols,(height-top+236)//237)
    ahead=stop if forward else first-1
    return (range(first*cols,min(count,stop*cols)),
            range(ahead*cols,min(count,(ahead+1)*cols)) if ahead>=0 else range(0))


class Reinforcements:
    def __init__(self):
        self.job=None
        self.offset=0
        self.forward=True
        self.photos={}
        self.clips=[]
        self.visible={}
        self.entries=[]
        self.ahead=[]

    def stop(self,p):
        if self.job is not None:
            p.after_cancel(self.job)
            self.job=None

    def layout(self,p,x,width,cols,scrolling,top,height):
        self.stop(p)
        if not scrolling:
            query=p.query.casefold()
            self.entries=[k for k,u in p.model.units.items() if not u.get('owned_only')
                          and ('sp' in u)==p.support and
                          (not query or query in (k+' '+p.title_for(k)).casefold())]
            # Preserve the authored roster order within the two groups.
            self.entries.sort(key=lambda k:k not in p.known)
        count=len(self.entries)
        limit=max(0,((count+cols-1)//cols)*237-height-11)
        off=p.offset['store']=min(limit,p.offset['store'])
        if off!=self.offset:
            self.forward=off>self.offset
        self.offset=off
        p.bar('store',x+width-20,top+10,height-23,limit)
        if not count:
            p.a.text(x+width/2,top+height/2,'No matching units',20,'#99928b',anchor='c',limit=width-60)
        shown,ahead=window(count,cols,off,self.forward,height)
        self.visible={}
        self.ahead=[]
        for j in (*shown,*ahead):
            key=self.entries[j]
            locked=key not in p.known
            # A purchase, refund or undo can change the price color of other cards.
            token=(key,locked,p.scale,not locked and p.model.recruitment_cost(key)[2]<0)
            if j in ahead:
                self.ahead.append(token)
                continue
            cx=x+10+j%cols*195
            cy=top+11+j//cols*237-off
            start,end=max(cy,top),min(cy+213,top+height)
            self.visible[token]=(cx,cy,start,end)
            tip=p.title_for(key)
            if locked:
                tip+='\nResearch required: '+p.model.tech[key]['rp']+' RP'
            p.card_tops['store',key]=cy
            p.hit(cx,start,171,end-start,'card',None,tip,('store',key))

    def mount(self,p):
        c=p.area
        c.delete('reinforcement')
        self.clips.clear()
        keep=set(self.visible).union(self.ahead)
        self.photos={k:v for k,v in self.photos.items() if k in keep}
        self.pending=[]
        for token,(x,cy,start,end) in self.visible.items():
            if token in self.photos:
                self.paint(p,token)
            else:
                u=p.a.u
                item=c.create_rectangle(p.left+u(x),p.top+u(start),p.left+u(x+171),p.top+u(end),
                                        fill='#211f1e',outline='#524638',tags='reinforcement')
                self.pending.append((token,item))
        self.pending.extend((k,None) for k in self.ahead if k not in self.photos)
        if self.pending:
            self.job=p.after(1,self.load,p)

    def load(self,p):
        self.job=None
        until=perf_counter()+.003
        while self.pending:
            token,item=self.pending.pop(0)
            key,locked,_,_=token
            tile=p.card(key,locked,False,'store',key)
            self.photos[token]=ImageTk.PhotoImage(tile,master=p)
            if item is not None:
                self.paint(p,token,item)
                p.area.delete(item)
            if perf_counter()>=until:
                if self.pending:
                    self.job=p.after(1,self.load,p)
                break

    def paint(self,p,token,below=None):
        x,cy,start,end=self.visible[token]
        u=p.a.u
        photo=self.photos[token]
        if start!=cy or end!=cy+213:
            # Clip only boundary cards, without converting the full panel to Tk.
            first=u(start-cy)
            last=min(photo.height(),u(end-cy))
            if first>=last:
                return
            clip=tk.PhotoImage(master=p,width=photo.width(),height=last-first)
            clip.tk.call(str(clip),'copy',str(photo),'-from',0,first,photo.width(),last)
            self.clips.append(clip)
            photo=clip
        item=p.area.create_image(p.left+u(x),p.top+u(start),image=photo,anchor='nw',tags='reinforcement')
        if below is not None:
            p.area.tag_lower(item,below)

    def resize_preview(self,p,image,scale):
        for token,(x,cy,start,end) in self.visible.items():
            if token not in self.photos:
                continue
            key,locked,_,_=token
            tile=p.card(key,locked,False,'store',key)
            tile=tile.crop((0,p.a.u(start-cy),tile.width,p.a.u(end-cy)))
            image.paste(tile.resize((round(171*scale),max(1,round((end-start)*scale)))),
                        (round(x*scale),round(start*scale)))
