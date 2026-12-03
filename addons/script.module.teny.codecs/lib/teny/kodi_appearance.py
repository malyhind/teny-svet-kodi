"""Read Kodi's colour palette; never change global appearance settings."""
from __future__ import absolute_import,division,unicode_literals
import json
import re
import xml.etree.ElementTree as ET
def palette_theme(read,color_file='SKINDEFAULT'):
    paths=['special://xbmc/system/colors.xml','special://skin/colors/defaults.xml']
    if color_file and color_file.upper()!='SKINDEFAULT' and re.match(r'^[^/\\:]+$',color_file):
        paths.append('special://skin/colors/'+color_file+('' if color_file.lower().endswith('.xml') else '.xml'))
    colors={}
    for path in paths:
        try:
            root=ET.fromstring(read(path))
            if root.tag!='colors':continue
            for entry in root.findall('color'):
                try:colors[entry.get('name','').lower()]=(int(entry.text.strip(),16),path)
                except (ValueError,TypeError,AttributeError):continue
        except (ET.ParseError,IOError,OSError,RuntimeError,ValueError,TypeError):continue
    for name in ['background','background_color','backgroundcolor','primary_background']:
        if name not in colors:continue
        color,path=colors[name]
        if ((color>>24)&255)<128:continue
        rgb=[((color>>shift)&255)/255 for shift in (16,8,0)]
        linear=[v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4 for v in rgb]
        luminance=sum(v*w for v,w in zip(linear,[.2126,.7152,.0722]))
        return {'theme':'light' if luminance>.179 else 'dark','source':'kodi-palette','color':format(color,'08X'),'path':path}
    return {'theme':'dark','source':'default-no-background'}
def system_theme():
    try:
        import xbmc,xbmcvfs
        result=json.loads(xbmc.executeJSONRPC('{"jsonrpc":"2.0","id":1,"method":"Settings.GetSettingValue","params":{"setting":"lookandfeel.skincolors"}}'))
        color_file=result.get('result',{}).get('value','SKINDEFAULT')
        def read(path):
            stream=xbmcvfs.File(path)
            try:return stream.read()
            finally:stream.close()
        return palette_theme(read,color_file if isinstance(color_file,type('')) else 'SKINDEFAULT')
    except (ImportError,RuntimeError,ValueError,TypeError,AttributeError):return {'theme':'dark','source':'default-no-kodi-api'}
