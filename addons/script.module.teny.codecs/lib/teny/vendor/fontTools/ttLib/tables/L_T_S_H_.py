# -*- coding: utf-8 -*-
from __future__ import print_function, division, absolute_import
from teny.vendor._text_compat import _frombytes, _tobytes
from teny.vendor.fontTools.misc.py23 import *
from teny.vendor.fontTools.misc.textTools import safeEval
from . import DefaultTable
import struct
import array

class table_L_T_S_H_(DefaultTable.DefaultTable):

    def decompile(self, data, ttFont):
        version, numGlyphs = struct.unpack('>HH', data[:4])
        data = data[4:]
        assert version == 0, 'unknown version: %s' % version
        assert len(data) % numGlyphs < 4, "numGlyphs doesn't match data length"
        yPels = array.array('B')
        _frombytes(yPels, data)
        self.yPels = {}
        for i in range(numGlyphs):
            self.yPels[ttFont.getGlyphName(i)] = yPels[i]

    def compile(self, ttFont):
        version = 0
        names = list(self.yPels.keys())
        numGlyphs = len(names)
        yPels = [0] * numGlyphs
        for name in names:
            yPels[ttFont.getGlyphID(name)] = self.yPels[name]
        yPels = array.array('B', yPels)
        return struct.pack('>HH', version, numGlyphs) + _tobytes(yPels)

    def toXML(self, writer, ttFont):
        names = sorted(self.yPels.keys())
        for name in names:
            writer.simpletag('yPel', name=name, value=self.yPels[name])
            writer.newline()

    def fromXML(self, name, attrs, content, ttFont):
        if not hasattr(self, 'yPels'):
            self.yPels = {}
        if name != 'yPel':
            return
        self.yPels[attrs['name']] = safeEval(attrs['value'])
