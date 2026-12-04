# -*- coding: utf-8 -*-
"""Existing work metadata for Kodi's native information panel; no I/O."""
from __future__ import absolute_import,division,unicode_literals
from .compat import text, text_type, integer_types
from .catalog import SOUND_TYPES, sound_types
from .catalog_art import localized
from .film_voice_index import FilmVoices


def field_text(value):
    if isinstance(value,text_type):return value.strip()
    if isinstance(value,(list,tuple)):
        return ', '.join(v.strip() for v in value if isinstance(v,text_type) and v.strip())
    return ''


def description(item,language):
    values=item.get('descriptions')
    if isinstance(values,dict):
        from .content_language import metadata_text
        return field_text(metadata_text(item,language).get('description'))
    value=field_text(item.get('description'))
    if value:return value
    if isinstance(values,list):
        rows=[row for row in values if isinstance(row,dict) and field_text(row.get('text'))]
        selected=item.get('copy_key')
        rows.sort(key=lambda row:row.get('source')!=selected)
        if rows:return field_text(rows[0]['text'])
    return ''


def frame_count(item):
    if item.get('kind') not in ('film','video'):return None
    playback=item.get('playback') or {}
    bases=[playback.get('voice_base'),item.get('voice_base')]
    values=[item.get('frame_count')]+[base.get('frame_count') for base in bases if isinstance(base,dict)]
    for value in values:
        if isinstance(value,integer_types) and not isinstance(value,bool) and value>0:return value
    for value in (playback.get('frames'),playback.get('voice_frames'),item.get('frames')):
        if isinstance(value,list) and value:return len(value)
    return None


def plot(item,tr):
    rows=[]
    for key in ('author','artist','studio'):
        value=field_text(item.get(key))
        if value:rows.append(tr(key)+': '+value)
    count=frame_count(item)
    if count is not None:rows.append(tr('card_frames')+': '+text(count))
    types=sound_types(FilmVoices([]).decorate(item))
    if any(item.get('archive_audio') or []):types.add('archive')
    names=[tr('sound_'+value) for value in SOUND_TYPES if value in types]
    if names:rows.append(tr('sound_types')+': '+', '.join(names))
    if item.get('offline_complete') is True and item.get('source_available') is not False:
        rows.append(tr('card_offline_complete'))
    summary=description(item,getattr(tr,'language','en'))
    return '\n\n'.join(value for value in ('\n'.join(rows),summary) if value)
