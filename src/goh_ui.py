"""Read installed GOH UI textures and packed AngelCode bitmap fonts on demand."""
from functools import lru_cache
import ctypes
from concurrent.futures import ThreadPoolExecutor
import random
from app_paths import SCREENSHOTS
from zipfile import BadZipFile, ZipFile
from io import BytesIO
from struct import unpack_from, iter_unpack
from PIL import Image, ImageDraw, ImageFont

UNIT_VIEW=(714,1289,2969,2035)
RESOURCE_STRIP=(1312,300,2959,326)
DC='pages/main/dynamic_campaign/'
WHITE='#eee9e1'
GOLD='#d4a96b'
GRAY='#99928b'
EDGE='#927552'
RED='#ef6560'
ACTION='pobeda_30b'
CARD='oswald_15'
BODY='roboto_mono_15'


class Typeface:
    def __init__(self,archive,name):
        data=archive.read('font/'+name+'.fnt')
        if data[:4]!=b'BMF\x03':
            raise ValueError('Unknown font format')
        i=4
        blocks={}
        while i<len(data):
            kind,size=unpack_from('<BI',data,i)
            i+=5
            blocks[kind]=data[i:i+size]
            i+=size
        self.pages=[Image.open(BytesIO(archive.read('font/'+file.decode()))).convert('RGBA').split()
                    for file in blocks[3].rstrip(b'\0').split(b'\0')]
        self.glyphs={code:rest for code,*rest in iter_unpack('<I4H3h2B',blocks[4])}
        self.height=unpack_from('<H',blocks[2])[0]
        self.cap=self.draw('H').getbbox()[3]-self.draw('H').getbbox()[1]

    def draw(self,text):
        letters=[self.glyphs.get(ord(c),self.glyphs[63]) for c in text]
        line=Image.new('L',(max(1,sum(g[6] for g in letters)+8),self.height+6))
        offset=2
        for x,y,w,h,dx,dy,advance,page,channel in letters:
            layer=self.pages[page][{1:2,2:1,4:0}.get(channel,3)]
            line.paste(layer.crop((x,y,x+w,y+h)),(offset+dx,dy))
            offset+=advance
        return line


class Skin:
    def __init__(self,files):
        self.files=files
        self.packs={}
        self.fonts={}
        for name in ('interface','pages'):
            path=files.layers[0]/'interface'/(name+'.pak')
            if path.exists():
                self.packs[name]=ZipFile(path)
        for name in (ACTION,CARD,BODY):
            self.load_font(name)
        self.asset=lru_cache(200)(self.asset)
        self.face=lru_cache(900)(self.face)
        self.capture=lru_cache(5)(self.capture)

    def read(self,path):
        key=path.replace('\\','/').lower().lstrip('/').removeprefix('interface/')
        # A missing layout may be masked by mod.info. Never resurrect it
        # from a base archive outside the active stack.
        if key in self.files.files or key.startswith('layout/') and key.endswith('.xml'):
            return self.files.read(key)
        return self.packs['interface' if key.startswith(('skin/','font/')) else 'pages'].read(path)

    def load_font(self,name):
        if name not in self.fonts:
            from struct import error as StructError
            try:
                self.fonts[name]=Typeface(self,name)
            except (KeyError,ValueError,OSError,IndexError,TypeError,StructError,ZeroDivisionError):
                self.fonts[name]=None
        return self.fonts[name]

    def close(self):
        for archive in self.packs.values():
            archive.close()
        for fn in (self.asset,self.face,self.capture):
            fn.cache_clear()

    def asset(self,path):
        try:
            data=self.read(path)
            return Image.open(BytesIO(data)).convert('RGBA')
        except (KeyError,OSError,ValueError):
            return None

    def capture(self,name):
        # Only the empty panel material, control sprites and matching unit views
        # are used. No recorded labels, balances or buttons drive the live UI.
        path=next(SCREENSHOTS.glob('*/'+name+'.png'),None)
        if path:
            with Image.open(path) as src:
                if path.parent.name=='packed' and name!='Army_Preparation (2)':
                    return src.convert('RGB')
                if src.size==(3840,2160):
                    if name=='Army_Preparation (2)':
                        return src.convert('RGB')
                    return src.crop(UNIT_VIEW).convert('RGB')

    def face(self,text,style,size,color,width,ellipsis=True):
        font=self.load_font(style)
        if font and all(ord(c) in font.glyphs for c in text):
            ratio=size/font.cap
            def make(s):
                mask=font.draw(s)
                return mask.crop(mask.getbbox()) if mask.getbbox() else mask
        else:
            ratio=1
            fallback=ImageFont.truetype('consola.ttf',max(10,round(size*1.35)))
            def make(s):
                box=fallback.getbbox(s)
                mask=Image.new('L',(max(1,box[2]-box[0]),max(1,box[3]-box[1])))
                ImageDraw.Draw(mask).text((-box[0],-box[1]),s,font=fallback,fill=255)
                return mask
        mask=make(text)
        if ellipsis and width and mask.width*ratio>width*1.25:
            n=max(1,int(len(text)*width/(mask.width*ratio))-1)
            mask=make(text[:n].rstrip()+'..')
        mask=mask.resize((max(1,min(width or 10000,round(mask.width*ratio))),max(1,round(mask.height*ratio))),Image.Resampling.LANCZOS)
        out=Image.new('RGBA',mask.size,color)
        out.putalpha(mask)
        return out


@lru_cache(maxsize=4)
def sound_samples(root,name):
    try:
        import soundfile as sf
        with ZipFile(root/'sound/sound.pak') as archive:
            source=archive.read('gui/'+name+'.wav')
        # GOH mixes IMA ADPCM and PCM. Apply gain once to decoded samples.
        samples,rate=sf.read(BytesIO(source),dtype='float32')
        return samples*.1875,rate
    except (ImportError,KeyError,OSError,BadZipFile,ValueError,RuntimeError):
        return None


# Keep the 21 possible WAV variants per cue alive during async playback.
@lru_cache(None)
def sound_buffer(root,name,duration=100):
    decoded=sound_samples(root,name)
    if decoded is None:
        return None
    samples,rate=decoded
    # Duration varies inversely with sample rate. Round inward at both limits.
    playback_rate=max((rate*100+109)//110,min(rate*100//90,round(rate*100/duration)))
    try:
        import soundfile as sf
        output=BytesIO()
        sf.write(output,samples,playback_rate,format='WAV',subtype='PCM_16')
        return ctypes.create_string_buffer(output.getvalue())
    except (ImportError,KeyError,OSError,BadZipFile,ValueError,RuntimeError):
        return None


def menu_action(root,command):
    def invoke():
        if root:
            ui_sound(root/'resource')
        return command()
    return invoke


_audio=ThreadPoolExecutor(max_workers=1,thread_name_prefix='Menu audio')


def ui_sound(root):
    return _audio.submit(_play,root,'ui_click',random.randint(90,110))


def _play(root,name,duration):
    audio=sound_buffer(root,name,duration)
    if audio is not None:
        # SND_ASYNC | SND_NODEFAULT | SND_MEMORY
        return bool(ctypes.windll.winmm.PlaySoundW(audio,None,7))
    return False


class Surface:
    def __init__(self,skin,scale,w=3840,h=2160,bg='#0b0a09'):
        self.skin=skin
        self.s=scale
        self.img=Image.new('RGB',(self.u(w),self.u(h)),bg)
        self.pen=ImageDraw.Draw(self.img)

    def u(self,x):
        return round(self.s*x)

    def rect(self,x,y,w,h,fill=None,outline=None,stroke=2):
        self.pen.rectangle((self.u(x),self.u(y),self.u(x+w),self.u(y+h)),fill,outline,max(1,self.u(stroke)))

    def picture(self,img,x,y,w,h):
        if img is None:
            return
        target=(max(1,self.u(x+w)-self.u(x)),max(1,self.u(y+h)-self.u(y)))
        if target!=img.size:
            img=img.resize(target,Image.Resampling.BILINEAR)
        self.img.paste(img,(self.u(x),self.u(y)),img if img.mode=='RGBA' else None)

    def text(self,x,y,text,size=20,color=WHITE,style=BODY,anchor='l',limit=0,ellipsis=True):
        if not text:
            return
        img=self.skin.face(str(text)[:160],style,max(8,self.u(size)),color,self.u(limit),ellipsis)
        offset={'l':0,'c':img.width//2,'r':img.width}[anchor]
        self.img.paste(img,(self.u(x)-offset,self.u(y)-img.height//2),img)
