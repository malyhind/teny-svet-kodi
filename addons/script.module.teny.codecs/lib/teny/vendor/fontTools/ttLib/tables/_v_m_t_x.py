# -*- coding: utf-8 -*-
from __future__ import print_function, division, absolute_import
from teny.vendor._text_compat import _frombytes, _tobytes
from teny.vendor.fontTools.misc.py23 import *
from teny.vendor.fontTools import ttLib
superclass = ttLib.getTableClass('hmtx')

class table__v_m_t_x(superclass):
    headerTag = 'vhea'
    advanceName = 'height'
    sideBearingName = 'tsb'
    numberOfMetricsName = 'numberOfVMetrics'
