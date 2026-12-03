"""Ready recordings: current-frame byte ranges and exact offline voice archives."""
from __future__ import absolute_import,division,unicode_literals
import hashlib,json,os,shutil,uuid
from .compat import atomic_write,json_bytes,makedirs,text
from .errors import require,TenyError
from .formats import Package
from .acquire import film_track
from .sources import binding

def archive_selected(bundle):
    source=bundle.index.get('options',{}).get('voice_source')
    return source!='off' and bool(bundle.index.get('archive_enabled')) and (source=='archive' or not bundle.index['voices'])

class VoiceAssets(object):
    def __init__(self,bundle,acquirer):self.bundle,self.acquirer=bundle,acquirer;self.extracted={};self.texts={};self.unrecorded=set()
    def _package(self,voice,cancel=None):
        name=voice.get('package')
        if not name:return None,None
        key=voice['key'];source=self.bundle.local(name,cancel);target=os.path.join(self.bundle.cache,'voice-runtime',key)
        marker=os.path.join(target,'ready.json');digest=self.bundle.index['assets'][name]['sha256']
        if os.path.isfile(marker):
            with open(marker,'rb') as stream:require(json.loads(stream.read().decode('utf8')).get('sha256')==digest,'format.immutable_release_conflict')
        if not os.path.isfile(marker):
            temporary=target+'.'+uuid.uuid4().hex+'.pending';p=Package(source,namespace=self.bundle.index['namespace'])
            try:
                p.extract(temporary,cancel=cancel);atomic_write(os.path.join(temporary,'ready.json'),json_bytes({'sha256':digest}));makedirs(os.path.dirname(target));os.rename(temporary,target)
            finally:
                p.close()
                if os.path.isdir(temporary):shutil.rmtree(temporary)
        return source,target
    def film(self,voice,position,cancel=None,progress=None):
        require(binding(voice['base'])==binding(self.bundle.index['metadata']['voice_base']),'voice.base_mismatch')
        source,root=self._package(voice,cancel)
        if source:
            p=Package(source,namespace=self.bundle.index['namespace'])
            try:
                track,frames=film_track(p,voice.get('track_id'));frame=frames[position]
                if frame.get('text'):self.texts[position]=frame['text']
                if frame.get('silent'):return None
                if not frame.get('audio'):self.unrecorded.add(position);return None
                audio=frame['audio'];return {'path':os.path.join(root,*audio['path'].split('/')),'from_ms':audio.get('start_ms',0),'until_ms':audio['end_ms'],'language':track.get('language'),'voice_id':voice['key']}
            finally:p.close()
        track=next((t for t in voice.get('tracks',[]) if t['id']==voice.get('track_id')),None)
        spans=track.get('stream_frames') if track else None
        if not spans:
            self.acquirer._voice_package(self.bundle,voice,cancel,progress);return self.film(voice,position,cancel,progress)
        require(len(spans)==voice['base']['frame_count'] and 0<=position<len(spans),'voice.sequence')
        span=spans[position]
        if span is None:return None
        require(isinstance(span,list) and len(span)==5 and span[0]>=0 and span[1]>0 and span[2]>=0 and span[3]>span[2] and span[4] in ('mp3','wav','m4a','aac'),'voice.range_index')
        name='voices/'+voice['key']+'/range/%06d.'%position+span[4]
        with self.bundle.asset_lock(name):
            if name not in self.bundle.index['assets']:
                result=self.acquirer.fetcher.download(voice['download_url'],cancel,progress,byte_range=(span[0],span[0]+span[1]-1),priority=0,expected_size=span[1])
                try:
                    if result['http_status']==200:
                        # A server may ignore Range. Validate the whole returned archive.
                        from .acquire import verify_package,VOICE_SCHEMAS
                        data=verify_package(result['path'],self.bundle.index['namespace'],cancel);m=data['metadata']
                        require(m.get('schema') in VOICE_SCHEMAS and m['id']==voice['id'] and m['version']==voice['version'] and m['base']==voice['base'],'voice.base_mismatch')
                        asset='voices/'+voice['key']+'/source.package';self.bundle.put(asset,result['path'],'voice',cancel,progress);voice.update(package=asset,metadata=m);self.bundle.index['packages'].append(dict(data,asset=asset,role='voice'));self.bundle.flush()
                    else:self.bundle.put(name,result['path'],'voice-clip',cancel,progress)
                finally:self.acquirer.fetcher.discard(result)
            if voice.get('package'):return self.film(voice,position,cancel,progress)
            path=self.bundle.local(name,cancel)
        return {'path':path,'from_ms':span[2],'until_ms':span[3],'language':track.get('language'),'voice_id':voice['key']}
    def for_unit(self,unit,position,cancel=None,progress=None):
        resources=[];voices=[];paths={};source=self.bundle.index['options'].get('voice_source');self.unrecorded.discard(position)
        if source=='off':return {'resources':[],'voices':[]},paths,None
        if self.bundle.index['kind'] in ('film','slides'):
            if archive_selected(self.bundle):
                clip=self.acquirer.archive_clip(self.bundle,position,cancel,progress)
                if clip:
                    ident='archive:'+str(position);resources.append({'id':ident,'kind':'file','path':clip});paths[ident]=clip
                    voices.append({'id':'archive','language':self.bundle.index['metadata'].get('language','ru'),'cues':[{'id':ident,'episode_id':unit['id'],'resource_id':ident,'at_ms':0,'required':True}]})
            for voice in self.bundle.index['voices']:
                if source=='archive':continue
                result=self.film(voice,position,cancel,progress)
                if result is None:continue
                ident=voice['key']+':'+str(position);resources.append({'id':ident,'kind':'file','path':result['path']});paths[ident]=result['path']
                voices.append({'id':voice['key'],'language':result.get('language'),'cues':[{'id':ident,'episode_id':unit['id'],'resource_id':ident,'from_ms':result['from_ms'],'until_ms':result['until_ms'],'at_ms':0,'required':True}]})
        else:
            for voice in self.bundle.index['voices']:
                _,root=self._package(voice,cancel)
                if not root:continue
                metadata=voice['metadata'];audio_path=metadata.get('audio');require(audio_path,'voice.empty')
                with open(os.path.join(root,*audio_path.split('/')),'rb') as f:audio=json.loads(f.read().decode('utf8'))
                prefix=voice['key']+':'
                for resource in audio.get('resources',[]):
                    resource=dict(resource);old=resource['id'];resource['id']=prefix+old
                    resource['path']=os.path.join(root,*resource['path'].split('/'));paths[resource['id']]=resource['path'];resources.append(resource)
                for value in audio.get('voices',[]):
                    if voice.get('track_id') and voice['track_id']!=value['id']:continue
                    value=dict(value);value['id']=voice['key'];value['cues']=[dict(c,resource_id=prefix+c['resource_id']) if c.get('resource_id') else dict(c) for c in value.get('cues',[])];voices.append(value)
        selected='archive' if source=='archive' else self.bundle.index['voices'][0]['key'] if self.bundle.index['voices'] else None
        return {'resources':resources,'voices':voices},paths,selected
