"""Local squad-panel matching. No other peer can submit mouse coordinates."""
from collections import Counter
from pathlib import Path
from zipfile import ZipFile
import io
import re
import cv2
import numpy as np
from PIL import Image
from conquest import refs, HEX

ICON_SCORE = .86


def bitmap(archive,path):
    image=Image.open(io.BytesIO(archive.read(path))).convert('RGBA')
    bg=Image.new('RGB',image.size,'#242424')
    bg.paste(image,mask=image.getchannel('A'))
    return np.array(bg.convert('L'))


def labels(army,logic):
    portraits={}
    for part in army.parts:
        m=re.match(r'\{Human "([^"]+)" (0x[\da-f]+)',part)
        if m:
            try:
                data=logic.read('set/breed/'+m[1]+'.set').decode('latin1')
            except KeyError:
                continue
            portrait=re.search(r'\{portrait\s+"([^"]+)"',data)
            if portrait:
                portraits[m[2]]=portrait[1]
    for name,wave,ids in army.rows:
        if not 1<=wave<=5:
            continue
        variants={'unit_icon/'+name,'unit_icon_small/'+name}
        if not any(part.startswith('{Entity ') and HEX.search(part)[0] in refs(ids) for part in army.parts):
            variants.update('squad/'+portraits[k] for k in refs(ids) if k in portraits)
        yield name,variants


def similar(a,b):
    if a.shape!=b.shape:
        return False
    return float(cv2.matchTemplate(a,b,cv2.TM_CCOEFF_NORMED)[0,0])>=ICON_SCORE


def badge(key,image):
    # GOH draws a weapon and rank over the top of infantry badges and
    # composites the transparent margins over terrain. Match the insignia.
    if key.startswith('squad/') and image.shape==(48,48):
        return image[14:40,10:38].copy()
    return image


def scaled_icons(key,raw,scale):
    for factor in ((1,) if key.startswith('squad/') else (1,.75,.8)):
        ratio=scale*factor
        yield raw if ratio==1 else cv2.resize(raw,None,fx=ratio,fy=ratio)


class Panel:
    def __init__(self,root,host,guest):
        base=root/'resource'
        self.buttons=[]
        self.entries=[]
        self.host_icons={}
        self.remaining=Counter()
        with ZipFile(base/'interface/pages.pak') as pages:
            for i in range(4):
                self.buttons.append(bitmap(pages,f'pages/multi/gamebar/transfer_0{i}.tga'))
        with ZipFile(base/'gamelogic.pak') as logic,ZipFile(base/'interface/scene.pak') as scene:
            cache={}
            def art(k):
                if k not in cache:
                    cache[k]=[]
                    for i in range(3):
                        try:
                            cache[k].append(badge(k,bitmap(scene,'scene/'+k+f'_0{i}.tga')))
                        except KeyError:
                            break
                return cache[k]
            mine=list(labels(host,logic))
            blocked={name for name,_ in mine}
            for _,keys in mine:
                icons={k:art(k) for k in keys if art(k)}
                if not icons:
                    return  # An unrecognized host squad cannot be excluded safely.
                self.host_icons.update(icons)
            unique=set()
            for name,keys in labels(guest,logic):
                if name in blocked:
                    continue
                usable=False
                for k in sorted(keys):
                    if len(art(k))!=3:
                        continue
                    if any(similar(art(k)[0],old[0]) for old in self.host_icons.values()):
                        continue
                    usable=True
                    if (name,k) in unique:
                        continue
                    unique.add((name,k))
                    self.entries.append((name,k,art(k)))
                if usable:
                    self.remaining[name]+=1

    def bar(self,screen):
        # Match the top-right exchange control, never the stage i button.
        h,w=screen.shape
        x0=max(0,w-min(w//3,480))
        roi=screen[:min(h//4,260),x0:]
        best=None
        for size in (40,32,28,25,36,44,48,52,56,60,64,72,80,90,100,120,140,160):
            if size>min(roi.shape):
                continue
            for state in (0,3):
                template=cv2.resize(self.buttons[state],(size,size))
                _,score,_,(x,y)=cv2.minMaxLoc(cv2.matchTemplate(roi,template,cv2.TM_CCOEFF_NORMED))
                if score>.70 and (best is None or score>best[0]):
                    best=score,(x+x0+size//2,y+size//2),size/40
        return best

    def possible_host(self,screen,box,scale):
        # A guest-sized crop can match part of a larger host icon. Check every
        # host state and scale whose bounds could contain the intended click.
        x,y,w,h=box
        cx,cy=x+w//2,y+h//2
        for key,variants in self.host_icons.items():
            for raw in variants:
                for icon in scaled_icons(key,raw,scale):
                    th,tw=icon.shape
                    area=screen[max(0,cy-th+1):cy+th,max(0,cx-tw+1):cx+tw]
                    if area.shape[0]<th or area.shape[1]<tw:
                        continue
                    if cv2.matchTemplate(area,icon,cv2.TM_CCOEFF_NORMED).max()>=ICON_SCORE:
                        return True
        return False

    def find(self,screen,scale):
        h,w=screen.shape
        y0=int(h*.28)
        roi=screen[y0:int(h*.83),:min(w//3,round(480*scale))]
        best=None
        for name,k,variants in self.entries:
            if not self.remaining[name]:
                continue
            for template in scaled_icons(k,variants[0],scale):
                th,tw=template.shape
                if roi.shape[0]<th or roi.shape[1]<tw:
                    continue
                scores=cv2.matchTemplate(roi,template,cv2.TM_CCOEFF_NORMED)
                if k.startswith('squad/'):
                    # World markers reuse the exact same art. Only search HUD
                    # cells anchored to the lower left, before ranking matches.
                    xs=np.arange(scores.shape[1])/scale-30
                    ys=(h-y0-np.arange(scores.shape[0]))/scale-284
                    scores[:,(xs < -1.5)|(np.abs(xs-64*np.rint(xs/64))>1.5)]=-1
                    scores[(ys < -1.5)|(np.abs(ys-48*np.rint(ys/48))>1.5),:]=-1
                _,score,_,(x,y)=cv2.minMaxLoc(scores)
                if score<ICON_SCORE or (best and score<=best[0]):
                    continue
                area=roi[y:y+th,x:x+tw]
                if np.abs(area.astype(float)-template).mean()>26:
                    continue
                if k.startswith('squad/'):
                    if score<.94 or any(cv2.matchTemplate(area,cv2.resize(t,(tw,th)),cv2.TM_CCOEFF_NORMED)[0,0]>=score for t in variants[1:]):
                        continue
                box=x,y+y0,tw,th
                if not self.possible_host(screen,box,scale):
                    best=score,name,box,variants,area.copy()
        return best


def selected(hit,screen):
    _,_,(x,y,w,h),variants,before=hit
    current=screen[y:y+h,x:x+w]
    if current.shape!=before.shape or np.abs(before.astype(float)-current).mean()<5:
        return False
    if variants[0].shape==(26,28):
        scores=[cv2.matchTemplate(current,cv2.resize(t,(w,h)),cv2.TM_CCOEFF_NORMED)[0,0] for t in variants]
        return max(scores[1:])>=.94 and max(scores[1:])>scores[0]+.015
    errors=[np.abs(current.astype(float)-cv2.resize(t,(w,h))).mean() for t in variants]
    return min(errors[1:])<min(26,errors[0]-2)


def recipient(lines,prior,display):
    # Exact name only. A pre-existing chat/scoreboard line is not a menu item.
    matches=lines.get(display,[])
    return matches[0] if len(display)>=3 and len(matches)==1 and display not in prior else None
