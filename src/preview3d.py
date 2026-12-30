"""Render installed EPLY geometry, idle clips and attached equipment locally."""
import math
import time
from soldier_pose import Pose,tracks
from equipment import Equipment, expand
from specifications import preset_blocks
import posixpath
import re
from io import BytesIO
from struct import unpack_from, pack_into
from zipfile import ZipFile

import numpy as np
from PIL import Image


def lineup(count,focus=None):
    """Horizontal center and spacing in viewport widths, measured from GOH."""
    if focus is not None:
        return float(focus),.32
    return (count-1)/2,min(.32,1/(count-.25))


def slot_x(i,view,zoom,pan):
    center,spacing=view
    return (i-center)*spacing*zoom*2+pan[0]


def basis(yaw,pitch):
    c,s=math.cos(yaw),math.sin(yaw)
    t,u=math.cos(pitch),math.sin(pitch)
    return np.array([[-s,c,0],[-c*u,-s*u,t],[c*t,s*t,u]],'f')


def geometry(data,pose=None,slot=0):
    if not data.startswith(b'EPLYBNDS'):
        return
    groups=[]
    for part in data.split(b'MESH')[1:]:
        i=part.find(b'VERT')
        groups.append(part if i<0 else part[:i])
        if i<0:
            continue
        headers,groups=groups,[]
        n,stride,fmt=unpack_from('<IHH',part,i+4)
        j=i+12+n*stride
        if stride not in (32,40,48,56) or fmt!=7 or part[j:j+4]!=b'INDX' or not n:
            continue
        count=unpack_from('<I',part,j+4)[0]
        if not count or count%3 or j+8+count*2>len(part):
            continue
        indices=np.frombuffer(part,'<u2',count,j+8)
        if indices.max()>=n:
            continue
        raw=np.frombuffer(part,'<f4',n*stride//4,i+12).reshape(n,-1)
        vertices=np.empty((n,11),'f')
        vertices[:,:3]=raw[:,:3]
        # Legacy exports omit the final four tangent floats.
        vertices[:,3:8]=raw[:,-9:-4] if stride>=48 else raw[:,-5:]
        if pose:
            if stride==40:
                raw=np.pad(raw,((0,0),(0,4)))
            vertices[:,8:]=pose.weights(data,part[:i],raw)
        else:
            vertices[:,8:]=(slot,0,1)
        if not np.isfinite(vertices).all():
            continue
        for header in headers:
            first,faces=unpack_from('<II',header,4)
            selection=indices[3*first:3*(first+faces)]
            if not len(selection):
                continue
            # Most exports prefix the name with a byte count. Printable
            # lengths (e.g. 35 = '#') aren't part of the material path.
            for offset in (16,20):  # optional four-byte vertex color
                if offset<len(header) and offset+1+header[offset]<=len(header):
                    filename=header[offset+1:offset+1+header[offset]]
                    if filename.lower().endswith(b'.mtl'):
                        break
            else:
                material=re.search(rb'([\w# .()/-]+\.mtl)',header,re.I)
                filename=material[1] if material else b''
            # All material groups share the vertex stream and its GPU buffer.
            yield vertices,selection,filename.decode('latin1').strip().lower().replace('\\','/')


def diffuse_image(raw,limit=1024):
    """Start decoding at the nearest sufficiently large authored DDS mip."""
    if len(raw)>=128 and raw[:4]==b'DDS ' and raw[84:88] in (b'DXT1',b'DXT3',b'DXT5'):
        height,width,levels=unpack_from('<II8xI',raw,12)
        block=8 if raw[84:88]==b'DXT1' else 16
        offset=128
        while levels>1 and max(width,height)>=limit*2:
            offset+=((width+3)//4)*((height+3)//4)*block
            width,height=max(1,width//2),max(1,height//2)
            levels-=1
        size=((width+3)//4)*((height+3)//4)*block
        if offset>128 and offset+size<=len(raw):
            header=bytearray(raw[:128])
            pack_into('<IIIII',header,12,height,width,size,0,1)
            raw=header+raw[offset:offset+size]
    with Image.open(BytesIO(raw)) as image:
        image.thumbnail((limit,limit))
        return image.convert('RGBA')


def inline_model(files,text):
    """Compile a skin declared in a .def, keeping the bind bones and visible variants."""
    definitions={}
    seen=set()
    def include(match):
        key=match[1].lower().replace('\\','/').lstrip('/')
        if key in seen or key not in files.files or len(seen)>=16:
            return ''
        seen.add(key)
        return resolve(files.read(key).decode('latin1'))
    def resolve(source):
        source=re.sub(r'("(?:[^"\\]|\\.)*")|;[^\r\n]*',lambda m:m[1] or '',source)
        source=re.sub(r'\(include\s+"([^"]+)"\s*\)',include,source,flags=re.I)
        pieces=[]
        end=0
        for name,body,start,stop in preset_blocks(source):
            definitions[name]=body
            pieces.append(source[end:start])
            end=stop
        return ''.join(pieces)+source[end:]
    text=expand(resolve(text),definitions)
    # Visibility can follow a complete LODView, e.g. the other five head choices.
    stack=[[]]
    for token in re.findall(r'\{[^{}]*|\}',text):
        if token!='}':
            stack.append([token])
        elif len(stack)>1:
            parts=stack.pop()
            if re.match(r'\{visibility\s+0\s*$',parts[0],re.I):
                stack[-1].append(None)
            elif None not in parts:
                stack[-1].append(''.join(parts)+'}')
    return ''.join(filter(None,stack[0]))


def entity_path(folder,ref):
    return posixpath.normpath(posixpath.join(folder,ref)).lstrip('/').removeprefix('entity/')


def animated_attachments(text,clip):
    """Some skins omit attachment nodes whose local transforms come from the clip."""
    for name,parent in (('right_hand','hand2r'),('gun_back','ik_updown')):
        if name not in clip or '"'+name+'"' in text:
            continue
        match=re.search(r'\{bone\s+(?:\w+\s+)?"'+parent+'"',text,re.I)
        if match:
            # The placeholder has no geometry. Pose takes its entire local
            # transform from the animation under the standard GOH parent.
            text=text[:match.end()]+'{bone "'+name+'"}'+text[match.end():]
    return text


def components(text):
    # MDL matrices have three row vectors followed by a translation.
    frames=[np.eye(4)]
    for token in re.findall(r'\{[^{}]*|\}',re.sub(r'(?m)^\s*;.*','',text)):
        if token=='}':
            if len(frames)>1:
                frames.pop()
            continue
        tag,_,rest=' '.join(token[1:].split()).partition(' ')
        tag=tag.lower()
        if tag in ('matrix34','orientation','position'):
            values=np.fromstring(rest,sep=' ')
            matrix=np.eye(4)
            if values.size==12:
                matrix[:,:3]=values.reshape(4,3)
            elif values.size==9:
                matrix[:3,:3]=values.reshape(3,3)
            elif values.size==3:
                matrix[3,:3]=values
            frames[-1]=matrix@frames[-1]
        if tag=='volumeview':
            path=rest.strip('" ').lower().replace('\\','/')
            if path.endswith('.ply') and not re.search(r'lod\d|_lod(?:_\d+)?\.|_shadow|_null\.',path):
                yield path,frames[-1]
        frames.append(frames[-1])


VERTEX="""#version 330
in vec3 pos;
in vec3 skin;
uniform mat4 bones[64];
uniform vec3 origin;
in vec3 normal;
in vec2 uv;
uniform mat3 camera;
uniform vec3 center;
uniform vec3 scale;
uniform float aspect;
out vec2 texcoord;
out vec3 n;
void main() {
    mat4 bone = mix(1.,0.,skin.z)*bones[int(skin.y)] + skin.z*bones[int(skin.x)];
    vec3 view = camera * ((bone*vec4(pos,1.)).xyz-center);
    vec3 p = origin + view * scale;
    float distance = 1. - p.z;
    gl_Position = vec4(p.x, p.y*aspect, distance-.04, distance);
    n = camera * mat3(bone) * normal;
    texcoord = uv;
}
"""
FRAGMENT="""#version 330
uniform sampler2D diffuse;
uniform bool alphaTest;
uniform float objectId;
in vec2 texcoord;
in vec3 n;
out vec4 color;
void main() {
    vec4 base=texture(diffuse,texcoord);
    if(alphaTest && base.a<0.25) discard;
    vec3 N=normalize(n);
    float key=max(0.,dot(N,normalize(vec3(-0.45,0.8,0.5))));
    float rim=max(0.,dot(N,normalize(vec3(0.7,0.6,-0.4))));
    color=vec4(base.rgb*(0.67+key*0.87)+vec3(0.18,0.16,0.13)*rim,objectId);
}
"""


class Viewer:
    def __init__(self,files):
        import moderngl as gl
        self.gl=gl
        self.ctx=gl.create_standalone_context()
        self.program=self.ctx.program(vertex_shader=VERTEX,fragment_shader=FRAGMENT)
        self.root=files.layers[0]
        self.files=files
        self.equipment=Equipment(files,{})
        self.overrides={}
        for key,entry in files.files.items():
            if entry[0] and files.preview_asset(key):
                canonical=key.removeprefix('entity/').removeprefix('texture/')
                if canonical.startswith('_'):
                    canonical='common/'+canonical
                if canonical not in self.overrides or entry[0]>=files.files[self.overrides[canonical]][0]:
                    self.overrides[canonical]=key
        self.archives={}
        self.aliases={}
        self.resources=[]
        self.subject=None
        self.canvas=None
        self.textures={}
        self.diffuse={}
        self.poses={}
        self.models={}
        self.definitions={}
        self.resolved={}
        self.inline={}
        self.clips={}
        self.identity=np.tile(np.eye(4,dtype='f'),(64,1,1))

    def pack(self,name):
        if name not in self.archives:
            z=ZipFile(self.root/(name+'.pak'))
            self.archives[name]=z
            # ZipFile already indexes exact paths. Only keep aliases for
            # mixed-case entries instead of duplicating entire pack indexes.
            self.aliases[name]={lower:e.filename for e in z.infolist()
                                if (lower:=e.filename.lower())!=e.filename}
        return self.archives[name]

    def read(self,pack,path):
        key='common/'+path if pack.startswith('texture/common/') else path
        if key in self.overrides:
            return self.files.read(self.overrides[key])
        archive=self.pack(pack)
        return archive.read(self.aliases[pack].get(path,path))

    def texture(self,pack,folder,path,material):
        key=folder,posixpath.dirname(path),material
        if key in self.textures:
            return self.textures[key]
        img=None
        alpha=False
        for parent in dict.fromkeys((folder,posixpath.dirname(path))):
            try:
                mtl=entity_path(parent,material)
                data=self.read(pack,mtl)
                match=re.search(rb'\{diffuse\s+"([^"]+)"',re.sub(rb';[^\r\n]*',b'',data),re.I)
                if not match:
                    continue
                spec=match[1].decode('latin1').lower().replace('\\','/')
                if spec.startswith(('$/','/texture/common/')):
                    name=posixpath.normpath(spec.removeprefix('$/').removeprefix('/texture/common/'))
                    group=name.split('/')[0]
                    # Groups like vehicle/enumerator share common.pak. Only
                    # known base packs can supply a filesystem path here.
                    source='texture/common/'+(group if group in ('_hum','_vehicle','_weapon','_military') else 'common')
                    prefix='common/'
                else:
                    name=entity_path(posixpath.dirname(mtl),spec)
                    source=pack
                    prefix=''
                options=[name] if name.endswith(('.dds','.tga')) else [name+'.dds',name+'.tga']
                name=next((p for p in options if prefix+p in self.overrides),options[0])
                # Some vehicle materials use the same DDS both with and
                # without cutouts. Share the upload and vary the draw state.
                alpha=b'blend test' in data.lower()
                if prefix+name in self.diffuse:
                    self.textures[key]=(self.diffuse[prefix+name],alpha)
                    return self.textures[key]
                raw=self.read(source,name)
                img=diffuse_image(raw)
                name=prefix+name
                break
            except (KeyError,OSError,ValueError):
                img=None
        if img is None:
            name=None
            alpha=False
            if name in self.diffuse:
                return self.diffuse[name],alpha
            img=Image.new('RGBA',(1,1),'#79766c')
        tex=self.ctx.texture(img.size,4,img.tobytes())
        tex.build_mipmaps()
        self.resources.append(tex)
        self.textures[key]=(tex,alpha)
        self.diffuse[name]=tex
        return self.textures[key]

    def load(self,subject):
        human,name,*gear=subject
        pack='entity/humanskin' if human else 'entity/-vehicle'
        pose=None
        if human:
            model=self.model_path(pack,name)
            clip=gear[2] if len(gear)>2 else 'stand_idle_gun_01'
            if clip not in self.clips:
                def read_clip(name):
                    return tracks(self.read('properties','properties/animation/human/'+name+'.anm'))
                if clip.startswith('stand_fire_'):
                    # The final ready pose combines separate upper/lower tracks.
                    # Never loop the firing action in the recruitment menu.
                    parts=read_clip(clip+'_down')|read_clip(clip+'_up')
                    if 'breathing' not in self.clips:
                        idle=read_clip('idle/6_anim_idle_gun_2hand_high')
                        self.clips['breathing']={k:idle[k][:121,:3,:3].copy() for k in ('ik_updown','ik_leftright')}
                    ready={k:np.broadcast_to(v[-1].copy(),(240,4,4)) for k,v in parts.items()}
                    for k,rot in self.clips['breathing'].items():
                        if k in ready:
                            # Keep the feet planted and the grip fixed while the
                            # torso follows the two-handed idle's local rotations.
                            delta=np.concatenate([rot,rot[-2:0:-1]])@rot[0].T
                            ready[k]=ready[k].copy()
                            ready[k][:,:3,:3]=delta@ready[k][:,:3,:3]
                    self.clips[clip]=ready
                else:
                    self.clips[clip]=read_clip(clip)
            if (model,clip) not in self.poses:
                animation=self.clips[clip]
                self.poses[model,clip]=Pose(animated_attachments(self.model_text(pack,model),animation),animation)
            pose=self.poses[model,clip]
        meshes,bounds=self.meshes(pack,name,pose)
        anchors={}
        if human:
            for slot,item in ((62,gear[0]),(61 if len(gear)>3 and gear[3] else 63,gear[1])):
                if not item:
                    continue
                try:
                    entity=self.equipment.entity(item)
                    try:
                        extra,box=self.meshes('entity/inventory',entity,None,slot)
                    except KeyError:
                        if entity==item:
                            raise
                        extra,box=self.meshes('entity/inventory',item,None,slot)
                    if box:
                        anchors[1 if slot==62 else 2]=(slot,np.append((np.min(box,0)+np.max(box,0))*.5,np.float32(1)))
                    meshes.extend(extra)
                except (KeyError,OSError,ValueError):
                    pass
        if not meshes:
            raise ValueError('No renderable geometry')
        low,high=np.min(bounds,0),np.max(bounds,0)
        return meshes,(low+high)*.5,high-low,pose,anchors

    def model_path(self,pack,name):
        name=name.lower().replace('\\','/').removesuffix('.mdl').removesuffix('.def')
        if (pack,name) in self.resolved:
            return self.resolved[pack,name]
        if pack not in self.models:
            archive=self.pack(pack)
            paths=[e.filename.lower() for e in archive.infolist() if e.filename.lower().endswith(('.mdl','.def'))]
            prefix=pack.split('/')[1]+'/'
            paths.extend(k for k in self.overrides if k.startswith(prefix) and k.endswith(('.mdl','.def')))
            paths.sort(key=lambda p:self.files.files[self.overrides[p]][0] if p in self.overrides else 0)
            self.models[pack]={posixpath.basename(p)[:-4]:p for p in paths if p.endswith('.mdl')}
            self.definitions[pack]={posixpath.basename(p)[:-4]:p for p in paths if p.endswith('.def')}
        base=posixpath.basename(name)
        model=self.models[pack].get(base)
        definition=self.definitions[pack].get(base)
        if '/' in name:
            path=name.lstrip('/').removeprefix('entity/')
            prefix=pack.split('/')[1]+'/'
            if not path.startswith(prefix):
                path=prefix+path
            if path+'.def' in self.overrides:
                definition=path+'.def'
            elif path+'.mdl' in self.overrides:
                definition=None
                model=path+'.mdl'
        # Resolve from the entity's own folder. Several variants may ship a
        # different model under the same filename (e.g. mosin_antitank/mosin).
        if definition:
            text=re.sub(rb';[^\r\n]*',b'',self.read(pack,definition))
            match=re.search(rb'\{extension\s+"([^"]+\.mdl)"',text,re.I)
            if match:
                ref=match[1].decode('latin1').lower().replace('\\','/')
                target=entity_path(posixpath.dirname(definition),ref)
                if target in self.overrides or target in self.aliases[pack] or target in self.pack(pack).NameToInfo:
                    model=target
            elif re.search(rb'\{skeleton\b',text,re.I):
                model=definition
        if not model:
            raise KeyError(name)
        self.resolved[pack,name]=model
        return model

    def model_text(self,pack,model):
        if not model.endswith('.def'):
            return self.read(pack,model).decode('latin1')
        if model not in self.inline:
            self.inline[model]=inline_model(self.files,self.read(pack,model).decode('latin1'))
        return self.inline[model]

    def meshes(self,pack,name,pose,slot=0):
        model=self.model_path(pack,name)
        folder=posixpath.dirname(model)
        text=self.model_text(pack,model)
        meshes=[]
        bounds=[]
        for file,matrix in components(text):
            path=entity_path(folder,file)
            try:
                data=self.read(pack,path)
            except KeyError:
                continue
            previous=None
            for verts,indices,material in geometry(data,pose,slot):
                if verts is not previous:
                    previous=verts
                    self.transform(verts,matrix,pose,slot)
                    vb=self.ctx.buffer(verts)
                    self.resources.append(vb)
                # Unreferenced padding vertices in older exports can contain
                # arbitrary floats. Only visible triangles frame the camera.
                points=verts[indices,:3]
                bounds.extend((points.min(0),points.max(0)))
                texture=self.texture(pack,folder,path,material)
                ib=self.ctx.buffer(indices)
                vao=self.ctx.vertex_array(self.program,[(vb,'3f 3f 2f 3f','pos','normal','uv','skin')],ib,index_element_size=2)
                self.resources.extend((vao,ib))
                meshes.append((vao,texture,slot))
        return meshes,bounds

    @staticmethod
    def transform(verts,matrix,pose,slot):
        # Skin vertices are local to their MDL node too. Some legacy skins
        # have the origin near the head, not at ground level.
        verts[:,:3]=verts[:,:3]@matrix[:3,:3]+matrix[3,:3]
        verts[:,3:6]=verts[:,3:6]@matrix[:3,:3]
        if not pose:
            if slot in (61,63):
                verts[:,1]*=-1
                verts[:,4]*=-1
                if slot==63:
                    verts[:,1]-=1.3
                    verts[:,2]-=.32
        if slot==61:
            verts[:,1:3]*=-1
            verts[:,1]+=2.4
            verts[:,4:6]*=-1

    def clear(self):
        for obj in self.resources:
            obj.release()
        self.resources.clear()
        self.textures.clear()
        self.diffuse.clear()
        self.poses.clear()
        self.parts={}
        self.subject=None

    def release_canvas(self):
        if self.canvas is not None:
            # A ModernGL framebuffer only releases its own object. The
            # simple_framebuffer color and depth renderbuffers are ours.
            attachments=(*self.canvas.color_attachments,self.canvas.depth_attachment)
            self.canvas.release()
            for attachment in attachments:
                attachment.release()
            self.canvas=None

    def render(self,subjects,size,angle,tilt=0,zoom=1,pan=(0,0,0),clock=None,view=None,focus_part=0):
        if self.subject!=subjects:
            self.clear()
            self.parts={s:self.load(s) for s in dict.fromkeys(subjects)}
            self.subject=subjects
        w,h=size
        if self.canvas is None or self.canvas.size!=size:
            self.release_canvas()
            self.canvas=self.ctx.simple_framebuffer(size,components=4)
        self.canvas.use()
        self.ctx.enable(self.gl.DEPTH_TEST)
        self.canvas.clear(0,0,0,0)
        self.program['aspect'].value=w/h
        orbit=basis(angle,tilt)
        clock=time.monotonic() if clock is None else clock
        count=len(subjects)
        view=view or lineup(count)
        if focus_part:
            idx=round(view[0])
            if 0<=idx<count:
                subject=subjects[idx]
                _,center,_,pose,anchors=self.parts[subject]
                if focus_part in anchors:
                    slot,point=anchors[focus_part]
                    anchor=(point @ pose.frames[0,slot])[:3]-center
                    if subject[4].startswith('stand_fire_'):
                        anchor=basis(.14,0).T @ basis(0,0) @ anchor
                    pan=pan+anchor*min(h*.94/35.2,w*view[1]/37.8)/w
        for i,subject in enumerate(subjects):
            human=subject[0]
            # One camera for the whole formation. Keep pan in world coordinates.
            origin=orbit @ (np.array([0,(i-view[0])*view[1],0])-pan)*zoom
            if human and (abs(origin[0])*2>1-origin[2]+.42*zoom or origin[2]>1+.3*zoom):
                continue
            meshes,center,extent,pose,_=self.parts[subject]
            matrices=pose.frames[(int(clock*30)+i*31)%pose.count] if pose else self.identity
            self.program['bones'].write(matrices.tobytes())
            yaw=angle+(0 if human else (0 if 'mortar' in subject[1] or 'sgrw' in subject[1] else .9))
            pitch=(.015 if human else .14)+tilt
            if human and subject[4].startswith('stand_fire_'):
                yaw+=.14
            elif not human and 'sgrw' in subject[1]:
                pitch=tilt
            camera=basis(yaw,pitch)
            radius=max(math.hypot(*extent[:2]),extent[2],.1)
            if human:
                factor=zoom*min(h*.94/35.2,w*view[1]/37.8)
            else:
                factor=zoom*min(w/count*.92/radius,h*.91/max(extent[2]+radius*.08,.1))
                if self.overrides and self.model_path('entity/-vehicle',subject[1]) in self.overrides:
                    # Fit the nearest corners of tall trucks at the initial
                    # camera pitch. Keep scale fixed as the player orbits.
                    initial=basis(yaw-angle,pitch-tilt)
                    for axis,limit in ((initial[0],.94/count),(initial[1],.94*h/w)):
                        span=max(np.abs(axis*sign+initial[2]*limit/2)@extent for sign in (-1,1))
                        factor=min(factor,zoom*w*limit/max(span,.1))
            self.program['camera'].write(camera.T.copy().tobytes())
            self.program['center'].value=tuple(center)
            self.program['origin'].value=(2*origin[0],2*origin[1],origin[2])
            self.program['scale'].value=(2*factor/w,2*factor/w,factor/w)
            # Carry the depth-tested object ID in alpha during the single readback.
            for vao,(texture,alpha),slot in meshes:
                part=1 if slot==62 else 2 if slot in (61,63) else 0
                self.program['objectId'].value=(3*i+1+part)/255
                self.program['alphaTest'].value=alpha
                texture.use()
                vao.render()
        frame=Image.frombytes('RGBA',size,self.canvas.read(components=4),'raw','RGBA',0,-1)
        self.picks=frame.getchannel('A')
        frame.putalpha(self.picks.point([0]+[255]*255))
        return frame

    def close(self):
        self.clear()
        for archive in self.archives.values():
            archive.close()
        self.release_canvas()
        self.program.release()
        self.ctx.release()
