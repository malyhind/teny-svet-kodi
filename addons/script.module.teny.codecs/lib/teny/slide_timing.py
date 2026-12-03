"""The approved frame interval changes image timing, never authored timelines."""
from __future__ import absolute_import,division,unicode_literals
from .compat import integer_types
INTERVALS=(5,8,10,15,20,30,45,60,90,120)
DEFAULT=8

def interval(value):return value if isinstance(value,integer_types) and not isinstance(value,bool) and value in INTERVALS else DEFAULT

def configure(context,value,session=None):
    if context.kind not in ('film','slides'):return False
    seconds=interval(value);context.frame_seconds=seconds;changed=False
    for units in (context.units,getattr(getattr(context,'base',None),'units',[]),session.units if session else []):
        for unit in units:
            if unit.get('duration_ms')!=seconds*1000 or unit.get('action_ms')!=seconds*1000:changed=True
            unit.update(duration_ms=seconds*1000,action_ms=seconds*1000)
    if session:session.motion_complete=session.time_ms>=session.action_ms
    return changed
