"""Locate a ready desktop library installed by Kodi's dependency manager."""
from __future__ import absolute_import,division,unicode_literals
import ctypes as C,json,os,platform,sys,sysconfig
from .compat import text
from .errors import require,TenyError

def process_target(host,tag=None,machine=None,bits=None):
    tag=(sysconfig.get_platform() if tag is None else tag).lower()
    machine=(platform.machine() if machine is None else machine).lower()
    bits=C.sizeof(C.c_void_p)*8 if bits is None else bits
    if host=='windows':
        if bits==32:return 'windows-x86'
        if bits!=64:return None
        if tag=='win-arm64ec':return None
        if tag=='win-arm64':return 'windows-arm64'
        if tag=='win-amd64':return 'windows-amd64'
        return 'windows-arm64' if machine in ('arm64','aarch64') else 'windows-amd64'
    if host=='macos' and bits==64:
        arm=tag.endswith('-arm64') or ('universal' in tag and machine in ('arm64','aarch64'))
        if 'universal' not in tag and not tag.endswith(('-x86_64','-intel','-fat64')):arm=machine in ('arm64','aarch64')
        return 'macos-arm64' if arm else 'macos-x86_64'
    return None

def os_version(value):
    try:return tuple(int(p) for p in value.split('.')[:3])
    except (ValueError,AttributeError):return ()

class Libraries(list):
    def __init__(self,values,profile):
        list.__init__(self,values);self.api=profile.get('api','openmpt')

def libraries(root,target,loader=None,system_version=None):
    root=os.path.realpath(text(root));manifest=os.path.join(root,'providers.json')
    with open(manifest,'rb') as reader:metadata=json.loads(reader.read().decode('utf-8'))
    require(metadata.get('schema')=='teny-openmpt-provider-1','audio.decoder_unavailable')
    profile=metadata.get('targets',{}).get(target)
    require(profile is not None,'audio.decoder_unavailable',target=target)
    if system_version and profile.get('before_os') and os_version(system_version)<os_version(profile['before_os']):
        target=profile.get('fallback_target');profile=metadata.get('targets',{}).get(target)
        require(profile is not None,'audio.decoder_unavailable',target=target)
    if system_version and profile.get('minimum_os'):
        require(os_version(system_version)>=os_version(profile['minimum_os']),'audio.decoder_unavailable',target=target)
    require(profile.get('api','openmpt') in ('openmpt','libxmp4'),'audio.decoder_unavailable')
    def path(relative):
        absolute=os.path.realpath(os.path.join(root,relative))
        require(absolute.startswith(root+os.sep) and os.path.isfile(absolute),'audio.decoder_unavailable')
        return absolute
    paths=[path(p) for p in profile.get('preload',[])]+[path(profile['library'])]
    if loader is None:
        def loader(p):
            if target.startswith('windows-') and sys.version_info>=(3,8):return C.CDLL(p,winmode=8)
            return C.CDLL(p)
    return Libraries([loader(p) for p in paths],profile)

def installed_libraries():
    import xbmc,xbmcaddon,xbmcvfs
    host='macos' if xbmc.getCondVisibility('System.Platform.OSX') else 'windows'
    target=process_target(host);require(target is not None,'audio.decoder_unavailable')
    translate=getattr(xbmcvfs,'translatePath',None) or getattr(xbmc,'translatePath',None)
    root=xbmcaddon.Addon('script.module.teny.openmpt').getAddonInfo('path')
    return libraries(translate(root) if translate else root,target,system_version=platform.mac_ver()[0] if host=='macos' else None)
