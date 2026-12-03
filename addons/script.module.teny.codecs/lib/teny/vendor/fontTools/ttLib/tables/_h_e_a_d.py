# -*- coding: utf-8 -*-
from __future__ import print_function, division, absolute_import
from teny.vendor._text_compat import _frombytes, _tobytes
from teny.vendor.fontTools.misc.py23 import *
from teny.vendor.fontTools.misc import sstruct
from teny.vendor.fontTools.misc.textTools import safeEval, num2binary, binary2num
from teny.vendor.fontTools.misc.timeTools import timestampFromString, timestampToString, timestampNow
from teny.vendor.fontTools.misc.timeTools import epoch_diff as mac_epoch_diff
from teny.vendor.fontTools.misc.arrayTools import intRect
from . import DefaultTable
import logging
log = logging.getLogger(__name__)
headFormat = '\n\t\t>\t# big endian\n\t\ttableVersion:       16.16F\n\t\tfontRevision:       16.16F\n\t\tcheckSumAdjustment: I\n\t\tmagicNumber:        I\n\t\tflags:              H\n\t\tunitsPerEm:         H\n\t\tcreated:            Q\n\t\tmodified:           Q\n\t\txMin:               h\n\t\tyMin:               h\n\t\txMax:               h\n\t\tyMax:               h\n\t\tmacStyle:           H\n\t\tlowestRecPPEM:      H\n\t\tfontDirectionHint:  h\n\t\tindexToLocFormat:   h\n\t\tglyphDataFormat:    h\n'

class table__h_e_a_d(DefaultTable.DefaultTable):
    dependencies = ['maxp', 'loca', 'CFF ']

    def decompile(self, data, ttFont):
        dummy, rest = sstruct.unpack2(headFormat, data, self)
        if rest:
            log.warning("extra bytes at the end of 'head' table")
            assert rest == '\x00\x00'
        for stamp in ('created', 'modified'):
            value = getattr(self, stamp)
            if value > 4294967295:
                log.warning("'%s' timestamp out of range; ignoring top bytes", stamp)
                value &= 4294967295
                setattr(self, stamp, value)
            if value < 2082840000:
                log.warning("'%s' timestamp seems very low; regarding as unix timestamp", stamp)
                value += 2082840000
                setattr(self, stamp, value)

    def compile(self, ttFont):
        if ttFont.recalcBBoxes:
            if 'CFF ' in ttFont:
                topDict = ttFont['CFF '].cff.topDictIndex[0]
                self.xMin, self.yMin, self.xMax, self.yMax = intRect(topDict.FontBBox)
        if ttFont.recalcTimestamp:
            self.modified = timestampNow()
        data = sstruct.pack(headFormat, self)
        return data

    def toXML(self, writer, ttFont):
        writer.comment('Most of this table will be recalculated by the compiler')
        writer.newline()
        formatstring, names, fixes = sstruct.getformat(headFormat)
        for name in names:
            value = getattr(self, name)
            if name in ('created', 'modified'):
                value = timestampToString(value)
            if name in ('magicNumber', 'checkSumAdjustment'):
                if value < 0:
                    value = value + 4294967296
                value = hex(value)
                if value[-1:] == 'L':
                    value = value[:-1]
            elif name in ('macStyle', 'flags'):
                value = num2binary(value, 16)
            writer.simpletag(name, value=value)
            writer.newline()

    def fromXML(self, name, attrs, content, ttFont):
        value = attrs['value']
        if name in ('created', 'modified'):
            value = timestampFromString(value)
        elif name in ('macStyle', 'flags'):
            value = binary2num(value)
        else:
            value = safeEval(value)
        setattr(self, name, value)
