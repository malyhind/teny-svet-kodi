# -*- coding: utf-8 -*-
from __future__ import print_function, division, absolute_import
from teny.vendor._text_compat import _frombytes, _tobytes
from teny.vendor.fontTools.misc.py23 import *
from teny.vendor.fontTools import ttLib
from teny.vendor.fontTools.misc import sstruct
from teny.vendor.fontTools.misc.fixedTools import fixedToFloat, floatToFixed
from teny.vendor.fontTools.misc.textTools import safeEval
from teny.vendor.fontTools.ttLib import TTLibError
from . import DefaultTable
import array
import struct
import logging
log = logging.getLogger(__name__)
AVAR_HEADER_FORMAT = '\n    > # big endian\n    majorVersion:  H\n    minorVersion:  H\n    reserved:      H\n    axisCount:     H\n'
assert sstruct.calcsize(AVAR_HEADER_FORMAT) == 8, sstruct.calcsize(AVAR_HEADER_FORMAT)

class table__a_v_a_r(DefaultTable.DefaultTable):
    dependencies = ['fvar']

    def __init__(self, tag=None):
        DefaultTable.DefaultTable.__init__(self, tag)
        self.segments = {}

    def compile(self, ttFont):
        axisTags = [axis.axisTag for axis in ttFont['fvar'].axes]
        header = {'majorVersion': 1, 'minorVersion': 0, 'reserved': 0, 'axisCount': len(axisTags)}
        result = [sstruct.pack(AVAR_HEADER_FORMAT, header)]
        for axis in axisTags:
            mappings = sorted(self.segments[axis].items())
            result.append(struct.pack('>H', len(mappings)))
            for key, value in mappings:
                fixedKey = floatToFixed(key, 14)
                fixedValue = floatToFixed(value, 14)
                result.append(struct.pack('>hh', fixedKey, fixedValue))
        return bytesjoin(result)

    def decompile(self, data, ttFont):
        axisTags = [axis.axisTag for axis in ttFont['fvar'].axes]
        header = {}
        headerSize = sstruct.calcsize(AVAR_HEADER_FORMAT)
        header = sstruct.unpack(AVAR_HEADER_FORMAT, data[0:headerSize])
        majorVersion = header['majorVersion']
        if majorVersion != 1:
            raise TTLibError("unsupported 'avar' version %d" % majorVersion)
        pos = headerSize
        for axis in axisTags:
            segments = self.segments[axis] = {}
            numPairs = struct.unpack('>H', data[pos:pos + 2])[0]
            pos = pos + 2
            for _ in range(numPairs):
                fromValue, toValue = struct.unpack('>hh', data[pos:pos + 4])
                segments[fixedToFloat(fromValue, 14)] = fixedToFloat(toValue, 14)
                pos = pos + 4

    def toXML(self, writer, ttFont):
        axisTags = [axis.axisTag for axis in ttFont['fvar'].axes]
        for axis in axisTags:
            writer.begintag('segment', axis=axis)
            writer.newline()
            for key, value in sorted(self.segments[axis].items()):
                key = fixedToFloat(floatToFixed(key, 14), 14)
                value = fixedToFloat(floatToFixed(value, 14), 14)
                writer.simpletag('mapping', **{'from': key, 'to': value})
                writer.newline()
            writer.endtag('segment')
            writer.newline()

    def fromXML(self, name, attrs, content, ttFont):
        if name == 'segment':
            axis = attrs['axis']
            segment = self.segments[axis] = {}
            for element in content:
                if isinstance(element, tuple):
                    elementName, elementAttrs, _ = element
                    if elementName == 'mapping':
                        fromValue = safeEval(elementAttrs['from'])
                        toValue = safeEval(elementAttrs['to'])
                        if fromValue in segment:
                            log.warning("duplicate entry for %s in axis '%s'", fromValue, axis)
                        segment[fromValue] = toValue
