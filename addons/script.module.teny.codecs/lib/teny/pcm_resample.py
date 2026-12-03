"""Bounded linear stereo conversion, identical across input block boundaries."""
from __future__ import absolute_import,division,unicode_literals
import array
from .audio import RATE
from .errors import require

BLOCK=4096

class Resampler(object):
    def __init__(self,rate):
        require(rate>0,'audio.wave_layout')
        self.rate=int(rate);self.samples=array.array('f');self.base=0
        self.frames=0;self.output=0
    def append(self,samples):
        require(len(samples)%2==0,'audio.channels')
        self.samples.extend(samples);self.frames+=len(samples)//2
        return self._render(False)
    def finish(self):return self._render(True)
    def _render(self,final):
        end=self.frames*RATE//self.rate
        chunk=array.array('f')
        while self.output<end:
            numerator=self.output*self.rate;first=numerator//RATE;remainder=numerator%RATE
            if not final and first+bool(remainder)>=self.frames:break
            second=min(first+1,self.frames-1);part=remainder/float(RATE)
            for channel in (0,1):
                a=self.samples[(first-self.base)*2+channel]
                b=self.samples[(second-self.base)*2+channel]
                chunk.append(a+(b-a)*part)
            self.output+=1
            if len(chunk)==BLOCK*2:yield chunk;chunk=array.array('f')
        if chunk:yield chunk
        retain=min(self.output*self.rate//RATE,max(0,self.frames-1))
        if retain>self.base:
            del self.samples[:(retain-self.base)*2];self.base=retain

def convert(records,cancel=None):
    """(PTS ms, native rate, stereo samples) -> timestamped48k blocks.

    A real input gap or rate change starts another span; rounding jitter within
    one native sample does not break interpolation or add artificial silence.
    """
    from .errors import TenyError
    sampler=None;origin=0;expected=None
    try:
        for stamp,rate,samples in records:
            if cancel and cancel():raise TenyError('job.cancelled')
            gap=stamp is not None and expected is not None and abs(stamp-expected)>max(1.,1000./rate)
            if sampler is None or sampler.rate!=rate or gap:
                if sampler:
                    before=sampler.output
                    for block in sampler.finish():
                        yield origin+before*1000./RATE,block;before+=len(block)//2
                origin=stamp if stamp is not None else expected if expected is not None else 0
                sampler=Resampler(rate)
            before=sampler.output
            for block in sampler.append(samples):
                if cancel and cancel():raise TenyError('job.cancelled')
                yield origin+before*1000./RATE,block;before+=len(block)//2
            expected=origin+sampler.frames*1000./sampler.rate
        if sampler:
            before=sampler.output
            for block in sampler.finish():
                if cancel and cancel():raise TenyError('job.cancelled')
                yield origin+before*1000./RATE,block;before+=len(block)//2
    finally:
        if hasattr(records,'close'):records.close()
