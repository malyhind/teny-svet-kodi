"""Fragmented ISO BMFF sample metadata; reuse the existing bounded data reader."""
from __future__ import absolute_import,division,unicode_literals
import struct
from .mp4_audio import Movie as AudioMovie,boxes,child,uint,config,descriptors
from .video_packets import specification
from .errors import require

def edit_shift(trak,scale,movie_scale):
    edts=child(trak,b'edts',False)
    if edts is None:return 0
    elst=child(edts,b'elst',False)
    if elst is None:return 0
    version=bytearray(elst)[0];count=uint(elst,4);position=8;delay=0;shift=None
    for unused in range(count):
        wide=version==1;duration=uint(elst,position,8 if wide else 4);offset=position+(8 if wide else 4)
        require(offset+(12 if wide else 8)<=len(elst),'source.invalid_hls');media=struct.unpack_from('>q' if wide else '>i',elst,offset)[0];rate=uint(elst,offset+(8 if wide else 4));require(rate==0x10000,'media.edit_list_unsupported')
        if media==-1:delay+=duration*1000./movie_scale
        else:require(media>=0 and shift is None,'media.edit_list_unsupported');shift=delay-media*1000./scale
        position+=20 if wide else 12
    return shift or 0

class Movie(AudioMovie):
    def __init__(self,initialization,media='video'):
        self.tracks={};self.descriptions={};self.defaults={};self.time={};self.selected=None;matched=0;moov=child(initialization,b'moov');mvhd=child(moov,b'mvhd',False)
        movie_scale=uint(mvhd,20 if bytearray(mvhd)[0]==1 else 12) if mvhd else 1000;require(movie_scale>0,'source.invalid_hls')
        for kind,body in boxes(moov):
            if kind==b'mvex':
                for name,data in boxes(body):
                    if name==b'trex':self.defaults[uint(data,4)]={'description':uint(data,8),'duration':uint(data,12),'size':uint(data,16),'flags':uint(data,20)}
            if kind!=b'trak':continue
            tkhd=child(body,b'tkhd');track=uint(tkhd,20 if bytearray(tkhd)[0]==1 else 12);mdia=child(body,b'mdia');mdhd=child(mdia,b'mdhd');scale=uint(mdhd,20 if bytearray(mdhd)[0]==1 else 12);require(scale>0,'source.invalid_hls')
            handler=child(mdia,b'hdlr')[8:12]
            if handler!=(b'vide' if media=='video' else b'soun'):continue
            matched+=1
            minimum=child(mdia,b'minf');dinf=child(minimum,b'dinf',False)
            if dinf:
                dref=child(dinf,b'dref')
                for name,reference in boxes(dref[8:]):require(uint(reference,0)&1,'source.restricted')
            stsd=child(child(minimum,b'stbl'),b'stsd');entries=list(boxes(stsd[8:]));require(len(entries)==uint(stsd,4),'source.invalid_hls');descriptions={}
            for index,(kind,entry) in enumerate(entries,1):
                require(kind not in (b'encv',b'enca'),'source.restricted')
                if media=='audio':
                    if kind!=b'mp4a':continue
                    version=uint(entry,8,2);offset=28+(16 if version==1 else 36 if version==2 else 0);esds=child(entry[offset:],b'esds');asc=descriptors(esds[4:]);require(asc,'source.invalid_hls');spec=config(asc)
                else:
                    if kind not in (b'avc1',b'avc3',b'hvc1',b'hev1'):continue
                    require(len(entry)>=78,'source.invalid_hls');codec=child(entry[78:],b'avcC' if kind in (b'avc1',b'avc3') else b'hvcC');sar=child(entry[78:],b'pasp',False);aspect=(uint(sar,0),uint(sar,4)) if sar else (1,1)
                    spec=specification(b'H264' if kind in (b'avc1',b'avc3') else b'HEVC',uint(entry,24,2),uint(entry,26,2),codec,aspect);spec={'codec':'h264' if kind in (b'avc1',b'avc3') else 'hevc','video_spec':spec}
                descriptions[index]=dict(spec,timescale=scale,timeline_shift_ms=edit_shift(body,scale,movie_scale))
            if descriptions:
                self.descriptions[track]=descriptions;self.tracks[track]=descriptions[min(descriptions)]
                if self.selected is None:self.selected=track
        require(self.tracks,'source.video_unavailable' if media=='video' else 'audio.decoder_unavailable' if matched else 'audio.pcm_source_unavailable')
    def runs(self,moof,origin):
        packets=AudioMovie.runs(self,moof,origin)
        for packet in packets:
            shift=packet['timeline_shift_ms'];packet['pts_ms']+=shift;packet['dts_ms']+=shift
        return packets
