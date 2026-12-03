# -*- coding: utf-8 -*-
from __future__ import print_function, division, absolute_import
from teny.vendor._text_compat import _frombytes, _tobytes
from teny.vendor.fontTools.misc.py23 import *
from teny.vendor.fontTools.misc import sstruct
from teny.vendor.fontTools.misc.textTools import safeEval
from teny.vendor.fontTools.misc.timeTools import timestampFromString, timestampToString
from . import DefaultTable
FFTMFormat = '\n\t\t>\t# big endian\n\t\tversion:        I\n\t\tFFTimeStamp:    Q\n\t\tsourceCreated:  Q\n\t\tsourceModified: Q\n'

class table_F_F_T_M_(DefaultTable.DefaultTable):

    def decompile(self, data, ttFont):
        dummy, rest = sstruct.unpack2(FFTMFormat, data, self)

    def compile(self, ttFont):
        data = sstruct.pack(FFTMFormat, self)
        return data

    def toXML(self, writer, ttFont):
        writer.comment("FontForge's timestamp, font source creation and modification dates")
        writer.newline()
        formatstring, names, fixes = sstruct.getformat(FFTMFormat)
        for name in names:
            value = getattr(self, name)
            if name in ('FFTimeStamp', 'sourceCreated', 'sourceModified'):
                value = timestampToString(value)
            writer.simpletag(name, value=value)
            writer.newline()

    def fromXML(self, name, attrs, content, ttFont):
        value = attrs['value']
        if name in ('FFTimeStamp', 'sourceCreated', 'sourceModified'):
            value = timestampFromString(value)
        else:
            value = safeEval(value)
        setattr(self, name, value)
