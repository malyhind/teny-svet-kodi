"""RFC8216 packed MP3/ADTS timestamp metadata; codec work remains outside Python."""
from __future__ import absolute_import,division,unicode_literals
import struct,zlib
from .mp4_audio import Input
from .compressed_audio import frames as elementary
from .errors import require

OWNER=b'com.apple.streaming.transportStreamTimestamp\0'
def synchsafe(raw):
    values=bytearray(raw);require(len(values)==4 and all(v<128 for v in values),'source.invalid_hls');return sum(v<<(21-7*i) for i,v in enumerate(values))

def stamp(source):
    header=source.read(10);require(header[:3]==b'ID3' and bytearray(header)[3] in (3,4),'media.timestamp_missing');version=bytearray(header)[3];flags=bytearray(header)[5];size=synchsafe(header[6:10]);remaining=size;result=None
    if flags&64:
        length=source.read(4);amount=synchsafe(length) if version==4 else struct.unpack('>I',length)[0]+4;require(4<=amount<=remaining,'source.invalid_hls');source.skip(amount-4);remaining-=amount
    while remaining>=10:
        frame=source.read(10);remaining-=10
        if frame==b'\0'*10:source.skip(remaining);remaining=0;break
        length=synchsafe(frame[4:8]) if version==4 else struct.unpack('>I',frame[4:8])[0];format_flags=bytearray(frame)[9];require(length<=remaining,'source.invalid_hls');remaining-=length
        if frame[:4]!=b'PRIV':source.skip(length);continue
        # Known PRIV payloads are tiny. Other owners, including large unrelated
        # metadata, are discarded incrementally rather than retained with audio.
        if version==4 and format_flags&4 or version==3 and format_flags&64:source.skip(length);continue
        compressed=bool(format_flags&(8 if version==4 else 128));unsync=bool(flags&128 or version==4 and format_flags&2)
        require(not compressed or version!=4 or format_flags&1,'source.invalid_hls')
        prefix=1 if format_flags&(64 if version==4 else 32) else 0
        prefix+=4 if version==4 and format_flags&1 or version==3 and compressed else 0
        require(length>=prefix,'source.invalid_hls');source.skip(prefix);length-=prefix
        if compressed:
            decoder=zlib.decompressobj();body=bytearray();left=length;tail=b''
            while left:
                raw=source.read(min(4096,left));left-=len(raw)
                if unsync:
                    raw=tail+raw;tail=b''
                    if left and raw.endswith(b'\xff'):raw=raw[:-1];tail=b'\xff'
                    raw=raw.replace(b'\xff\0',b'\xff')
                if len(body)<=len(OWNER)+8:body.extend(decoder.decompress(raw,len(OWNER)+9-len(body)))
            body=bytes(body)
        else:
            head=source.read(min(length,len(OWNER)));length-=len(head)
            if head!=OWNER:source.skip(length);continue
            require(length<=16,'media.timestamp_missing');body=head+source.read(length)
        if unsync and not compressed:body=body.replace(b'\xff\0',b'\xff')
        if body.startswith(OWNER):
            value=body[len(OWNER):];require(len(value)==8,'media.timestamp_missing');value=struct.unpack('>Q',value)[0];require(value<(1<<33),'media.timestamp_missing');result=value/90.
    if remaining:source.skip(remaining)
    if version==4 and flags&16:
        footer=source.read(10);require(footer[:3]==b'3DI','source.invalid_hls')
    require(result is not None,'media.timestamp_missing');return result

def frames(chunks,cancel=None):
    source=Input(chunks,cancel);iterator=None
    try:
        origin=stamp(source)
        def encoded():
            if source.buffer:yield bytes(source.buffer);source.buffer=bytearray()
            for raw in source.chunks:yield raw
        iterator=elementary(encoded(),cancel)
        for frame in iterator:
            frame.update(pts_ms=origin+frame['pts_ms'],dts_ms=None,duration_ms=frame['samples']*1000./frame['rate']);yield frame
    finally:
        try:
            if iterator:iterator.close()
        finally:source.close()
