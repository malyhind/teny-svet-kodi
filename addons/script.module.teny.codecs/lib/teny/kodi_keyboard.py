"""Kodi's own on-screen keyboard layouts, changed only by explicit UI choice."""
from __future__ import absolute_import,unicode_literals
import json
from .compat import text_type
from .errors import require
SETTING='locale.keyboardlayouts'
def rpc(method,params):
    import xbmc
    result=json.loads(xbmc.executeJSONRPC(json.dumps({'jsonrpc':'2.0','id':1,'method':method,'params':params})))
    require('error' not in result,'keyboard.unavailable');return result.get('result')
def layouts(call=None):
    call=call or rpc;result=call('Settings.GetSettings',{'level':'expert','filter':{'section':'interface','category':'regional'}})
    require(isinstance(result,dict),'keyboard.unavailable')
    found=next((x for x in result.get('settings',[]) if x.get('id')==SETTING),None)
    require(found is not None,'keyboard.unavailable');options=found.get('definition',{}).get('options',[])
    require(options,'keyboard.unavailable')
    return {'options':options,'selected':found['value'],'minimum':found.get('minimumItems',1),'maximum':found.get('maximumItems',0)}
def configure(values,call=None):
    call=call or rpc;current=layouts(call);allowed=set(x['value'] for x in current['options'])
    require(isinstance(values,list) and all(isinstance(v,text_type) for v in values) and len(values)==len(set(values)) and set(values).issubset(allowed),'keyboard.invalid_layouts')
    require(len(values)>=current['minimum'] and (not current['maximum'] or len(values)<=current['maximum']),'keyboard.layout_count',minimum=current['minimum'],maximum=current['maximum'])
    require(call('Settings.SetSettingValue',{'setting':SETTING,'value':values}) is True,'keyboard.unavailable')
    return True
