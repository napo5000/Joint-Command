"""Render on one GL-owning thread. Never queue a backlog of obsolete frames."""
from concurrent.futures import ThreadPoolExecutor
from copy import copy
from PIL import ImageChops, ImageFilter
from preview3d import Viewer


class PreviewWorker:
    def __init__(self,files):
        # Share the read-only asset index, never the main thread's open zip handles.
        self.files=copy(files)
        self.files.archives={}
        self.engine=self.prepared=self.warming=None
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='Army preview')
        self.future=None
        self.key=None

    def prefetch(self,resolve):
        if self.warming and not self.warming.done():
            return
        self.warming=self.pool.submit(self.prepare,resolve)

    def prepare(self,resolve):
        subjects=resolve(self.files)
        if not subjects:
            return
        if not self.engine:
            self.engine=Viewer(self.files)
        if self.engine.subject==subjects or self.prepared and self.prepared.subject==subjects:
            return
        self.forget()
        # Keep at most one speculative model. Reuse the context, archive indexes,
        # shaders and clips, with independent ownership of meshes and textures.
        model=copy(self.engine)
        model.resources=[]
        model.textures={}
        model.diffuse={}
        model.poses={}
        model.canvas=None
        try:
            model.parts={s:model.load(s) for s in dict.fromkeys(subjects)}
        except Exception:
            model.clear()
            return
        model.subject=subjects
        self.prepared=model

    def forget(self):
        if self.prepared:
            self.prepared.clear()
            self.prepared=None

    def expire(self):
        if self.warming:
            self.warming.cancel()
            self.pool.submit(self.forget)

    def draw(self,key):
        subjects,size,angle,tilt,zoom,pan,view,part,hover=key
        if not self.engine:
            self.engine=Viewer(self.files)
        if self.prepared and self.prepared.subject==subjects:
            self.engine.clear()
            self.prepared.canvas=self.engine.canvas
            self.engine,self.prepared=self.prepared,None
        elif self.engine.subject!=subjects:
            self.forget()
        image=self.engine.render(subjects,size,angle,tilt,zoom,pan,view=view,focus_part=part)
        picks=self.engine.picks
        if hover:
            mask=picks.point([255 if i==hover else 0 for i in range(256)])
            if box:=mask.getbbox():
                l,t,r,b=box
                pad=max(1,round(size[0]*2/2255))
                rect=(l-pad,t-pad,r+pad,b+pad)
                patch=mask.crop(rect)
                edge=ImageChops.subtract(patch.filter(ImageFilter.MaxFilter(2*pad+1)),patch)
                image.paste((226,194,140,255),rect,edge)
        return image,picks

    def poll(self,key,previous):
        frame=None
        if self.future is not None:
            if not self.future.done():
                return None
            done,self.future=self.future,None
            # Drop stale selections and resizes. During camera movement accept
            # the most recent frame, then render the latest pointer position.
            if self.key[:2]==key[:2]:
                frame=(self.key,*done.result())
                previous=self.key
        if previous!=key or key[0][0][0]:
            self.key=key
            self.future=self.pool.submit(self.draw,key)
        return frame

    def release(self):
        try:
            self.forget()
            if self.engine:
                self.engine.close()
        finally:
            self.files.close()

    def close(self):
        if self.warming:
            self.warming.cancel()
        if self.future:
            self.future.cancel()
        self.pool.submit(self.release)
        self.pool.shutdown(wait=False)
