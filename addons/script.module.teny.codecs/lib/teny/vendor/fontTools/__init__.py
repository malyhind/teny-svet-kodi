# -*- coding: utf-8 -*-
from __future__ import print_function, division, absolute_import
from teny.vendor._text_compat import _frombytes, _tobytes
from teny.vendor.fontTools.misc.py23 import *
import logging
from teny.vendor.fontTools.misc.loggingTools import configLogger
log = logging.getLogger(__name__)
version = __version__ = '3.44.0'
__all__ = ['version', 'log', 'configLogger']
