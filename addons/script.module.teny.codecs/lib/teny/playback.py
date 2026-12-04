from __future__ import absolute_import, division, unicode_literals
import copy
import uuid
from .compat import monotonic
from .errors import require

class Session(object):
    """Domain state; no Kodi calls, decoder threads or wall-clock dependency."""
    def __init__(self, content_key='', revision_key='', kind='theatre', clock=None):
        self.session_id = uuid.uuid4().hex
        self.copy_id=None
        self.collection_id=None;self.catalog_collection=None
        self.content_key, self.revision_key, self.kind = content_key, revision_key, kind
        self.clock = clock or monotonic
        self.units, self.index, self.time_ms, self.generation = [], 0, 0.0, 0
        self.mode, self.phase, self.transport_intent = 'manual', 'closed', 'play'
        self.explicit_pause, self.modal_stack, self.control_open = False, [], False
        self.published, self.resources_ready, self.motion_complete = False, False, False
        self.voice_done, self.text_done, self.voice_policy = True, True, 'play'
        self.text_page, self.text_enabled, self.text_pages = 0, True, []
        self.caption_manual=False;self.caption_visual_page=0;self.caption_restore=None
        self.caption_source=0
        self.last_tick, self.last_event_seq, self.seen = self.clock(), {}, set()
        self.events, self.error, self.media_time_ms = [], None, None
        self.view, self.white_field = 'shadow', False
        self.media_pending=False
        self.package_ms,self.scene_ms,self.music_scene_id=0.,0.,None

    @property
    def modal_pause(self): return bool(self.modal_stack)
    @property
    def unit(self): return self.units[self.index] if self.units else {}
    @property
    def action_ms(self): return float(self.unit.get('action_ms', self.unit.get('duration_ms', 0)))
    @property
    def advancing(self):
        return self.phase in ('running', 'waiting') and self.transport_intent == 'play' and not self.explicit_pause and not self.modal_pause and not self.white_field and not self.media_pending

    def emit(self, kind, **data):
        data.update(type=kind, session_id=self.session_id, generation=self.generation)
        self.events.append(data)

    def drain(self): result, self.events = self.events, []; return result

    def open(self, units, mode='manual', saved=None):
        require(bool(units), 'format.empty_sequence')
        self.units, self.mode = copy.deepcopy(units), mode
        if saved:
            self.index = max(0, min(int(saved.get('index', 0)), len(units)-1))
            self.time_ms = max(0, float(saved.get('time_ms', 0)))
            self.explicit_pause = bool(saved.get('explicit_pause', True))
            self.transport_intent = saved.get('transport_intent', 'play')
            self.mode = saved.get('mode', mode)
            self.view = saved.get('view', 'shadow')
            music=saved.get('music_clock') or {}
            self.package_ms=max(0.,float(music.get('package_ms',0)))
            self.scene_ms=max(0.,float(music.get('scene_ms',0)))
            self.music_scene_id=music.get('scene_id')
            self.caption_restore=saved.get('caption_state')
        else:self.package_ms,self.scene_ms,self.music_scene_id=0.,0.,None
        if self.kind in ('figure','lesson'):self.mode='manual'
        self._prepare(self.time_ms)

    def _prepare(self, position):
        scene_id=self.unit.get('scene_id','')
        if scene_id!=self.music_scene_id:self.music_scene_id=scene_id;self.scene_ms=0.
        self.generation += 1
        self.phase, self.time_ms = 'preparing', position
        self.published, self.resources_ready, self.motion_complete = False, False, position >= self.action_ms
        self.voice_done = not bool(self.unit.get('voice')) or self.voice_policy == 'skip'
        self.text_done = not bool(self.unit.get('text_blocks'))
        self.text_page, self.last_tick, self.media_time_ms = 0, self.clock(), None
        self.media_pending=False
        self.caption_manual=False;self.caption_visual_page=0;self.text_pages=[]
        self.emit('cancel_previous')
        self.emit('prepare', index=self.index, unit=copy.deepcopy(self.unit), time_ms=position, voice_policy=self.voice_policy)

    def ready(self, generation, resources=True):
        if generation != self.generation or self.phase in ('closed', 'final', 'error'): return False
        self.resources_ready = resources
        if self.phase == 'preparing': self._start_if_ready()
        return True

    def frame_published(self, generation):
        if generation != self.generation or self.phase in ('closed', 'final', 'error'): return False
        if self.published: return True
        self.published = True
        self._start_if_ready()
        return True

    def _start_if_ready(self):
        if self.phase in ('closed','final','error'):return
        if not (self.published and self.resources_ready): return
        if self.transport_intent == 'stopped': self.phase = 'stopped'
        elif self.explicit_pause or self.modal_pause or self.white_field: self.phase = 'paused'
        else:
            already_started=self.phase in ('running','waiting')
            self.phase = 'waiting' if self.motion_complete and self.mode == 'manual' else 'running'
            if not already_started:self.emit('media_start', time_ms=self.time_ms, voice_policy=self.voice_policy)
        self.last_tick = self.clock()

    def tick(self, media_time_ms=None, buffering=False,transitions=True):
        now = self.clock(); elapsed = max(0, (now-self.last_tick)*1000); self.last_tick = now
        if not self.advancing or buffering: return
        previous=self.time_ms
        if media_time_ms is not None: self.time_ms = max(0 if self.kind=='video' else previous, media_time_ms)
        else: self.time_ms += elapsed
        advanced=max(0.,self.time_ms-previous);self.package_ms+=advanced;self.scene_ms+=advanced
        self.motion_complete = self.time_ms >= self.action_ms
        if self.kind == 'video': return
        if self.motion_complete and self.mode == 'manual': self.phase = 'waiting'
        if transitions and self.mode == 'auto' and self._completed(): self._step(1)
        elif transitions and self.mode == 'manual' and self.kind in ('theatre','hands') and self.index==len(self.units)-1 and self._completed(nominal=False):
            self.phase,self.transport_intent='final','stopped';self.emit('media_stop');self.emit('completed')

    def _completed(self,nominal=True):
        if not self.motion_complete: return False
        if self.unit.get('wait_voice', True) and not self.voice_done: return False
        if self.text_enabled and self.unit.get('wait_text', True) and not self.text_done: return False
        return not nominal or self.time_ms >= float(self.unit.get('duration_ms', self.action_ms))

    def mark_done(self, generation, source):
        if generation != self.generation: return False
        if source == 'voice': self.voice_done = True
        if source == 'text': self.text_done = True
        return True

    def _step(self, direction):
        if not self.units:return
        if self.kind == 'video':
            duration = self.unit.get('duration_ms')
            target = max(0, self.time_ms+direction*10000)
            if duration is not None: target = min(target, duration)
            self.time_ms = target
            self.generation += 1
            self.emit('seek_video', time_ms=target, paused=self.explicit_pause, stopped=self.transport_intent=='stopped')
            return
        target = self.index+direction
        if target < 0: return
        if target >= len(self.units):
            self.phase, self.transport_intent = 'final', 'stopped'
            self.emit('media_stop'); self.emit('completed'); return
        self.index = target
        self.voice_policy = 'skip' if direction < 0 and self.kind in ('theatre','hands') else 'play'
        self._prepare(self.action_ms if direction < 0 and self.kind in ('theatre','hands') else 0)

    def dispatch(self, command, command_id=None, origin='ui', seq=None, **data):
        if self.phase=='closed':return self.snapshot()
        if command_id and command_id in self.seen: return self.snapshot()
        if seq is not None and seq <= self.last_event_seq.get(origin, -1): return self.snapshot()
        if command_id: self.seen.add(command_id)
        if seq is not None: self.last_event_seq[origin] = seq
        self.tick(transitions=False)
        if not self.units and command not in ('play','pause','stop','close','suspend','open_control','close_control','modal_enter','modal_leave','text_enabled'):
            return self.snapshot()
        if self.modal_pause and command in ('play','toggle','next','previous','ff','rewind'):
            self.emit('command_blocked', command=command); return self.snapshot()
        if command == 'play':
            if self.phase in ('closed','final'): return self.snapshot()
            self.transport_intent, self.explicit_pause, self.control_open = 'play', False, False
            if self.resources_ready and self.published: self._start_if_ready()
        elif command == 'pause':
            self.explicit_pause = True
            if self.phase not in ('closed','preparing','final','error','stopped'): self.phase = 'paused'
            self.emit('media_pause')
        elif command == 'toggle':
            return self.dispatch('play' if self.explicit_pause or self.transport_intent=='stopped' else 'pause')
        elif command in ('next','ff'): self._step(1)
        elif command in ('previous','rewind'): self._step(-1)
        elif command == 'stop':
            self.transport_intent, self.phase = 'stopped', 'stopped'
            self.emit('media_stop')
            if self.units:self._prepare(self.time_ms)
            else:self.generation+=1;self.emit('cancel_previous')
        elif command == 'open_control':
            self.control_open = True
            self.dispatch('pause')
        elif command == 'close_control': self.control_open = False
        elif command == 'modal_enter':
            self.modal_stack.append({'owner': data['owner'], 'focus': data.get('focus')})
            if self.phase in ('running','waiting'):self.phase='paused'
            self.emit('media_pause')
        elif command == 'modal_leave':
            if self.modal_stack and self.modal_stack[-1]['owner']==data['owner']:
                modal = self.modal_stack.pop(); self.emit('restore_focus', focus=modal['focus'])
                if not self.modal_pause and not self.explicit_pause and self.transport_intent=='play': self._start_if_ready()
        elif command in ('suspend','ownership_lost'):
            self.dispatch('pause'); self.emit('persist')
        elif command == 'close':
            self.generation += 1; self.phase = 'closed'; self.emit('media_stop'); self.emit('cancel_previous'); self.emit('persist')
        elif command == 'audio_changed':
            self._prepare(self.time_ms)
        elif command == 'repeat_unit':
            self.voice_policy = 'play'; self._prepare(0)
        elif command == 'restart':
            self.package_ms,self.scene_ms,self.music_scene_id=0.,0.,None
            self.index, self.voice_policy = 0, 'play'; self._prepare(0)
        elif command == 'jump':
            require(0 <= int(data['index']) < len(self.units), 'playback.bad_index')
            self.index, self.voice_policy = int(data['index']), 'play'; self._prepare(0)
        elif command == 'set_mode':
            require(data['mode'] in ('manual','auto') and (self.kind not in ('figure','lesson') or data['mode']=='manual'), 'playback.bad_mode'); self.mode = data['mode']
        elif command in ('caption_left','caption_right'):
            if self.kind not in ('theatre','hands','figure','lesson'): self._step(1 if command=='caption_right' else -1)
            elif self.text_enabled and self.text_pages:
                page = self.text_page+(1 if command=='caption_right' else -1)
                if page >= len(self.text_pages): self._step(1)
                elif page >= 0: self.text_page=page; self.caption_manual=True;self.caption_visual_page=-1 if command=='caption_left' else 0;self.emit('caption', page=page)
        elif command=='caption_turn':
            if self.kind not in ('theatre','hands','figure','lesson'):
                self._step(1 if data['direction']>0 else -1)
            elif self.text_enabled and self.text_pages and data.get('generation')==self.generation and data.get('cue_index')==self.text_page:
                count=int(data.get('page_count',1));current=int(data.get('page',0));direction=int(data['direction'])
                require(count>0 and 0<=current<count and direction in (-1,1),'text.invalid_page')
                if 0<=current+direction<count:
                    self.caption_manual=True;self.caption_visual_page=current+direction;self.emit('caption',page=self.text_page)
                else:
                    return self.dispatch('caption_right' if direction>0 else 'caption_left')
        elif command=='text_enabled':
            require(isinstance(data.get('enabled'),bool),'text.invalid_enabled')
            self.text_enabled=data['enabled'];self.emit('caption',page=self.text_page)
        elif command == 'view': self.view = data['view']; self.emit('render', time_ms=self.time_ms)
        elif command == 'white_field':
            self.white_field = True
            if self.phase in ('running','waiting'):self.phase='paused'
            self.emit('media_pause');self.emit('white_field')
        elif command == 'leave_white':
            self.white_field=False;self.last_tick=self.clock();self.emit('render',time_ms=self.time_ms)
            if not self.explicit_pause and not self.modal_pause and self.transport_intent=='play':self._start_if_ready()
        self.last_tick = self.clock()
        return self.snapshot()

    def snapshot(self):
        return {'session_id':self.session_id,'content_key':self.content_key,'revision_key':self.revision_key,'copy_id':self.copy_id,
                'collection_id':self.collection_id,'catalog_collection':self.catalog_collection,
                'kind':self.kind,'phase':self.phase,'mode':self.mode,'index':self.index,'time_ms':self.time_ms,
                'motion_ms':min(self.time_ms,self.action_ms),'generation':self.generation,
                'transport_intent':self.transport_intent,'explicit_pause':self.explicit_pause,
                'modal_pause':self.modal_pause,'control_open':self.control_open,'modal_stack':copy.deepcopy(self.modal_stack),
                'view':self.view,'text_page':self.text_page,'text_enabled':self.text_enabled,
                'caption_manual':self.caption_manual,'caption_visual_page':self.caption_visual_page,
                'caption_state':{'unit_id':self.unit.get('id'),'cue_index':self.text_page,'visual_page':self.caption_visual_page,'manual':self.caption_manual,'source_offset':self.caption_source},
                'white_field':self.white_field,'error':self.error,
                'music_clock':self.music_clock()}

    def music_clock(self):
        return {'package_ms':self.package_ms,'scene_ms':self.scene_ms,'episode_ms':self.time_ms,'scene_id':self.music_scene_id}
