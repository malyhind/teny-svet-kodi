"""Join voice availability to an exact scan, never to its displayed title."""
from __future__ import absolute_import,division,unicode_literals
from .compat import integer_types,text_type

def binding(base):
    if not isinstance(base,dict):return None
    keys=('edition_id','copy_key','sequence_id','frame_count')
    if not all(base.get(k) for k in keys) or not all(isinstance(base[k],text_type) for k in keys[:3]):return None
    count=base['frame_count']
    if not isinstance(count,integer_types) or isinstance(count,bool) or count<=0:return None
    return tuple(base[k] for k in keys)

def recorded(row):
    modes=[t.get('mode') for t in row.get('tracks',[]) if isinstance(t,dict)]
    return row.get('mode') in ('recorded','mixed') or any(m in ('recorded','mixed') for m in modes)

def kinds(row):
    # Catalog "recorded" mode means files exist. It does not identify their
    # author or turn a server synthesis into a human recording.
    explicit=set(row.get('sound_types',[]))&set(('authored','reviewed_synthesis','machine','unknown'))
    if explicit:return explicit
    values=[row]+[t for t in row.get('tracks',[]) if isinstance(t,dict)];result=set()
    for value in values:
        if value.get('method')=='recorded':result.add('authored')
        elif value.get('method')=='synthesized':result.add('reviewed_synthesis' if value.get('reviewed') is True else 'machine')
    return result or set(['unknown'])

class FilmVoices(object):
    def __init__(self,rows):
        self.bases={};self.editions=set()
        for row in rows:
            key=binding(row.get('base'))
            if key is not None and recorded(row):self.bases.setdefault(key,[]).append(row);self.editions.add(key[0])
    def decorate(self,item):
        if item.get('kind') not in ('film','video'):return item
        base=(item.get('playback') or {}).get('voice_base') or item.get('voice_base');key=binding(base);rows=list(self.bases.get(key,[]))
        rows.extend(v for v in item.get('available_voices',[]) if binding(v.get('base'))==key and key is not None and recorded(v))
        if not rows:return item
        result=dict(item);types=set(item.get('sound_types',[]))
        for row in rows:types.update(kinds(row))
        result.update(sound_types=sorted(types),has_voice=True)
        return result
