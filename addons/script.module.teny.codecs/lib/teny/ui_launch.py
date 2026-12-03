"""One settings request to an existing Kodi window; no preferences or secrets."""
from __future__ import absolute_import,unicode_literals
import json
try:from urllib.parse import urlsplit,parse_qs
except ImportError:from urlparse import urlsplit,parse_qs
REGISTRY='teny.svet.ui'
OWNER='teny.svet.owner'
REQUEST='teny.svet.request'

def refresh_home(host):
    """Refresh only our visible native home; Kodi retains selection/history."""
    if not host or not host.getCondVisibility('Window.IsMedia') or host.getCondVisibility('System.HasModalDialog'):return False
    current=urlsplit(host.getInfoLabel('Container.FolderPath'))
    if current.scheme!='plugin' or current.netloc!='script.teny.svet' or current.path not in ('','/'):return False
    if parse_qs(current.query,keep_blank_values=True).get('route',['root'])!=['root']:return False
    host.executebuiltin('Container.Refresh')
    return True

def api(gui):
    if gui is None:import xbmcgui;return xbmcgui
    return gui
def publish(window,owner,gui=None,ident=None):
    gui=api(gui);window.setProperty(OWNER,owner);ident=gui.getCurrentWindowId() if ident is None else ident
    if gui.Window(ident).getProperty(OWNER)!=owner:return False
    gui.Window(10000).setProperty(REGISTRY,json.dumps({'window':ident,'owner':owner}));return True
def request_settings(gui=None):
    gui=api(gui)
    try:
        value=json.loads(gui.Window(10000).getProperty(REGISTRY))
        owner=value['owner'];ident=int(value['window'])
        if not owner or ident<0:return False
        window=gui.Window(ident)
        if window.getProperty(OWNER)!=owner:return False
        window.setProperty(REQUEST,json.dumps({'owner':owner,'action':'settings'}));return True
    except (ValueError,TypeError,KeyError,RuntimeError):return False
def poll(window,owner):
    raw=window.getProperty(REQUEST)
    if not raw:return False
    window.setProperty(REQUEST,'')
    try:
        value=json.loads(raw);return value.get('owner')==owner and value.get('action')=='settings'
    except (ValueError,TypeError,AttributeError):return False
def release(window,owner,gui=None):
    gui=api(gui)
    try:
        home=gui.Window(10000);value=json.loads(home.getProperty(REGISTRY) or '{}')
        if value.get('owner')==owner:home.setProperty(REGISTRY,'')
        if window and window.getProperty(OWNER)==owner:
            window.setProperty(OWNER,'');window.setProperty(REQUEST,'')
    except (RuntimeError,ValueError,TypeError,AttributeError):pass
