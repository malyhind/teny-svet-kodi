# -*- coding: utf-8 -*-
from __future__ import absolute_import, division, unicode_literals
import hashlib
import io
import json
import os
import stat
import uuid
import zipfile
import math
from .compat import text, makedirs,integer_types
from .identity import package_key, package_revision, archive_key, archive_revision, key
from .storage import safe_relative
from .errors import TenyError, require

SCHEMAS={'teny-theatre-1':'theatre','teny-theatre-2':'theatre','teny-theatre-2-draft':'theatre',
         'teny-hands-2':'hands','teny-hands-figure-1':'figure','teny-voice-1':'voice',
         'teny-voice-2':'voice','teny-film-voice-1':'film-voice','teny-film-voice-2':'film-voice',
         'teny-film-voice':'film-voice',
         'teny-theatre-voice-1-draft':'voice','teny-hands-voice-1':'voice'}
IMAGES=('.png','.jpg','.jpeg','.webp','.bmp','.gif','.tif','.tiff')
FEATURES=set(('rgba-images','ordered-planes','affine-tracks','alpha-cutouts','soft-edges','text-subtitles','localized-text',
              'webvtt-subtitles','file-music','tracker-music','midi-music','recorded-narration','tts-narration','embedded-fonts','illustrated-initials'))

def number(value):
    if not isinstance(value,integer_types+(float,)) or isinstance(value,bool):return False
    try:return not math.isnan(value) and not math.isinf(value)
    except OverflowError:return False
def integer(value):return number(value) and int(value)==value
def affine(values):
    return isinstance(values,list) and len(values)==8 and all(number(v) for v in values) and 0<=values[6]<=1 and 0<=values[7]<=1

class Package(object):
    def __init__(self,path,namespace='teny',import_id=None):
        self.path,self.namespace=path,namespace
        try:self.archive=zipfile.ZipFile(path,'r')
        except (zipfile.BadZipfile,IOError) as error:raise TenyError('format.corrupt',text(error))
        try:self._inspect(import_id)
        except BaseException:
            self.archive.close();raise

    def _inspect(self,import_id):
        self.names=[]
        for info in self.archive.infolist():
            if info.filename.endswith('/'):continue
            name=safe_relative(text(info.filename))
            require(not info.flag_bits&1,'format.encrypted')
            require(not stat.S_ISLNK(info.external_attr>>16),'format.unsafe_path')
            require(name not in self.names,'format.duplicate_path')
            self.names.append(name)
        self.digest=None
        if 'manifest.json' in self.names:
            self.metadata=self.json('manifest.json')
            require(self.metadata.get('schema') in SCHEMAS,'format.unsupported_schema',schema=self.metadata.get('schema'))
            self.kind=SCHEMAS[self.metadata['schema']]
            require(self.metadata.get('id') and self.metadata.get('version'),'format.identity_missing')
            self.content_key=package_key(self.metadata['schema'],self.namespace,self.metadata['id'])
            self.revision_key=package_revision(self.metadata)
        elif 'film.json' in self.names:
            require(self.names[0]=='film.json','format.manifest_order')
            require(self.archive.getinfo('film.json').file_size<=256*1024,'format.metadata_limit')
            self.metadata=self.json('film.json');require(self.metadata.get('format')=='teny-film-1','format.unsupported_schema')
            self.kind=self.metadata.get('content_kind','film');require(self.kind in ('film','slides'),'format.content_kind');self._archive_identity(import_id)
        else:
            frames=sorted(n for n in self.names if n.lower().endswith(IMAGES) and not os.path.basename(n).lower().startswith(('cover.','folder.')))
            require(frames,'format.empty_sequence')
            self.metadata={'title':os.path.splitext(os.path.basename(self.path))[0],'frames':frames}
            if import_id:self.metadata['id']=import_id
            self.kind='film';self._archive_identity(import_id)
        self.validate()

    def _archive_identity(self,import_id):
        digest=hashlib.sha256()
        with open(self.path,'rb') as stream:
            while True:
                block=stream.read(1024*1024)
                if not block:break
                digest.update(block)
        self.digest=text(digest.hexdigest())
        self.metadata.setdefault('id',text(import_id) if import_id else self.digest)
        if self.metadata.get('edition_id') and self.metadata.get('copy_key'):
            base=self.metadata.get('voice_base') or {}
            if base:require(base.get('edition_id')==self.metadata['edition_id'] and base.get('copy_key')==self.metadata['copy_key'] and base.get('frame_count')==len(self.metadata['frames']),'format.voice_base_mismatch')
            self.content_key=archive_key(self.namespace,self.kind,self.metadata['edition_id'],self.metadata['copy_key'])
            self.revision_key=archive_revision({'edition_id':self.metadata['edition_id'],'copy_key':self.metadata['copy_key'],
                                               'sequence_id':base.get('sequence_id',self.metadata.get('sequence_id','')),
                                               'frame_count':len(self.metadata['frames']),'revision':text(self.metadata.get('revision',''))})
            return
        self.content_key=key('ck1','import',self.kind,text(self.metadata['id']))
        self.revision_key=key('rk1','import-revision',self.content_key,self.digest)

    def read(self,name):
        name=safe_relative(name);require(name in self.names,'format.resource_missing',path=name)
        return self.archive.read(name)

    def json(self,name):
        try:return json.loads(self.read(name).decode('utf-8-sig'))
        except (ValueError,UnicodeError) as error:raise TenyError('format.invalid_json',text(error),{'path':name})

    def optional_json(self,field):
        path=self.metadata.get(field)
        return self.json(path) if isinstance(path,type(text(''))) else {}

    def validate(self):
        from .collections import validate
        validate(self.metadata)
        require(not set(self.metadata.get('required_features',[]))-FEATURES,'format.unsupported_features')
        if self.kind in ('film','slides'):
            frames=self.metadata.get('frames',[]);require(isinstance(frames,list) and 0<len(frames)<=300,'format.frame_count')
            require(len(set(frames))==len(frames),'format.duplicate_frame')
            for path in frames:
                require(path in self.names and path.lower().endswith(('.jpg','.jpeg','.png','.webp') if 'film.json' in self.names else IMAGES),'format.frame_path')
                require(0<self.archive.getinfo(path).file_size<=16*1024*1024,'format.frame_limit')
            for entry in self.archive.infolist():
                require(entry.compress_type in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED) and entry.file_size<0xffffffff,'format.compression')
            archive_audio=self.metadata.get('archive_audio')
            if archive_audio is not None:
                require(isinstance(archive_audio,list) and len(archive_audio)==len(frames),'format.archive_audio_sequence')
                for path in archive_audio:require(isinstance(path,type(text(''))) and (not path or path in self.names),'format.resource_missing')
        for field in ('scene','timeline','text','audio','lesson','score','credits','cover','scenes'):
            value=self.metadata.get(field)
            if isinstance(value,type(text(''))):require(value in self.names,'format.resource_missing',path=value)
        if self.kind=='hands':
            from .content_language import validate as validate_locales
            for field in ('lesson','score'):
                if self.metadata.get(field):validate_locales(self.optional_json(field),field)
        for field in ('subtitle_tracks','captions'):
            tracks=self.metadata.get(field,[]);require(isinstance(tracks,list),'text.vtt_cue');pairs=set();ids=set()
            if not tracks:continue
            text_languages=set(tag.lower() for tag in self.optional_json('text').get('locales',{}));episode_ids=set(row['id'] for row in self.optional_json('timeline').get('episodes',[]))
            for track in tracks:
                require(isinstance(track,dict) and isinstance(track.get('language'),type(text(''))) and bool(track['language']),'text.invalid_language')
                path=track.get('path');require(isinstance(path,type(text(''))) and safe_relative(path) in self.names and path.lower().endswith('.vtt'),'format.resource_missing')
                pair=(track['language'].lower(),track.get('episode_id') if field=='subtitle_tracks' else None);require(pair not in pairs,'text.vtt_coverage');pairs.add(pair)
                if field=='subtitle_tracks':
                    require(isinstance(track.get('id'),type(text(''))) and track['id'] and track['id'] not in ids and track['language'].lower() in text_languages and track.get('episode_id') in episode_ids,'text.vtt_coverage');ids.add(track['id'])
        if self.kind=='theatre' or (self.kind=='hands' and self.metadata.get('kind')=='show'):
            scene=self.optional_json('scene');timeline=self.optional_json('timeline')
            require(scene.get('nodes') is not None and timeline.get('episodes'),'format.incomplete_scene')
            require(timeline.get('interpolation','linear-affine')=='linear-affine','format.unsupported_interpolation')
            count=len(scene['nodes'])
            require(number(scene.get('width')) and scene['width']>0 and number(scene.get('height')) and scene['height']>0,'format.scene_size')
            clip=scene.get('clip',[0,0,scene['width'],scene['height']]);require(len(clip)==4 and all(number(v) for v in clip) and clip[2]>0 and clip[3]>0,'format.scene_clip')
            ids=[n['id'] for n in scene['nodes']];require(len(set(ids))==len(ids),'format.duplicate_node')
            for node in scene['nodes']:
                bounds=node.get('bounds',[]);require(len(bounds)==4 and all(number(v) for v in bounds) and bounds[2]>0 and bounds[3]>0,'format.node_bounds')
                for image in ('image','image_soft'):
                    if node.get(image):require(node[image] in self.names,'format.resource_missing',path=node[image])
            for unit in timeline['episodes']:
                require(integer(unit.get('action_ms')) and unit['action_ms']>0 and integer(unit.get('duration_ms')) and unit['duration_ms']>=unit['action_ms'],'format.duration')
                require(len(unit.get('initial',[]))==count,'format.initial_count')
                require(all(affine(v) for v in unit['initial']),'format.affine_size')
                for track in unit.get('tracks',[]):
                    require(integer(track['node']) and 0<=track['node']<count,'format.invalid_node')
                    require(track.get('keys') and all(isinstance(frame,list) and len(frame)==9 and integer(frame[0]) and 0<=frame[0]<=unit['action_ms'] and affine(frame[1:]) for frame in track['keys']),'format.invalid_track')
                    times=[frame[0] for frame in track['keys']]
                    require(times==sorted(set(times)) and times[0]==0 and track['keys'][0][1:]==unit['initial'][track['node']],'format.invalid_track')
        if self.kind=='figure':
            require(self.metadata.get('poses'),'format.empty_poses')
            from .content_language import validate
            validate(self.metadata,'figure')
            for pose in self.metadata['poses']:
                for name in ('shadow','hands'):require(pose.get(name) in self.names,'format.resource_missing')
        for entry in self.optional_json('audio').get('resources',[]):
            if entry.get('path'):require(entry['path'] in self.names,'format.resource_missing',path=entry['path'])
            if entry.get('kind')=='midi':require(entry.get('bank_path') in self.names and entry['bank_path'].lower().endswith('.sf2'),'format.soundfont_missing')
        return True

    def extract(self,destination,budget=None,cancel=None,progress=None):
        total=sum(self.archive.getinfo(n).file_size for n in self.names)
        require(budget is None or total<=budget,'storage.quota',required=total,budget=budget)
        makedirs(destination);root=os.path.realpath(destination);written=0
        for name in self.names:
            if cancel and cancel():raise TenyError('job.cancelled')
            target=os.path.join(root,*safe_relative(name).split('/'))
            require(os.path.realpath(target).startswith(root+os.sep),'format.unsafe_path')
            makedirs(os.path.dirname(target))
            source=self.archive.open(name)
            try:
                fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
                with os.fdopen(fd,'wb') as out:
                    while True:
                        if cancel and cancel():raise TenyError('job.cancelled')
                        data=source.read(256*1024)
                        if not data:break
                        out.write(data);written+=len(data)
                        if progress:progress(written,total)
            finally:source.close()
        return total

    def units(self,language='ru',frame_seconds=8):
        if self.kind in ('film','slides'):
            result=[]
            for index,frame in enumerate(self.metadata.get('frames',[])):
                data={'path':frame} if isinstance(frame,type(text(''))) else dict(frame)
                data.update(id=data.get('id',text(index+1)),duration_ms=frame_seconds*1000,action_ms=frame_seconds*1000)
                result.append(data)
            return result
        if self.kind=='figure':
            from .content_language import figure_poses
            return [dict(p,duration_ms=0,action_ms=0) for p in figure_poses(self.metadata,language)]
        if self.kind=='hands' and self.metadata.get('kind')=='lesson':
            from .content_language import localize
            lesson=localize(self.optional_json('lesson'),'lesson',language,self.metadata.get('language','ru'))
            return [dict(p,duration_ms=0,action_ms=0) for p in lesson.get('steps',[])]
        units=self.optional_json('timeline').get('episodes',[])
        from .text import localize_units
        return localize_units(units,self.optional_json('text'),language,self.metadata.get('language','ru'))

    def close(self):self.archive.close()
