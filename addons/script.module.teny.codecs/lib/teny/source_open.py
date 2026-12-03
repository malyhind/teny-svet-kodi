"""Worker-only preparation; a general card may use another available copy."""
from __future__ import absolute_import,unicode_literals
import errno,os
from .engine import Prepared
from .ready import Ready
from .errors import TenyError,require
from .bundles import check_cancel

def selection(value):
    return (value.get('voice_source'),[(v['id'],v['version'],v.get('track_id') or v.get('default_track')) for v in value.get('voices',[])])

def reusable_requests(requests,acquire,cancel):
    """Recover a prepared temporary variant without replacing a chosen source.

    Older profiles remembered the unvoiced input temp copy instead of its
    prepared result. Only a general card, the same revision/source/root and
    the requested voice selection may recover such an existing result.
    """
    first=requests[0];item=first['item'];receipt=item.get('bundle');matching=[]
    if not item.get('general_card') or item.get('ownership')!='managed-temp' or not receipt:return requests
    original=None
    try:
        original=acquire.reopen(receipt,cancel)
        if selection(original.index.get('options',{}))==selection(first['options']):
            if not original.missing_archive_audio() and all(v.get('package') for v in original.index['voices']):return requests
            assets=list(original.index['assets'].values())
            matching.append(((sum(a.get('role') in ('voice','voice-clip','archive-audio') for a in assets),sum(a['bytes'] for a in assets)),first))
        digest=original.index.get('source_digest')
    except TenyError as error:
        if error.code=='job.cancelled':raise
        return requests
    except (IOError,OSError):return requests
    finally:
        if original:original.close()
    for request in requests[1:]:
        check_cancel(cancel);other=request['item'];saved=other.get('bundle');bundle=None
        if other.get('ownership')!='managed-temp' or not saved:continue
        if any(other.get(k)!=item.get(k) for k in ('content_key','revision_key','copy_key')):continue
        if any(saved.get(k)!=receipt.get(k) for k in ('uri','root_id')):continue
        if selection(request['options'])!=selection(first['options']):continue
        try:
            bundle=acquire.reopen(saved,cancel)
            if bundle.index.get('source_digest')!=digest or selection(bundle.index.get('options',{}))!=selection(first['options']):continue
            assets=list(bundle.index['assets'].values())
            score=(sum(a.get('role') in ('voice','voice-clip','archive-audio') for a in assets),sum(a['bytes'] for a in assets))
            matching.append((score,request))
        except TenyError as error:
            if error.code=='job.cancelled':raise
        except (IOError,OSError):pass
        finally:
            if bundle:bundle.close()
    if not matching:return requests
    best=max(matching,key=lambda value:value[0])[1]
    return [best]+[request for request in requests if request is not best]

def prepare(request,acquire,root,formats,bank,cache,cancel,progress):
    item,options=request['item'],request['options'];path=request.get('path');language=options['language']
    managed=bool(item.get('bundle') or not path or '://' in path or options['voices'] or os.path.basename(path)=='bundle.json')
    if managed:
        bundle=acquire.reopen(item['bundle'],cancel) if item.get('bundle') else acquire.create(item,root,'open',options,cancel,progress)
        old=bundle.index.get('options',{})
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
    for request in reusable_requests(requests,acquire,cancel):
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
