from __future__ import absolute_import, division, unicode_literals
import binascii
import struct
import zlib
from .errors import require, TenyError
from .compat import atomic_write

def _chunk(kind,data):
    return struct.pack('>I',len(data))+kind+data+struct.pack('>I',binascii.crc32(kind+data)&0xffffffff)

class Image(object):
    def __init__(self,width,height,rgba):
        require(width>0 and height>0 and len(rgba)==width*height*4,'format.bitmap_size')
        self.width,self.height,self.rgba=width,height,bytearray(rgba)

    @classmethod
    def solid(cls,width,height,color=(0,0,0,255)):
        return cls(width,height,bytearray(color)*(width*height))

    @classmethod
    def png(cls,data):
        require(data[:8]==b'\x89PNG\r\n\x1a\n','format.not_png')
        offset=8;compressed=[];palette=[];transparency=None;header=None
        while offset<len(data):
            require(offset+12<=len(data),'format.corrupt_png')
            size=struct.unpack('>I',data[offset:offset+4])[0];kind=data[offset+4:offset+8]
            payload=data[offset+8:offset+8+size]
            require(len(payload)==size and offset+12+size<=len(data),'format.corrupt_png')
            crc=struct.unpack('>I',data[offset+8+size:offset+12+size])[0]
            require((binascii.crc32(kind+payload)&0xffffffff)==crc,'format.corrupt_png')
            if kind==b'IHDR':header=struct.unpack('>IIBBBBB',payload)
            elif kind==b'PLTE':
                raw=bytearray(payload);palette=[tuple(raw[i:i+3]) for i in range(0,len(raw),3)]
            elif kind==b'tRNS':transparency=bytearray(payload)
            elif kind==b'IDAT':compressed.append(payload)
            elif kind==b'IEND':break
            offset+=size+12
        require(header is not None,'format.corrupt_png')
        width,height,depth,color,compression,filter_method,interlace=header
        require(color in (0,2,3,4,6) and depth in (1,2,4,8,16) and compression==0 and filter_method==0 and interlace in (0,1),'format.unsupported_png')
        require(depth>=8 or color in (0,3),'format.invalid_png')
        channels={0:1,2:3,3:1,4:2,6:4}[color];pixelbytes=max(1,(channels*depth+7)//8)
        raw=bytearray(zlib.decompress(b''.join(compressed)));cursor=0
        result=bytearray(width*height*4)
        passes=[(0,0,1,1)] if not interlace else [(0,0,8,8),(4,0,8,8),(0,4,4,8),(2,0,4,4),(0,2,2,4),(1,0,2,2),(0,1,1,2)]
        for x0,y0,dx,dy in passes:
            pw=max(0,(width-x0+dx-1)//dx);ph=max(0,(height-y0+dy-1)//dy)
            if not pw or not ph:continue
            size=(pw*channels*depth+7)//8;previous=bytearray(size)
            for row in range(ph):
                require(cursor+size+1<=len(raw),'format.corrupt_png')
                mode=raw[cursor];cursor+=1;line=bytearray(raw[cursor:cursor+size]);cursor+=size
                require(mode<=4,'format.corrupt_png')
                for i in range(size):
                    left=line[i-pixelbytes] if i>=pixelbytes else 0;up=previous[i];corner=previous[i-pixelbytes] if i>=pixelbytes else 0
                    if mode==1:line[i]=(line[i]+left)&255
                    elif mode==2:line[i]=(line[i]+up)&255
                    elif mode==3:line[i]=(line[i]+((left+up)//2))&255
                    elif mode==4:
                        base=left+up-corner;a=abs(base-left);b=abs(base-up);c=abs(base-corner)
                        line[i]=(line[i]+(left if a<=b and a<=c else up if b<=c else corner))&255
                for col in range(pw):
                    if depth<8:
                        value=(line[col*depth//8]>>(8-depth-(col*depth%8)))&((1<<depth)-1)
                        values=[value]
                    elif depth==16:
                        start=col*channels*2;values=[(line[start+j*2]<<8)|line[start+j*2+1] for j in range(channels)]
                    else:values=list(line[col*channels:(col+1)*channels])
                    if color==3:
                        require(values[0]<len(palette),'format.corrupt_png');rgb=palette[values[0]]
                        rgba=rgb+(transparency[values[0]] if transparency is not None and values[0]<len(transparency) else 255,)
                    else:
                        alpha=255
                        if color in (0,2) and transparency is not None:
                            transparent=[(transparency[j*2]<<8)|transparency[j*2+1] for j in range(channels)]
                            if values==transparent:alpha=0
                        normalized=[v>>8 for v in values] if depth==16 else [v*255//((1<<depth)-1) for v in values] if depth<8 else values
                        if color==0:rgba=(normalized[0],)*3+(alpha,)
                        elif color==2:rgba=tuple(normalized)+(alpha,)
                        elif color==4:rgba=(normalized[0],)*3+(normalized[1],)
                        else:rgba=tuple(normalized)
                    target=((y0+row*dy)*width+x0+col*dx)*4;result[target:target+4]=bytearray(rgba)
                previous=line
        return cls(width,height,result)

    def png_bytes(self):
        stride=self.width*4
        rows=b''.join(b'\x00'+bytes(self.rgba[y*stride:(y+1)*stride]) for y in range(self.height))
        return b'\x89PNG\r\n\x1a\n'+_chunk(b'IHDR',struct.pack('>IIBBBBB',self.width,self.height,8,6,0,0,0))+_chunk(b'IDAT',zlib.compress(rows,2))+_chunk(b'IEND',b'')

    def save(self,path):atomic_write(path,self.png_bytes())

    def alpha(self,x,y):
        if x<0 or y<0 or x>=self.width or y>=self.height:return 0.0
        return self.rgba[(int(y)*self.width+int(x))*4+3]/255.0

    def alpha_bilinear(self,x,y):
        import math
        x0,y0=int(math.floor(x)),int(math.floor(y));fx,fy=x-x0,y-y0
        return ((1-fx)*self.alpha(x0,y0)+fx*self.alpha(x0+1,y0))*(1-fy)+((1-fx)*self.alpha(x0,y0+1)+fx*self.alpha(x0+1,y0+1))*fy
