# -*- coding: utf-8 -*-
from __future__ import absolute_import, division, unicode_literals
from teny.vendor._text_compat import text_type as str, unicode_chr as chr, VariableScalar, _assign
from teny.unicode_data import codepoint as ord, scalar_chars
from teny.vendor._enum34 import Enum
from functools import wraps
__all__ = ['EnumProperty', 'PropertyFunction']

class EnumProperty(str, Enum):

    def __repr__(self):
        return '{0}.{1}'.format(self.__class__.__name__, self.name)

    def __str__(self):
        return self.name
'A function which returns any property value for given Unicode code point.'

def character_property(f):
    """(decorator) Check if the given argument is a sigle unicode character, or
    raise TypeError otherwise."""

    @wraps(f)
    def wrapper(c):
        if len(scalar_chars(c)) != 1:
            raise TypeError('{0}() argument 1 must be a unicode character, not str'.format(f.__name__))
        return f(c)
    return wrapper
