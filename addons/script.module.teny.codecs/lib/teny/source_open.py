"""Worker-only preparation; a general card may use another available copy."""
from __future__ import absolute_import,unicode_literals
import errno,os
from .engine import Prepared
from .ready import Ready
from .errors import TenyError,require
from .bundles import check_cancel

def prepare(request,acquire,root,formats,bank,cache,cancel,progress):
    item,options=request['item'],request['options'];path=request.get('path');language=options['language']
    managed=bool(item.get('bundle') or not path or '://' in path or options['voices'] or os.path.basename(path)=='bundle.json')
    if managed:
        bundle=acquire.reopen(item['bundle'],cancel) if item.get('bundle') else acquire.create(item,root,'open',options,cancel,progress)
        old=bundle.index.get('options',{})
        def selection(value):return (value.get('voice_source'),[(v['id'],v['version'],v.get('track_id') or v.get('default_track')) for v in value.get('voices',[])])
        if item.get('bundle') and selection(old)!=selection(options):
            bundle.close();bundle=acquire.create(item,root,'open',options,cancel,progress)
        elif item.get('ownership')=='managed-temp':bundle.index['budget']=options['budget'];bundle.flush()
        resources=getattr(acquire,'catalog_art',None)
        if resources:resources.import_bundle(bundle,cancel)
        try:context=Ready(bundle,acquire,formats,language,cancel,progress)
        except BaseException:bundle.close();raise
    else:
        require(os.path.isfile(path),'storage.source_missing')
        resources=getattr(acquire,'catalog_art',None)
        if resources:resources.import_adjacent(path,cancel)
        context=Prepared(path,cache,bank,formats,language,cancel,progress,request.get('import_id'));context.voice_source=options['voice_source']
    for unit in context.units:
        unit['voice']=bool(context.bundle.index['voices'] if hasattr(context,'bundle') else options['voices']) or any(c.get('episode_id')==unit['id'] for v in context.audio.get('voices',[]) for c in v.get('cues',[]))
    return context

def available_copy(requests,acquire,root,formats,bank,cache,cancel=None,progress=None):
    failure=None;missing=[]
    for request in requests:
        check_cancel(cancel)
        try:return prepare(request,acquire,root,formats,bank,cache,cancel,progress),request['item'],missing
        except TenyError as error:
            if error.code not in ('storage.source_missing','storage.disconnected','storage.copy_missing'):raise
            failure=error
        except (IOError,OSError) as error:
            if error.errno not in (errno.ENOENT,errno.ENOTDIR,errno.EACCES):raise
            failure=TenyError('storage.source_missing')
        if request['item'].get('copy_id'):missing.append(request['item']['copy_id'])
    if failure:failure.detail['unavailable_copies']=missing
    raise failure or TenyError('storage.source_missing')
