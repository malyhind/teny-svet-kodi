from __future__ import absolute_import, division, unicode_literals
import bisect
import math
from collections import OrderedDict
from .image import Image
from .errors import require

IDENTITY=(1.0,0.0,0.0,1.0,0.0,0.0)

def compose(left,right):
    a,b,c,d,x,y=left;e,f,g,h,u,v=right
    return (a*e+c*f,b*e+d*f,a*g+c*h,b*g+d*h,a*u+c*v+x,b*u+d*v+y)

def inverse(matrix):
    a,b,c,d,x,y=matrix;det=a*d-b*c
    if abs(det)<1e-14:return None
    return (d/det,-b/det,-c/det,a/det,(c*y-d*x)/det,(b*x-a*y)/det)

def point(matrix,x,y):
    a,b,c,d,tx,ty=matrix;return a*x+c*y+tx,b*x+d*y+ty

def sample(episode,time_ms):
    positions=[list(p) for p in episode['initial']]
    time_ms=max(0,min(float(time_ms),episode['action_ms']))
    for track in episode.get('tracks',[]):
        keys=track['keys'];times=[k[0] for k in keys];i=bisect.bisect_right(times,time_ms)-1
        if i<0:continue
        if i+1==len(keys):value=keys[i][1:]
        else:
            first,second=keys[i],keys[i+1];fraction=(time_ms-first[0])/(second[0]-first[0])
            value=[first[j]+(second[j]-first[j])*fraction for j in range(1,9)]
        positions[int(track['node'])]=value
    poses=list(episode.get('initial_poses',[None]*len(positions)))
    for track in episode.get('pose_tracks',[]):
        keys=track['keys'];i=bisect.bisect_right([k[0] for k in keys],time_ms)-1
        if i>=0:poses[int(track['node'])]=keys[i][1]
    return positions,poses

class Light(object):
    def __init__(self,style='warm',side='rear',x=0.5,y=0.5,distance=1.0,object_distance=0.0,radius=0.0,samples=9,mirror=False):
        require(style in ('white','warm','theatrical','inverse') and side in ('front','rear'),'scene.invalid_light')
        require(distance>0 and 0<=object_distance<distance and radius>=0,'scene.invalid_light_geometry')
        self.style,self.side,self.x,self.y=style,side,x,y
        self.distance,self.object_distance,self.radius,self.samples,self.mirror=distance,object_distance,radius,max(1,int(samples)),mirror

    def sources(self):
        if self.object_distance==0 or self.radius==0:return [(self.x,self.y)]
        count=max(1,(self.samples-1)//2);result=[(self.x,self.y)]
        for i in range(count):
            angle=i*math.pi*(3-math.sqrt(5));radius=self.radius*math.sqrt((i+0.5)/count)
            dx,dy=math.cos(angle)*radius,math.sin(angle)*radius
            result.extend([(self.x+dx,self.y+dy),(self.x-dx,self.y-dy)])
        return result

    def projection(self,source,width,height):
        factor=self.distance/(self.distance-self.object_distance)
        return (factor,0,0,factor,(1-factor)*source[0]*width,(1-factor)*source[1]*height)

class Renderer(object):
    def __init__(self,scene,load_image,pose_image=None,cache_budget=32*1024*1024):
        self.scene,self.load_image,self.pose_image=scene,load_image,pose_image
        self.images,self.cache,self.cache_size,self.cache_budget={},OrderedDict(),0,cache_budget

    def image(self,name):
        if name not in self.images:self.images[name]=self.load_image(name)
        return self.images[name]

    def mask(self,episode,time_ms,width,height,light,view='shadow',cancel=None):
        positions,poses=sample(episode,time_ms)
        optical=(light.distance,light.object_distance,light.x,light.y,light.radius,light.samples) if light.object_distance else (0,)
        fingerprint=(tuple(tuple(p) for p in positions),tuple(poses),width,height,optical,view)
        if fingerprint in self.cache:
            value=self.cache.pop(fingerprint);self.cache[fingerprint]=value;return value
        nodes=self.scene['nodes'];sw,sh=self.scene['width'],self.scene['height']
        scale=(width/sw,0,0,height/sh,0,0);sources=light.sources();accum=[0.0]*(width*height)
        for source in sources:
            trans=[1.0]*(width*height)
            for i,node in enumerate(nodes):
                if cancel and cancel():return None
                values=positions[i];opacity=max(0,min(1,values[6]))
                if opacity==0:continue
                if node.get('figure_id') and self.pose_image:
                    sharp,soft=self.pose_image(node['figure_id'],poses[i],view)
                else:
                    sharp=self.image(node['image']);soft=self.image(node.get('image_soft',node['image']))
                matrix=compose(scale,compose(light.projection(source,sw,sh),tuple(values[:6])))
                inv=inverse(matrix)
                if inv is None:continue
                bx,by,bw,bh=node['bounds'];corners=[point(matrix,x,y) for x,y in [(bx,by),(bx+bw,by),(bx,by+bh),(bx+bw,by+bh)]]
                minx=max(0,int(math.floor(min(p[0] for p in corners))));maxx=min(width,int(math.ceil(max(p[0] for p in corners))))
                miny=max(0,int(math.floor(min(p[1] for p in corners))));maxy=min(height,int(math.ceil(max(p[1] for p in corners))))
                softness=max(0,min(1,values[7]));cutout=node.get('role')=='cutout'
                for y in range(miny,maxy):
                    for x in range(minx,maxx):
                        lx,ly=point(inv,x+0.5,y+0.5);u=(lx-bx)/bw*sharp.width-0.5;v=(ly-by)/bh*sharp.height-0.5
                        alpha=sharp.alpha_bilinear(u,v)*(1-softness)+soft.alpha_bilinear(u,v)*softness
                        alpha*=opacity;index=y*width+x
                        trans[index]=1-(1-trans[index])*(1-alpha) if cutout else trans[index]*(1-alpha)
            for i,value in enumerate(trans):accum[i]+=1-value
        mask=bytearray(int(max(0,min(255,round(value/len(sources)*255)))) for value in accum)
        if len(mask)<=self.cache_budget:
            while self.cache and self.cache_size+len(mask)>self.cache_budget:
                _,old=self.cache.popitem(last=False);self.cache_size-=len(old)
            self.cache[fingerprint]=mask;self.cache_size+=len(mask)
        return mask

    def render(self,episode,time_ms,width=640,height=360,light=None,view='shadow',cancel=None):
        light=light or Light();mask=self.mask(episode,time_ms,width,height,light,view,cancel)
        if mask is None:return None
        rgba=bytearray(width*height*4)
        for y in range(height):
            for x in range(width):
                source_x=width-1-x if light.mirror else x;shadow=mask[y*width+source_x]/255.0
                if light.style=='inverse':value=[int(round(shadow*255))]*3
                else:
                    color=(255,255,255) if light.style=='white' else (255,243,211)
                    exposure=1.0
                    if light.style=='theatrical':
                        radius2=((x/width-light.x)*1.6)**2+((y/height-light.y)*1.6)**2
                        exposure=0.38+0.62*math.exp(-radius2*1.5)
                    value=[int(round(c*exposure*(1-shadow))) for c in color]
                index=(y*width+x)*4;rgba[index:index+4]=bytearray(value+[255])
        return Image(width,height,rgba)
