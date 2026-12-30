"""Decode local GOH idle tracks and generate skin and equipment transforms."""
import re
from struct import unpack_from
import numpy as np


def skeleton(text):
    stack=[('',np.eye(4))]
    parents={}
    bind={}
    for token in re.findall(r'\{[^{}]*|\}',re.sub(r'(?m)^\s*;.*','',text)):
        if token=='}':
            name,matrix=stack.pop()
            if name:
                bind[name]=matrix
            continue
        tag,_,rest=' '.join(token[1:].split()).partition(' ')
        tag=tag.lower()
        parent,transform=stack[-1]
        if tag=='bone':
            name=rest.split('"')[1]
            parents[name]=parent
            stack.append((name,transform))
            continue
        if tag in ('matrix34','orientation','position'):
            values=np.fromstring(rest,sep=' ')
            matrix=np.eye(4)
            if values.size==12:
                matrix[:,:3]=values.reshape(4,3)
            elif values.size==9:
                matrix[:3,:3]=values.reshape(3,3)
            elif values.size==3:
                matrix[3,:3]=values
            transform=matrix@transform
            stack[-1]=parent,transform
        stack.append(('',transform))
    return parents,bind


def tracks(data):
    if not data.startswith(b'EANM') or data[16:20]!=b'BMAP':
        raise ValueError('Unrecognized animation')
    names=[]
    i=24
    for _ in range(unpack_from('<I',data,20)[0]):
        n=unpack_from('<I',data,i)[0]
        names.append(data[i+4:i+4+n].decode('ascii'))
        i+=4+n
    frames=[]
    channels=np.zeros((len(names),7))
    channels[:,6]=1
    while data[i:i+4]==b'FRM2':
        count=data[i+6]
        i+=7
        for _ in range(count):
            index,flags=unpack_from('<BH',data,i)
            i+=3
            if flags&1:
                channels[index,:3]=unpack_from('<3f',data,i)
                i+=12
            if flags&2:
                channels[index,3:6]=unpack_from('<3f',data,i)
                channels[index,6]=-1 if flags&4 else 1
                i+=12
        frames.append(channels.copy())
    values=np.array(frames)
    x,y,z,sign=values[:,:,3:].transpose(2,0,1)
    w=sign*np.sqrt(np.maximum(0,1-x*x-y*y-z*z))
    matrices=np.zeros((*x.shape,4,4))
    matrices[:,:,0,:3]=np.stack((1-2*(y*y+z*z),2*(x*y+w*z),2*(x*z-w*y)),axis=-1)
    matrices[:,:,1,:3]=np.stack((2*(x*y-w*z),1-2*(x*x+z*z),2*(y*z+w*x)),axis=-1)
    matrices[:,:,2,:3]=np.stack((2*(x*z+w*y),2*(y*z-w*x),1-2*(x*x+y*y)),axis=-1)
    matrices[:,:,3,:3]=values[:,:,:3]
    matrices[:,:,3,3]=1
    return dict(zip(names,matrices.transpose(1,0,2,3)))


class Pose:
    def __init__(self,text,clip):
        parents,bind=skeleton(text)
        self.ids={}
        self.count=len(clip['body'])
        self.frames=np.tile(np.eye(4,dtype='f'),(self.count,64,1,1))
        world={'':np.eye(4)}
        for name,parent in parents.items():
            local=clip.get(name)
            if local is not None and name in ('basis','foot1l','ik_chain03','ik_chain04'):
                local=local.copy()
                if name=='foot1l':
                    local[:,:3,:3]=local[:,:3,:3].transpose(0,2,1).copy()
                local[:,2,:3]*=-1
            if local is None:
                local=bind[name]@np.linalg.inv(bind[parent]) if parent else bind[name]
            world[name]=local@world[parent]
            if len(self.ids)<60:
                idx=self.ids[name]=len(self.ids)+1
                self.frames[:,idx]=np.linalg.inv(bind[name])@world[name]
        if 'gun_back' in world:
            self.frames[:,61]=world['gun_back']
        self.frames[:,62]=world['head']
        self.frames[:,63]=world['right_hand']

    def weights(self,data,header,raw):
        out=np.zeros((len(raw),3),'f')
        out[:,2]=1
        if raw.shape[1]!=14 or data[32:36]!=b'SKIN':
            return out
        n=unpack_from('<I',data,36)[0]
        pos=40
        names=[]
        for _ in range(min(n,256)):
            size=data[pos]
            names.append(data[pos+1:pos+1+size].decode('latin1'))
            pos+=1+size
        palette=header.lower().split(b'.mtl')[-1]
        lookup=np.zeros(256)
        for i,idx in enumerate(palette[1:257]):
            if 0<idx<=len(names):
                lookup[i]=self.ids.get(names[idx-1],0)
        codes=raw[:,4].copy().view('u1').reshape(-1,4)
        out[:,:2]=lookup[codes[:,:2]]
        out[:,2]=raw[:,3]
        return out
