"""Translate error presentation; keep backend diagnostics and codes unchanged."""
from __future__ import absolute_import,unicode_literals
import errno
from .compat import text
from .errors import TenyError

GROUPS={'artwork':'catalog','catalog':'catalog','audio':'media','media':'media','playback':'media',
        'format':'format','scene':'format','job':'job','keyboard':'service','news':'news',
        'policy':'access','repository':'update','update':'update','runtime':'operation',
        'service':'service','source':'source','state':'operation','storage':'storage',
        'text':'text','transport':'network','ui':'operation','voice':'voice'}

def message(error,tr):
    if isinstance(error,TenyError):code=text(error.code)
    elif isinstance(error,dict):code=text(error.get('code') or 'runtime.unexpected')
    elif isinstance(error,(OSError,IOError)):
        code={errno.ENOSPC:'storage.no_space',errno.EACCES:'storage.permission',errno.EPERM:'storage.permission',errno.ENOENT:'storage.source_missing'}.get(getattr(error,'errno',None),'storage.write_failed')
    else:code='runtime.unexpected'
    label=tr(code)
    if label==code:label=tr('error.'+GROUPS.get(code.split('.')[0],'operation'))
    return label+'\n\n'+tr('error_details')+': '+code

def job_label(kind,tr):
    value=tr(kind)
    return tr('jobs') if value==kind else value
