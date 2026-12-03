from __future__ import absolute_import,division,unicode_literals
import array
import os
import struct
import wave
from .audio import RATE,Pcm,milliseconds
from .errors import TenyError,require

class MediaFormats(object):
    """Python data preparation. Kodi owns media playback and installed decoders."""
    def duration_ms(self,path,cancel=None):
        """Inspect ordinary speech without decoding it or creating a PCM cache.

        The existing MPEG framer handles VBR and discards ID3/Xing metadata.
        Unknown layouts retain the full audio-plan path; cancellation does not.
        """
        extension=os.path.splitext(path)[1].lower()
        if extension not in ('.mp3','.wav'):return None
        from .compat import open_vfs
        source=open_vfs(path)
        try:
            if cancel and cancel():raise TenyError('job.cancelled')
            if extension=='.wav':
                reader=wave.open(source,'rb')
                try:return reader.getnframes()*1000./reader.getframerate()
                finally:reader.close()
            from .compressed_audio import frames
            iterator=frames(iter(lambda:source.read(32768),b''),cancel);length=0.
            try:
                for frame in iterator:
                    if frame['codec']!='mp3':return None
                    length+=frame['samples']*1000./frame['rate']
            finally:iterator.close()
            return length if length>0 else None
        except TenyError as error:
            if error.code=='job.cancelled':raise
            return None
        except (wave.Error,EOFError,ValueError):return None
        finally:source.close()

    @staticmethod
    def plain_wave(path,cancel=None):
        # wave.py's accepted formats vary by Python version. Its PCM reader
        # must never reinterpret IEEE float sample bits as signed integers.
        from .compat import open_vfs
        source=open_vfs(path)
        try:
            header=source.read(12)
            if len(header)!=12 or header[:4]!=b'RIFF' or header[8:]!=b'WAVE':return False
            while True:
                if cancel and cancel():raise TenyError('job.cancelled')
                raw=source.read(8)
                if len(raw)!=8:return False
                length=struct.unpack('<I',raw[4:])[0]
                if raw[:4]==b'fmt ':return length>=2 and source.read(2)==b'\1\0'
                source.seek(length+(length&1),1)
        finally:source.close()
    def pcm(self,path,resource=None,root=None,cancel=None,progress=None,cache=None):
        if cache is not None:
            from .pcm_store import prepare,hash_file
            resource=resource or {};identity={'source':hash_file(path,cancel),'extension':os.path.splitext(path)[1].lower(),'resource':resource}
            if resource.get('bank_path'):
                require(root,'audio.soundfont_missing');bank=os.path.join(root,*resource['bank_path'].split('/'))
                require(os.path.isfile(bank),'audio.soundfont_missing');identity['bank']=hash_file(bank,cancel)
            return prepare(cache,identity,lambda:self.blocks(path,resource,root,cancel),cancel,progress)
        extension=os.path.splitext(path)[1].lower()
        if extension=='.wav':
            if self.plain_wave(path,cancel):
                try:return Pcm.wav(path)
                except wave.Error:pass
                except TenyError as error:
                    if error.code!='audio.wave_layout':raise
            samples=array.array('f');iterator=self.wave_blocks(path,cancel)
            try:
                for block in iterator:samples.extend(block)
            finally:iterator.close()
            return Pcm(samples)
        if extension in ('.mid','.midi'):
            from .vendor import meltysynth as synth
            resource=resource or {};bank=resource.get('bank_path')
            require(bank and root,'audio.soundfont_missing')
            bank=os.path.join(root,*bank.split('/'))
            require(os.path.isfile(bank),'audio.soundfont_missing')
            try:
                font=synth.SoundFont.from_file(bank);score=synth.MidiFile.from_file(path)
                renderer=synth.Synthesizer(font,synth.SynthesizerSettings(RATE))
                sequence=synth.MidiFileSequencer(renderer);sequence.play(score,False)
                count=milliseconds(resource.get('duration_ms',score.length*1000));require(count>0,'audio.duration')
                samples=array.array('f')
                for offset in range(0,count,2048):
                    if cancel and cancel():raise TenyError('job.cancelled')
                    length=min(2048,count-offset);left=synth.create_buffer(length);right=synth.create_buffer(length)
                    sequence.render(left,right)
                    for l,r in zip(left,right):samples.append(l);samples.append(r)
                    if progress:progress(offset+length,count)
                return Pcm(samples)
            except TenyError:raise
            except Exception as error:raise TenyError('audio.invalid_midi_or_sf2',str(error))
        if extension in ('.mod','.xm','.s3m','.it'):
            from .host_openmpt import pcm
            resource=resource or {}
            return pcm(path,cancel,progress,duration_ms=resource.get('duration_ms'))
        if extension in ('.mp3','.flac','.m4a'):
            from .audio_decode import file_blocks as blocks
            samples=array.array('f');iterator=blocks(path,cancel,progress)
            try:
                for block in iterator:samples.extend(block)
            finally:iterator.close()
            return Pcm(samples)
        if extension in ('.aac','.mp4','.ogg','.opus'):
            from .host_ffmpeg import pcm
            try:return pcm(path,cancel,progress)
            except TenyError as error:
                if error.code in ('audio.kodi_host_required','audio.host_symbol_unavailable','audio.host_abi_unidentified','audio.host_abi_unsupported','audio.system_decoder_unavailable','audio.system_decoder_layout'):
                    raise TenyError('audio.decoder_unavailable',detail={'extension':extension,'host_error':error.as_dict()})
                raise
        raise TenyError('audio.pcm_source_unavailable',detail={'extension':extension})

    def blocks(self,path,resource=None,root=None,cancel=None):
        extension=os.path.splitext(path)[1].lower();resource=resource or {}
        if extension=='.wav':
            iterator=self.wave_blocks(path,cancel)
        elif extension in ('.mod','.xm','.s3m','.it'):
            from .host_openmpt import blocks
            iterator=blocks(path,cancel,duration_ms=resource.get('duration_ms'))
        elif extension in ('.mp3','.flac','.m4a'):
            from .audio_decode import file_blocks as blocks
            iterator=blocks(path,cancel)
        elif extension in ('.aac','.mp4','.ogg','.opus'):
            from .host_ffmpeg import blocks
            iterator=blocks(path,cancel)
        elif extension in ('.mid','.midi'):iterator=self.midi_blocks(path,resource,root,cancel)
        else:raise TenyError('audio.pcm_source_unavailable',detail={'extension':extension})
        try:
            for block in iterator:yield block
        except TenyError as error:
            if error.code in ('audio.kodi_host_required','audio.host_symbol_unavailable','audio.host_abi_unidentified','audio.host_abi_unsupported','audio.system_decoder_unavailable','audio.system_decoder_layout'):
                raise TenyError('audio.decoder_unavailable',detail={'extension':extension,'host_error':error.as_dict()})
            raise
        finally:iterator.close()

    def wave_blocks(self,path,cancel=None):
        from .pcm_store import wave_blocks
        if self.plain_wave(path,cancel):
            iterator=wave_blocks(path,cancel);published=False
            try:
                for block in iterator:published=True;yield block
                return
            except wave.Error:
                if published:raise
            except TenyError as error:
                if published or error.code!='audio.wave_layout':raise
            finally:iterator.close()
        from .host_ffmpeg import blocks
        iterator=blocks(path,cancel)
        try:
            for block in iterator:yield block
        finally:iterator.close()

    def midi_blocks(self,path,resource,root,cancel=None):
        from .vendor import meltysynth as synth
        bank=resource.get('bank_path');require(bank and root,'audio.soundfont_missing');bank=os.path.join(root,*bank.split('/'))
        require(os.path.isfile(bank),'audio.soundfont_missing')
        try:
            font=synth.SoundFont.from_file(bank);score=synth.MidiFile.from_file(path)
            renderer=synth.Synthesizer(font,synth.SynthesizerSettings(RATE));sequence=synth.MidiFileSequencer(renderer);sequence.play(score,False)
            count=milliseconds(resource.get('duration_ms',score.length*1000));require(count>0,'audio.duration');offset=0
            while offset<count:
                if cancel and cancel():raise TenyError('job.cancelled')
                length=min(2048,count-offset);left=synth.create_buffer(length);right=synth.create_buffer(length);sequence.render(left,right)
                samples=array.array('f')
                for l,r in zip(left,right):samples.append(l);samples.append(r)
                yield samples;offset+=length
        except TenyError:raise
        except Exception as error:raise TenyError('audio.invalid_midi_or_sf2',str(error))

