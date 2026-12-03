"""Source-only FLAC and ALAC file adapters.

Transport, VFS, selected PCM cache and the audio bus remain the common ports.
No ctypes, executable, external URL reader or whole-track decoder allocation.
"""
from __future__ import absolute_import,division,unicode_literals
import array,math,os
from .compat import open_vfs,urlsplit
from .errors import TenyError,require
from .pcm_resample import convert

# RFC9639 section9.1.3: default channel order for one through eight channels.
# Speaker bit numbers follow WAVEFORMATEXTENSIBLE_CHANNEL_MASK in section8.6.2.
FLAC_LAYOUTS=((2,),(0,1),(0,1,2),(0,1,4,5),(0,1,2,4,5),
              (0,1,2,3,4,5),(0,1,2,3,8,9,10),(0,1,2,3,4,5,9,10))

def flac_stereo(frame,cancel=None):
    channels=frame['channels'];mask=frame.get('channel_mask')
    positions=frame.get('positions')
    if positions is None:positions=FLAC_LAYOUTS[channels-1] if mask is None else tuple(i for i in range(18) if mask&(1<<i))[:channels]
    require(mask is None or mask>=0,'audio.compressed_header')
    # A sole centre channel is mono. Unassigned channels are not speakers;
    # the RFC explicitly permits a mask to identify fewer than all channels.
    mono=channels==1 and positions==(2,)
    q=math.sqrt(.5)
    weights={0:(1.,0.),1:(0.,1.),2:(q,q),3:(0.,0.),4:(q,0.),5:(0.,q),
             6:(1.,0.),7:(0.,1.),8:(.5,.5),9:(q,0.),10:(0.,q),
             11:(.5,.5),12:(q,0.),13:(.5,.5),14:(0.,q),15:(q,0.),16:(.5,.5),17:(0.,q)}
    matrix=[weights[p] for p in positions]
    normal=max([1.]+[sum(abs(row[side]) for row in matrix) for side in (0,1)])
    scale=float(1<<(frame['depth']-1));samples=frame['samples'];output=array.array('f')
    for i in range(len(samples[0])):
        if i%1024==0 and cancel and cancel():raise TenyError('job.cancelled')
        if mono:
            value=samples[0][i]/scale;output.extend((value,value))
        else:
            for side in (0,1):output.append(sum(samples[ch][i]*row[side] for ch,row in enumerate(matrix))/(scale*normal))
        if len(output)==8192:yield output;output=array.array('f')
    if output:yield output

def flac_records(source,cancel=None,statistics=None):
    from .vendor.pyflac.decoder import Decoder as Flac,Invalid as BadFlac,Cancelled as FlacCancelled
    iterator=None
    try:
        decoder=Flac(source,cancel);iterator=decoder.records()
        for frame in iterator:
            for pcm in flac_stereo(frame,cancel):yield None,frame['rate'],pcm
        if statistics is not None:statistics.update(decoder.statistics)
    except FlacCancelled:raise TenyError('job.cancelled')
    except BadFlac as error:raise TenyError('audio.compressed_header',str(error))
    finally:
        if iterator:iterator.close()

def alac_records(source,cancel=None,statistics=None):
    from .m4a_source import Source
    from .vendor.pyalac.decoder import Decoder as Alac,Invalid as BadAlac,Cancelled as AlacCancelled
    try:
        movie=Source(source,cancel);description=movie.description(1)
        require(description['codec']=='alac','audio.decoder_unavailable',extension='.m4a')
        decoder=Alac(description['config'],cancel);rate=decoder.config['rate']
        for start,duration in movie.edits():
            if start==-1:
                frames=duration*rate//movie.movie_scale
                while frames:
                    if cancel and cancel():raise TenyError('job.cancelled')
                    count=min(frames,4096);yield None,rate,array.array('f',[0.])*(count*2);frames-=count
                continue
            stop=None if duration is None else start+duration*movie.scale//movie.movie_scale
            for packet in movie.packets(start,stop):
                require(packet['codec']=='alac','audio.decoder_unavailable',extension='.m4a')
                if packet['config']!=description['config']:description=packet;decoder=Alac(packet['config'],cancel)
                frame=decoder.frame(packet['data']);rate=frame['rate'];size=len(frame['samples'][0])
                first=max(0,(start-packet['start'])*rate//movie.scale)
                last=size if stop is None else min(size,max(0,(stop-packet['start'])*rate//movie.scale))
                if first>=last:continue
                if first or last<size:frame['samples']=[channel[first:last] for channel in frame['samples']]
                for pcm in flac_stereo(frame,cancel):yield None,rate,pcm
        if statistics is not None:statistics.update(decoder.statistics,maximum_input_read=movie.maximum_read)
    except AlacCancelled:raise TenyError('job.cancelled')
    except BadAlac as error:raise TenyError('audio.compressed_header',str(error))

def blocks(path,cancel=None,progress=None):
    extension=os.path.splitext(urlsplit(path).path)[1].lower()
    require(extension in ('.flac','.m4a'),'audio.decoder_unavailable',extension=extension)
    source=open_vfs(path)
    records=flac_records if extension=='.flac' else alac_records
    iterator=convert(records(source,cancel),cancel);count=0
    try:
        for stamp,block in iterator:
            count+=len(block)//2
            if progress:progress(count,None)
            yield block
        require(count>0,'audio.compressed_header')
    finally:iterator.close();source.close()
