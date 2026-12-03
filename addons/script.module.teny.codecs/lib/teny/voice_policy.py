"""Ready-track selection and download policy are independent settings."""
from __future__ import absolute_import,division,unicode_literals
from .compat import text

def section(kind):return 'hands' if kind in ('hands','figure','lesson') else 'film' if kind=='video' else kind if kind in ('film','theatre') else None

def automatic_voice(rows,language,film=False):
    from .catalog import version_order
    language=text(language).lower().replace('_','-');primary=language.split('-')[0];latest={}
    for row in rows:
        tracks=row.get('tracks') or [{'id':row.get('default_track'),'language':row.get('language'),'mode':row.get('mode')}]
        ready=[t for t in tracks if t.get('mode',row.get('mode'))=='recorded' or not film and t.get('mode',row.get('mode')) not in ('text','mixed')]
        if not ready:continue
        previous=latest.get(row['id'])
        if previous is None or (version_order(row['version']),bool(row.get('bundle')))> (version_order(previous['version']),bool(previous.get('bundle'))):latest[row['id']]=row
    choices=[]
    for row in latest.values():
        for track in row.get('tracks') or [{'id':row.get('default_track'),'language':row.get('language'),'mode':row.get('mode')}]:
            if film and track.get('mode',row.get('mode'))!='recorded':continue
            tag=text(track.get('language') or row.get('language') or '').lower().replace('_','-');default=track.get('id')==row.get('default_track')
            rank=0 if tag==language else 1 if tag and tag.split('-')[0]==primary else 2 if default else 3
            if rank<3:choices.append(((rank,row['id'],not default,track.get('id') or ''),dict(row,track_id=track.get('id'))))
    return min(choices,key=lambda value:value[0])[1] if choices else None
