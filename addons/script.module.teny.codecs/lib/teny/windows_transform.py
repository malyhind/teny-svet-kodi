"""Continuous system audio decoding through the documented synchronous MFT API."""
from __future__ import absolute_import,division,unicode_literals
import ctypes as C,struct
from .windows_media import P,U,H,Q,L,GUID,Com,API,checked,audio_format,sample_records,MAJOR,SUBTYPE,CHANNELS,RATE_KEY,AUDIO
from .errors import TenyError,require

NEED_INPUT=0xc00d6d72;STREAM_CHANGE=0xc00d6d61;NOT_ACCEPTING=0xc00d36b5;NO_TYPES=0xc00d36b9
IID=GUID.make('bf94c121-5b05-4e6f-8000-ba598961414d')
CATEGORY=GUID.make('9ea73fb4-ef7a-4559-8d5d-719d8f0426c7')
MP3=GUID.make('00000055-0000-0010-8000-00aa00389b71')
AAC=GUID.make('00001610-0000-0010-8000-00aa00389b71')
PAYLOAD=GUID.make('bfbabe79-7434-4d1c-94f0-72a3b9e17188')
ALIGNMENT=GUID.make('322de230-9eeb-43bd-ab7a-ff412251541d')
BYTES_PER_SECOND=GUID.make('1aab75c8-cfef-451c-ab95-ac034b8e1731')
USER_DATA=GUID.make('b6bc765f-4c3b-40a4-bd51-2535b66fe09d')

class TypeInfo(C.Structure):_fields_=[('major',GUID),('subtype',GUID)]
class OutputInfo(C.Structure):_fields_=[('flags',U),('size',U),('alignment',U)]
class InputInfo(C.Structure):_fields_=[('latency',L),('flags',U),('size',U),('lookahead',U),('alignment',U)]
class Output(C.Structure):_fields_=[('stream',U),('sample',P),('status',U),('events',P)]

def activate(api,subtype):
    api.bind(api.mf,'MFTEnumEx',H,[GUID,U,P,P,C.POINTER(C.POINTER(P)),C.POINTER(U)])
    pointers=C.POINTER(P)();count=U();kind=TypeInfo(AUDIO,subtype)
    checked(api.MFTEnumEx(CATEGORY,0x41,C.byref(kind),None,C.byref(pointers),C.byref(count)),'MFTEnumEx')
    result=None;error=None
    try:
        require(count.value>0,'audio.system_decoder_unavailable')
        for index in range(count.value):
            activation=api.wrap(P(pointers[index]))
            try:
                if result is None:
                    pointer=P();status=activation.call(33,H,[P,C.POINTER(P)],C.byref(IID),C.byref(pointer))
                    if not int(status)&0x80000000:result=api.wrap(pointer)
                    else:error=status
            finally:activation.close()
        if result is None:checked(error,'ActivateObject')
        return result
    finally:
        if pointers:api.CoTaskMemFree(C.cast(pointers,P))

class Transform(object):
    def __init__(self,api,frame,cancel=None):
        self.api,self.cancel=api,cancel;self.codec=None;self.layout=None;self.output_info=OutputInfo();self.input_info=InputInfo()
        self.input_id=self.output_id=0;self.stamp=frame.get('pts_ms',0)
        try:
            self.codec=api.transform(AAC if frame['codec']=='aac' else MP3)
            inputs=U();outputs=U();checked(self.codec.call(4,H,[C.POINTER(U),C.POINTER(U)],C.byref(inputs),C.byref(outputs)),'GetStreamCount')
            require(inputs.value==1 and outputs.value==1,'audio.system_decoder_layout')
            one=U();two=U();status=self.codec.call(5,H,[U,P,U,P],1,C.byref(one),1,C.byref(two))
            if (int(status)&0xffffffff)!=0x80004001:
                checked(status,'GetStreamIDs');self.input_id,self.output_id=one.value,two.value
            media=api.media_type()
            try:
                media.guid(MAJOR,AUDIO);media.guid(SUBTYPE,AAC if frame['codec']=='aac' else MP3)
                media.set_uint(CHANNELS,frame['channels']);media.set_uint(RATE_KEY,frame['rate']);media.set_uint(ALIGNMENT,1)
                if frame['codec']=='aac':
                    payload=0 if frame.get('payload')=='raw' else 1
                    media.set_uint(PAYLOAD,payload);media.blob(USER_DATA,struct.pack('<HHHHI',payload,0xfe,0,0,0)+frame['config'])
                else:
                    if frame.get('bit_rate'):media.set_uint(BYTES_PER_SECOND,frame['bit_rate']//8)
                    media.blob(USER_DATA,struct.pack('<HIHHH',1,2,len(frame['data']),1,0))
                checked(self.codec.call(15,H,[U,P,U],self.input_id,media.pointer,0),'SetInputType')
            finally:media.close()
            self.configure()
            checked(self.codec.call(6,H,[U,P],self.input_id,C.byref(self.input_info)),'GetInputStreamInfo')
            self.message(0x10000000);self.message(0x10000003)
        except BaseException:self.close();raise
    def message(self,kind):checked(self.codec.call(23,H,[U,C.c_size_t],kind,0),'ProcessMessage')
    def configure(self):
        index=0;selected=None;score=None
        try:
            while True:
                pointer=P();status=self.codec.call(14,H,[U,U,C.POINTER(P)],self.output_id,index,C.byref(pointer))
                if int(status)&0xffffffff==NO_TYPES:break
                checked(status,'GetOutputAvailableType');value=self.api.wrap(pointer)
                try:
                    layout=audio_format(value);candidate=(layout[1]==2,layout[3])
                    if score is None or candidate>score:
                        if selected:selected.close()
                        selected=value;value=None;score=candidate;self.layout=layout
                except TenyError:pass
                finally:
                    if value:value.close()
                index+=1
            require(selected is not None,'audio.system_decoder_layout')
            checked(self.codec.call(16,H,[U,P,U],self.output_id,selected.pointer,0),'SetOutputType')
            checked(self.codec.call(7,H,[U,P],self.output_id,C.byref(self.output_info)),'GetOutputStreamInfo')
        finally:
            if selected:selected.close()
    def outputs(self):
        while True:
            if self.cancel and self.cancel():raise TenyError('job.cancelled')
            provided=bool(self.output_info.flags&0x100);sample=None;event=None;iterator=None
            if not provided:
                capacity=max(self.output_info.size,4096*self.layout[1]*(self.layout[2]//8))
                sample=self.api.sample(size=capacity,alignment=self.output_info.alignment)
            output=Output(self.output_id,sample.pointer if sample else None,0,None);status=U()
            try:
                result=int(self.codec.call(25,H,[U,U,P,C.POINTER(U)],0,1,C.byref(output),C.byref(status)))&0xffffffff
                if output.events:event=self.api.wrap(P(output.events))
                if provided and output.sample:sample=self.api.wrap(P(output.sample))
                if result==NEED_INPUT:return
                if result==STREAM_CHANGE:
                    self.configure();continue
                checked(result,'ProcessOutput')
                if sample is None:
                    require(output.status&0x200,'audio.system_decoder_layout');return
                stamp=L();result=sample.call(35,H,[C.POINTER(L)],C.byref(stamp))
                time=self.stamp if int(result)&0x80000000 else stamp.value/10000.
                iterator=sample_records(self.api,sample,self.layout,time,self.cancel);produced=False
                for record in iterator:
                    produced=True;self.stamp=record[0]+len(record[2])*500./record[1];yield record
                require(produced or output.status&0x300,'audio.system_decoder_layout')
                if not produced:return
            finally:
                try:
                    if iterator:iterator.close()
                finally:
                    try:
                        if sample:sample.close()
                    finally:
                        if event:event.close()
    def feed(self,frame):
        sample=self.api.sample(data=frame['data'],alignment=self.input_info.alignment,stamp=frame.get('pts_ms'),duration=frame.get('duration_ms',frame['samples']*1000./frame['rate']))
        try:
            while True:
                if self.cancel and self.cancel():raise TenyError('job.cancelled')
                result=int(self.codec.call(24,H,[U,P,U],self.input_id,sample.pointer,0))&0xffffffff
                if result!=NOT_ACCEPTING:checked(result,'ProcessInput');break
                advanced=False;iterator=self.outputs()
                try:
                    for record in iterator:advanced=True;yield record
                finally:iterator.close()
                require(advanced,'audio.system_decoder_layout')
        finally:sample.close()
        iterator=self.outputs()
        try:
            for record in iterator:yield record
        finally:iterator.close()
    def drain(self):
        self.message(0x10000002);self.message(1);return self.outputs()
    def close(self):
        if self.codec:
            try:
                # Flushing cancels queued source data on all exit paths. It
                # never drains obsolete speech after a navigation command.
                self.codec.call(23,H,[U,C.c_size_t],0,0)
                self.codec.call(23,H,[U,C.c_size_t],0x10000001,0)
            finally:self.codec.close();self.codec=None

def records(frames,cancel=None,api=None):
    own_api=api is None;decoder=None;key=None
    try:
        for frame in frames:
            if cancel and cancel():raise TenyError('job.cancelled')
            if frame.get('discontinuity') and decoder:
                decoder.close();decoder=None;key=None
            current=(frame['codec'],frame['rate'],frame['channels'],frame.get('config'),frame.get('version'),frame.get('payload'))
            if current!=key:
                if decoder:
                    iterator=decoder.drain()
                    try:
                        for record in iterator:yield record
                    finally:iterator.close();decoder.close()
                if api is None:api=API()
                decoder=Transform(api,frame,cancel);key=current
            iterator=decoder.feed(frame)
            try:
                for record in iterator:yield record
            finally:iterator.close()
        if decoder:
            iterator=decoder.drain()
            try:
                for record in iterator:yield record
            finally:iterator.close()
    finally:
        try:
            if decoder:decoder.close()
        finally:
            try:
                if hasattr(frames,'close'):frames.close()
            finally:
                if own_api and api:api.close()
