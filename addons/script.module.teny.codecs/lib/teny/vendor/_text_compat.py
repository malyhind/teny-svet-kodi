"""Small language shims for privately vendored source-only text libraries."""
from __future__ import absolute_import,division,unicode_literals
try:
    text_type=unicode
    _chr=unichr
except NameError:
    text_type=str
    _chr=chr

def unicode_chr(code):
    import sys
    if code>0xffff and sys.maxunicode<0x10ffff:
        value=code-0x10000;return _chr(0xd800+(value>>10))+_chr(0xdc00+(value&1023))
    return _chr(code)

def _assign(mapping,key,value):
    mapping[key]=value
    return value

def _frombytes(value,*args,**kwargs):
    return (getattr(value,'frombytes',None) or value.fromstring)(*args,**kwargs)

def _tobytes(value,*args,**kwargs):
    return (getattr(value,'tobytes',None) or value.tostring)(*args,**kwargs)

class VariableScalar(object):
    """Type marker for editor-only variable values; static font reads use numbers."""
    pass
