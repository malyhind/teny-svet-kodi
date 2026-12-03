from __future__ import absolute_import,division,unicode_literals
import json,re
from collections import deque
from .errors import TenyError

class KodiMedia(object):
    def __init__(self,events):
        import xbmc
        self.xbmc,self.events,self.url,self.origin,self.paused=xbmc,events,None,0,False
        self.generation=0;self.expected_stops=deque();self.pending_seek=None
        match=re.match(r'^(\d+)',xbmc.getInfoLabel('System.BuildVersion'));self.av_started=bool(match and int(match.group(1))>=18)
        owner=self
        class Player(xbmc.Player):
            def onPlayBackStarted(self):
                if not owner.av_started:self.ready()
            def onAVStarted(self):
                if owner.av_started:self.ready()
            def ready(self):
                if not owner.owned():return
                if owner.pending_seek is not None and owner.owned():
                    position=owner.pending_seek;owner.pending_seek=None;owner.player.seekTime(position/1000.0)
                owner.events.put({'type':'player_started','generation':owner.generation})
            def onPlayBackStopped(self):owner.events.put({'type':'player_stopped','generation':owner.expected_stops.popleft() if owner.expected_stops else owner.generation})
            def onPlayBackEnded(self):owner.events.put({'type':'player_ended','generation':owner.generation})
            def onPlayBackPaused(self):
                if owner.owned():owner.paused=True;owner.events.put({'type':'player_paused','generation':owner.generation})
            def onPlayBackResumed(self):
                if owner.owned():owner.paused=False;owner.events.put({'type':'player_resumed','generation':owner.generation})
            def onPlayBackSeek(self,time,seekOffset):
                if owner.owned():owner.events.put({'type':'player_seeked','generation':owner.generation})
        self.player=Player()
    def rpc(self,method,params=None):
        result=json.loads(self.xbmc.executeJSONRPC(json.dumps({'jsonrpc':'2.0','id':1,'method':method,'params':params or {}})))
        if 'error' in result:raise TenyError('runtime.kodi_rpc',detail=result['error'])
        return result.get('result')
    def owned(self):
        if not self.url:return False
        try:return self.player.isPlaying() and self.player.getPlayingFile()==self.url
        except RuntimeError:return False
    def start(self,url,origin=0,video=False,generation=0):
        self.url,self.origin,self.paused=url,origin,False
        self.generation=generation
        if video:self.player.play(url,windowed=True)
        else:
            players=self.rpc('Player.GetPlayers',{'media':'audio'})
            name=next((p['name'] for p in players if p.get('playsaudio') and not p.get('playsvideo')),None)
            options={'playername':name} if name else {}
            self.rpc('Player.Open',{'item':{'file':url},'options':options})
    def time_ms(self):
        if self.owned():
            try:return self.player.getTime()*1000+self.origin
            except RuntimeError:return None
        return None
    def pause(self,value):
        if not self.owned():return
        paused=self.paused
        active=self.rpc('Player.GetActivePlayers')
        if active:
            speed=self.rpc('Player.GetProperties',{'playerid':active[0]['playerid'],'properties':['speed']}).get('speed')
            if speed is not None:paused=speed==0
        if bool(value)!=paused:self.player.pause()
        self.paused=bool(value)
    def stop(self):
        if self.owned():self.expected_stops.append(self.generation);self.player.stop()
        self.url=None;self.paused=False;self.pending_seek=None
    def seek(self,time_ms):
        if self.owned():self.player.seekTime(time_ms/1000.0)
        elif self.url:self.pending_seek=time_ms

class NullMedia(object):
    def start(self,*args,**kwargs):pass
    def stop(self):pass
    def pause(self,value):pass
    def time_ms(self):return None
    def owned(self):return False
    def seek(self,time_ms):pass
