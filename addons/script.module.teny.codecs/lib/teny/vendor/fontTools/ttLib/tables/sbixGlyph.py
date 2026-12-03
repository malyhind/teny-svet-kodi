# -*- coding: utf-8 -*-
from __future__ import print_function, division, absolute_import
from teny.vendor._text_compat import _frombytes, _tobytes
from teny.vendor.fontTools.misc.py23 import *
from teny.vendor.fontTools.misc import sstruct
from teny.vendor.fontTools.misc.textTools import readHex, safeEval
import struct
sbixGlyphHeaderFormat = '\n\t>\n\toriginOffsetX: h\t# The x-value of the point in the glyph relative to its\n\t\t\t\t\t\t# lower-left corner which corresponds to the origin of\n\t\t\t\t\t\t# the glyph on the screen, that is the point on the\n\t\t\t\t\t\t# baseline at the left edge of the glyph.\n\toriginOffsetY: h\t# The y-value of the point in the glyph relative to its\n\t\t\t\t\t\t# lower-left corner which corresponds to the origin of\n\t\t\t\t\t\t# the glyph on the screen, that is the point on the\n\t\t\t\t\t\t# baseline at the left edge of the glyph.\n\tgraphicType:  4s\t# e.g. "png "\n'
sbixGlyphHeaderFormatSize = sstruct.calcsize(sbixGlyphHeaderFormat)

class Glyph(object):

    def __init__(self, glyphName=None, referenceGlyphName=None, originOffsetX=0, originOffsetY=0, graphicType=None, imageData=None, rawdata=None, gid=0):
        self.gid = gid
        self.glyphName = glyphName
        self.referenceGlyphName = referenceGlyphName
        self.originOffsetX = originOffsetX
        self.originOffsetY = originOffsetY
        self.rawdata = rawdata
        self.graphicType = graphicType
        self.imageData = imageData
        if self.graphicType is not None:
            if self.graphicType[-1] == '\x00':
                self.graphicType = self.graphicType[:-1]
            if len(self.graphicType) > 4:
                from teny.vendor.fontTools import ttLib
                raise ttLib.TTLibError('Glyph.graphicType must not be longer than 4 characters.')
            elif len(self.graphicType) < 4:
                self.graphicType += '    '[:4 - len(self.graphicType)]

    def decompile(self, ttFont):
        self.glyphName = ttFont.getGlyphName(self.gid)
        if self.rawdata is None:
            from teny.vendor.fontTools import ttLib
            raise ttLib.TTLibError('No table data to decompile')
        if len(self.rawdata) > 0:
            if len(self.rawdata) < sbixGlyphHeaderFormatSize:
                from teny.vendor.fontTools import ttLib
                raise ttLib.TTLibError('Glyph header too short.')
            sstruct.unpack(sbixGlyphHeaderFormat, self.rawdata[:sbixGlyphHeaderFormatSize], self)
            if self.graphicType == 'dupe':
                gid, = struct.unpack('>H', self.rawdata[sbixGlyphHeaderFormatSize:])
                self.referenceGlyphName = ttFont.getGlyphName(gid)
            else:
                self.imageData = self.rawdata[sbixGlyphHeaderFormatSize:]
                self.referenceGlyphName = None
        del self.rawdata
        del self.gid

    def compile(self, ttFont):
        if self.glyphName is None:
            from teny.vendor.fontTools import ttLib
            raise ttLib.TTLibError("Can't compile Glyph without glyph name")
        self.gid = struct.pack('>H', ttFont.getGlyphID(self.glyphName))
        if self.graphicType is None:
            self.rawdata = b''
        else:
            self.rawdata = sstruct.pack(sbixGlyphHeaderFormat, self) + self.imageData

    def toXML(self, xmlWriter, ttFont):
        if self.graphicType == None:
            xmlWriter.simpletag('glyph', name=self.glyphName)
            xmlWriter.newline()
            return
        xmlWriter.begintag('glyph', graphicType=self.graphicType, name=self.glyphName, originOffsetX=self.originOffsetX, originOffsetY=self.originOffsetY)
        xmlWriter.newline()
        if self.graphicType == 'dupe':
            xmlWriter.simpletag('ref', glyphname=self.referenceGlyphName)
        else:
            xmlWriter.begintag('hexdata')
            xmlWriter.newline()
            xmlWriter.dumphex(self.imageData)
            xmlWriter.endtag('hexdata')
        xmlWriter.newline()
        xmlWriter.endtag('glyph')
        xmlWriter.newline()

    def fromXML(self, name, attrs, content, ttFont):
        if name == 'ref':
            self.imageData = struct.pack('>H', ttFont.getGlyphID(safeEval("'''" + attrs['glyphname'] + "'''")))
        elif name == 'hexdata':
            self.imageData = readHex(content)
        else:
            from teny.vendor.fontTools import ttLib
            raise ttLib.TTLibError("can't handle '%s' element" % name)
