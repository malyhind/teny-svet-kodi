# -*- coding: utf-8 -*-
from __future__ import absolute_import,unicode_literals
import os

CATEGORIES=('all','sound','kids','shows','figures','lessons')
SYMBOLS=('all','sound','kids','shows','figures','lessons','rubrics','collections','alphabet',
         'continue','favorites','downloaded','files','search','filters','news','settings','updates',
         'jobs','refresh','info','copies','download','delete','close','play','pause','stop','more',
         'music','language','year','person','artist','text','light','white','next','previous','radio','next_page','previous_page')
COMMON=tuple(key for key in SYMBOLS if key not in ('shows','figures','lessons'))
CONTEXT={
    'film':('all','kids','rubrics','collections','alphabet','search','filters'),
    'slides':('all','kids','rubrics','collections','alphabet','search','filters'),
    'theatre':('all','kids','rubrics','collections','alphabet','search','filters'),
    'hands':('shows','figures','lessons','rubrics','collections','alphabet','search','filters'),
}
ALIASES={
    'all_works':'all','with_sound':'sound','show':'shows','figure':'figures','lesson':'lessons',
    'topic':'rubrics','topics':'rubrics','series':'collections','collection':'collections',
    'collection_parts':'collections','initial':'alphabet','sort':'alphabet','favorite':'favorites',
    'files':'files','read_folder':'files','save_folder':'downloaded','saved':'downloaded',
    'news_page':'news','news_item':'news','download_queue':'jobs','download_progress':'jobs',
    'refresh_catalogue':'refresh','check_update':'refresh','prepare_update':'download',
    'update_work':'updates','open_kodi':'updates','advanced':'settings','close_work':'close',
    'cancel':'close','back':'previous',
    'collection_next':'next','author':'person','source':'language','sources':'language',
    'sound_types':'sound','voice':'sound','original_video_gain':'sound','volume':'sound',
    'retry':'refresh','download_retry':'refresh','restart':'refresh','repeat_unit':'refresh',
    'apply_filters':'filters','search_scope':'search',
    'repeat_frame':'refresh','reset':'refresh','cleanup':'delete','cleanup_covers':'delete',
    'music_source':'music','projector_effects':'sound','projector_hum':'sound','frame_click':'sound',
    'text_enabled':'text','plain_text':'text','full_text':'text','score_text':'text','close_text':'close',
    'manual':'lessons','auto':'play','mode':'play','jump':'all','jump_frame':'all',
    'view_hands':'lessons','view_shadow':'figures','licenses':'info','on':'play','off':'stop',
    'thumbnails':'downloaded','thumbnail_folder':'files','thumbnail_sync':'download',
    'thumbnail_pause':'pause','thumbnail_clear':'delete','folder_choose':'files','default_folder':'files',
    'kids_topics':'rubrics','kids_add':'kids','kids_remove':'kids',
}

def symbol(key):
    name=ALIASES.get(key,key)
    if name in SYMBOLS:return name
    if name.startswith('music_'):return 'music'
    if name.startswith('voice_') or name.endswith('_gain'):return 'sound'
    if name.startswith('text_'):return 'text'
    if name.startswith('light_'):return 'light'
    if name.startswith('catalog_'):return 'rubrics'
    if name.startswith('update_'):return 'updates'
    if name.startswith('keyboard_'):return 'alphabet'
    return 'settings'

def art(root,key,thumb=None,kind=None):
    name=symbol(key);kind='hands' if kind in ('figure','lesson') else kind
    group='hands' if name in ('shows','figures','lessons') else kind if name in CONTEXT.get(kind,()) else 'common'
    picture=os.path.join(root,'resources','media','navigation','pictures',group,name+'.png')
    return {'icon':picture,'thumb':thumb or picture}
