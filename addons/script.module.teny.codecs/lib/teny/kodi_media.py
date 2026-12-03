from __future__ import absolute_import,division,unicode_literals
import json,re
from .errors import TenyError

class KodiMedia(object):
    def __init__(self,events):
        import xbmc
        self.xbmc,self.events,self.url,self.origin,self.paused=xbmc,events,None,0,False
        self.generation=0;self.pending_seek=None;self.started=False;self.pause_requested=False
        match=re.match(r'^(\d+)',xbmc.getInfoLabel('System.BuildVersion'));self.av_started=bool(match and int(match.group(1))>=18)
        owner=self
        class Player(xbmc.Player):
            def current(self):return self is owner.player and owner.url is not None
            def onPlayBackStarted(self):
                if not owner.av_started:self.ready()
            def onAVStarted(self):
                if owner.av_started:self.ready()
            def ready(self):
                if not self.current() or not owner.owned() or owner.started:return
                owner.started=True
                if owner.pause_requested:owner.pause(True)
                if owner.pending_seek is not None and owner.owned():
                    position=owner.pending_seek;owner.pending_seek=None;owner.player.seekTime(position/1000.0)
                owner.events.put({'type':'player_started','generation':owner.generation})
            def onPlayBackStopped(self):
                if self.current():owner.events.put({'type':'player_stopped','generation':owner.generation})
            def onPlayBackEnded(self):
                if self.current():owner.events.put({'type':'player_ended','generation':owner.generation})
            def onPlayBackPaused(self):
                if self.current() and owner.owned():owner.paused=True;owner.events.put({'type':'player_paused','generation':owner.generation})
            def onPlayBackResumed(self):
                if self.current() and owner.owned():owner.paused=False;owner.events.put({'type':'player_resumed','generation':owner.generation})
            def onPlayBackSeek(self,time,seekOffset):
                if self.current() and owner.started and owner.owned():owner.events.put({'type':'player_seeked','generation':owner.generation})
        self.player_class=Player;self.player=Player()
    def rpc(self,method,params=None):
        result=json.loads(self.xbmc.executeJSONRPC(json.dumps({'jsonrpc':'2.0','id':1,'method':method,'params':params or {}})))
        if 'error' in result:raise TenyError('runtime.kodi_rpc',detail=result['error'])
        return result.get('result')
    def pump_events(self):
        # Kodi associates Python callbacks with the Player constructor's
        # thread state. New players belong to Actor, not its service Monitor.
        # sleep(0) skips MakePendingCalls in Kodi 17 as well as later versions.
        self.xbmc.sleep(1)
    def owned(self):
        if not self.url:return False
        try:return self.player.isPlaying() and self.player.getPlayingFile()==self.url
        except RuntimeError:return False
    def start(self,url,origin=0,video=False,generation=0,start_ms=0):
        self.url,self.origin,self.paused=url,origin,False
        self.generation=generation;self.pending_seek=None;self.started=False;self.pause_requested=False
        # Queued callbacks retain their Player instance. Replacing it makes
        # callbacks from a previous file harmless, even after a new start.
        self.player=self.player_class()
        # The Python API queues playback and keeps our scene on screen for
        # audio as well as video. A synchronous RPC can hold the interpreter
        # while Kodi probes the local Python media server.
        if start_ms:
            # StartOffset is consumed by Kodi before playback (also on 17).
            # A seek in onAVStarted can already replay audible first words.
            from xbmcgui import ListItem
            item=ListItem(path=url);item.setProperty('StartOffset',str(start_ms/1000.0))
            self.player.play(url,listitem=item,windowed=True)
        else:self.player.play(url,windowed=True)
    def time_ms(self):
        if self.owned():
            try:return self.player.getTime()*1000+self.origin
            except RuntimeError:return None
        return None
    def pause(self,value):
        self.pause_requested=bool(value)
        if not self.started or not self.owned():return
        paused=self.paused
        active=self.rpc('Player.GetActivePlayers')
        if active:
            speed=self.rpc('Player.GetProperties',{'playerid':active[0]['playerid'],'properties':['speed']}).get('speed')
            if speed is not None:paused=speed==0
        if bool(value)!=paused:self.player.pause()
        self.paused=bool(value)
    def stop(self):
        player=self.player;owned=self.owned()
        self.url=None;self.paused=False;self.pending_seek=None;self.started=False;self.pause_requested=False
        if owned:player.stop()
    def seek(self,time_ms):
        if self.started and self.owned():self.player.seekTime(time_ms/1000.0)
        elif self.url:self.pending_seek=time_ms

class NullMedia(object):
    def start(self,*args,**kwargs):pass
    def stop(self):pass
    def pause(self,value):pass
    def time_ms(self):return None
    def owned(self):return False
    def seek(self,time_ms):pass
