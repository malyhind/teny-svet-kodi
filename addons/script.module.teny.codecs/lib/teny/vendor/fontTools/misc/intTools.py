# -*- coding: utf-8 -*-
"""Misc integer tools."""
from __future__ import print_function, absolute_import, division
from teny.vendor._text_compat import _frombytes, _tobytes
from teny.vendor.fontTools.misc.py23 import *
__all__ = ['popCount']

def popCount(v):
    """Return number of 1 bits in an integer."""
    if v > 4294967295:
        return popCount(v >> 32) + popCount(v & 4294967295)
    y = v >> 1 & 3681400539
    y = v - y - (y >> 1 & 3681400539)
    return (y + (y >> 3) & 3340530119) % 63
