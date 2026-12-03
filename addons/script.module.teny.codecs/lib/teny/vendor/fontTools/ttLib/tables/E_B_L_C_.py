# -*- coding: utf-8 -*-
from __future__ import print_function, division, absolute_import
from teny.vendor._text_compat import _frombytes, _tobytes
from teny.vendor.fontTools.misc.py23 import *
from teny.vendor.fontTools.misc import sstruct
from . import DefaultTable
from teny.vendor.fontTools.misc.textTools import safeEval
from .BitmapGlyphMetrics import BigGlyphMetrics, bigGlyphMetricsFormat, SmallGlyphMetrics, smallGlyphMetricsFormat
import struct
import itertools
from collections import deque
import logging
log = logging.getLogger(__name__)
eblcHeaderFormat = '\n\t> # big endian\n\tversion:  16.16F\n\tnumSizes: I\n'
bitmapSizeTableFormatPart1 = '\n\t> # big endian\n\tindexSubTableArrayOffset: I\n\tindexTablesSize:          I\n\tnumberOfIndexSubTables:   I\n\tcolorRef:                 I\n'
sbitLineMetricsFormat = '\n\t> # big endian\n\tascender:              b\n\tdescender:             b\n\twidthMax:              B\n\tcaretSlopeNumerator:   b\n\tcaretSlopeDenominator: b\n\tcaretOffset:           b\n\tminOriginSB:           b\n\tminAdvanceSB:          b\n\tmaxBeforeBL:           b\n\tminAfterBL:            b\n\tpad1:                  b\n\tpad2:                  b\n'
bitmapSizeTableFormatPart2 = '\n\t> # big endian\n\tstartGlyphIndex: H\n\tendGlyphIndex:   H\n\tppemX:           B\n\tppemY:           B\n\tbitDepth:        B\n\tflags:           b\n'
indexSubTableArrayFormat = '>HHL'
indexSubTableArraySize = struct.calcsize(indexSubTableArrayFormat)
indexSubHeaderFormat = '>HHL'
indexSubHeaderSize = struct.calcsize(indexSubHeaderFormat)
codeOffsetPairFormat = '>HH'
codeOffsetPairSize = struct.calcsize(codeOffsetPairFormat)

class table_E_B_L_C_(DefaultTable.DefaultTable):
    dependencies = ['EBDT']

    def getIndexFormatClass(self, indexFormat):
        return eblc_sub_table_classes[indexFormat]

    def decompile(self, data, ttFont):
        origData = data
        i = 0
        dummy = sstruct.unpack(eblcHeaderFormat, data[:8], self)
        i += 8
        self.strikes = []
        for curStrikeIndex in range(self.numSizes):
            curStrike = Strike()
            self.strikes.append(curStrike)
            curTable = curStrike.bitmapSizeTable
            dummy = sstruct.unpack2(bitmapSizeTableFormatPart1, data[i:i + 16], curTable)
            i += 16
            for metric in ('hori', 'vert'):
                metricObj = SbitLineMetrics()
                vars(curTable)[metric] = metricObj
                dummy = sstruct.unpack2(sbitLineMetricsFormat, data[i:i + 12], metricObj)
                i += 12
            dummy = sstruct.unpack(bitmapSizeTableFormatPart2, data[i:i + 8], curTable)
            i += 8
        for curStrike in self.strikes:
            curTable = curStrike.bitmapSizeTable
            for subtableIndex in range(curTable.numberOfIndexSubTables):
                i = curTable.indexSubTableArrayOffset + subtableIndex * indexSubTableArraySize
                tup = struct.unpack(indexSubTableArrayFormat, data[i:i + indexSubTableArraySize])
                firstGlyphIndex, lastGlyphIndex, additionalOffsetToIndexSubtable = tup
                i = curTable.indexSubTableArrayOffset + additionalOffsetToIndexSubtable
                tup = struct.unpack(indexSubHeaderFormat, data[i:i + indexSubHeaderSize])
                indexFormat, imageFormat, imageDataOffset = tup
                indexFormatClass = self.getIndexFormatClass(indexFormat)
                indexSubTable = indexFormatClass(data[i + indexSubHeaderSize:], ttFont)
                indexSubTable.firstGlyphIndex = firstGlyphIndex
                indexSubTable.lastGlyphIndex = lastGlyphIndex
                indexSubTable.additionalOffsetToIndexSubtable = additionalOffsetToIndexSubtable
                indexSubTable.indexFormat = indexFormat
                indexSubTable.imageFormat = imageFormat
                indexSubTable.imageDataOffset = imageDataOffset
                indexSubTable.decompile()
                curStrike.indexSubTables.append(indexSubTable)

    def compile(self, ttFont):
        dataList = []
        self.numSizes = len(self.strikes)
        dataList.append(sstruct.pack(eblcHeaderFormat, self))
        dataSize = len(dataList[0])
        for curStrike in self.strikes:
            dataSize += sstruct.calcsize(bitmapSizeTableFormatPart1)
            dataSize += len(('hori', 'vert')) * sstruct.calcsize(sbitLineMetricsFormat)
            dataSize += sstruct.calcsize(bitmapSizeTableFormatPart2)
        indexSubTablePairDataList = []
        for curStrike in self.strikes:
            curTable = curStrike.bitmapSizeTable
            curTable.numberOfIndexSubTables = len(curStrike.indexSubTables)
            curTable.indexSubTableArrayOffset = dataSize
            sizeOfSubTableArray = curTable.numberOfIndexSubTables * indexSubTableArraySize
            lowerBound = dataSize
            dataSize += sizeOfSubTableArray
            upperBound = dataSize
            indexSubTableDataList = []
            for indexSubTable in curStrike.indexSubTables:
                indexSubTable.additionalOffsetToIndexSubtable = dataSize - curTable.indexSubTableArrayOffset
                glyphIds = list(map(ttFont.getGlyphID, indexSubTable.names))
                indexSubTable.firstGlyphIndex = min(glyphIds)
                indexSubTable.lastGlyphIndex = max(glyphIds)
                data = indexSubTable.compile(ttFont)
                indexSubTableDataList.append(data)
                dataSize += len(data)
            curTable.startGlyphIndex = min((ist.firstGlyphIndex for ist in curStrike.indexSubTables))
            curTable.endGlyphIndex = max((ist.lastGlyphIndex for ist in curStrike.indexSubTables))
            for i in curStrike.indexSubTables:
                data = struct.pack(indexSubHeaderFormat, i.firstGlyphIndex, i.lastGlyphIndex, i.additionalOffsetToIndexSubtable)
                indexSubTablePairDataList.append(data)
            indexSubTablePairDataList.extend(indexSubTableDataList)
            curTable.indexTablesSize = dataSize - curTable.indexSubTableArrayOffset
        for curStrike in self.strikes:
            curTable = curStrike.bitmapSizeTable
            data = sstruct.pack(bitmapSizeTableFormatPart1, curTable)
            dataList.append(data)
            for metric in ('hori', 'vert'):
                metricObj = vars(curTable)[metric]
                data = sstruct.pack(sbitLineMetricsFormat, metricObj)
                dataList.append(data)
            data = sstruct.pack(bitmapSizeTableFormatPart2, curTable)
            dataList.append(data)
        dataList.extend(indexSubTablePairDataList)
        return bytesjoin(dataList)

    def toXML(self, writer, ttFont):
        writer.simpletag('header', [('version', self.version)])
        writer.newline()
        for curIndex, curStrike in enumerate(self.strikes):
            curStrike.toXML(curIndex, writer, ttFont)

    def fromXML(self, name, attrs, content, ttFont):
        if name == 'header':
            self.version = safeEval(attrs['version'])
        elif name == 'strike':
            if not hasattr(self, 'strikes'):
                self.strikes = []
            strikeIndex = safeEval(attrs['index'])
            curStrike = Strike()
            curStrike.fromXML(name, attrs, content, ttFont, self)
            if strikeIndex >= len(self.strikes):
                self.strikes += [None] * (strikeIndex + 1 - len(self.strikes))
            assert self.strikes[strikeIndex] is None, 'Duplicate strike EBLC indices.'
            self.strikes[strikeIndex] = curStrike

class Strike(object):

    def __init__(self):
        self.bitmapSizeTable = BitmapSizeTable()
        self.indexSubTables = []

    def toXML(self, strikeIndex, writer, ttFont):
        writer.begintag('strike', [('index', strikeIndex)])
        writer.newline()
        self.bitmapSizeTable.toXML(writer, ttFont)
        writer.comment('GlyphIds are written but not read. The firstGlyphIndex and\nlastGlyphIndex values will be recalculated by the compiler.')
        writer.newline()
        for indexSubTable in self.indexSubTables:
            indexSubTable.toXML(writer, ttFont)
        writer.endtag('strike')
        writer.newline()

    def fromXML(self, name, attrs, content, ttFont, locator):
        for element in content:
            if not isinstance(element, tuple):
                continue
            name, attrs, content = element
            if name == 'bitmapSizeTable':
                self.bitmapSizeTable.fromXML(name, attrs, content, ttFont)
            elif name.startswith(_indexSubTableSubclassPrefix):
                indexFormat = safeEval(name[len(_indexSubTableSubclassPrefix):])
                indexFormatClass = locator.getIndexFormatClass(indexFormat)
                indexSubTable = indexFormatClass(None, None)
                indexSubTable.indexFormat = indexFormat
                indexSubTable.fromXML(name, attrs, content, ttFont)
                self.indexSubTables.append(indexSubTable)

class BitmapSizeTable(object):

    def _getXMLMetricNames(self):
        dataNames = sstruct.getformat(bitmapSizeTableFormatPart1)[1]
        dataNames = dataNames + sstruct.getformat(bitmapSizeTableFormatPart2)[1]
        return dataNames[3:]

    def toXML(self, writer, ttFont):
        writer.begintag('bitmapSizeTable')
        writer.newline()
        for metric in ('hori', 'vert'):
            getattr(self, metric).toXML(metric, writer, ttFont)
        for metricName in self._getXMLMetricNames():
            writer.simpletag(metricName, value=getattr(self, metricName))
            writer.newline()
        writer.endtag('bitmapSizeTable')
        writer.newline()

    def fromXML(self, name, attrs, content, ttFont):
        dataNames = set(self._getXMLMetricNames())
        for element in content:
            if not isinstance(element, tuple):
                continue
            name, attrs, content = element
            if name == 'sbitLineMetrics':
                direction = attrs['direction']
                assert direction in ('hori', 'vert'), 'SbitLineMetrics direction specified invalid.'
                metricObj = SbitLineMetrics()
                metricObj.fromXML(name, attrs, content, ttFont)
                vars(self)[direction] = metricObj
            elif name in dataNames:
                vars(self)[name] = safeEval(attrs['value'])
            else:
                log.warning("unknown name '%s' being ignored in BitmapSizeTable.", name)

class SbitLineMetrics(object):

    def toXML(self, name, writer, ttFont):
        writer.begintag('sbitLineMetrics', [('direction', name)])
        writer.newline()
        for metricName in sstruct.getformat(sbitLineMetricsFormat)[1]:
            writer.simpletag(metricName, value=getattr(self, metricName))
            writer.newline()
        writer.endtag('sbitLineMetrics')
        writer.newline()

    def fromXML(self, name, attrs, content, ttFont):
        metricNames = set(sstruct.getformat(sbitLineMetricsFormat)[1])
        for element in content:
            if not isinstance(element, tuple):
                continue
            name, attrs, content = element
            if name in metricNames:
                vars(self)[name] = safeEval(attrs['value'])
_indexSubTableSubclassPrefix = 'eblc_index_sub_table_'

class EblcIndexSubTable(object):

    def __init__(self, data, ttFont):
        self.data = data
        self.ttFont = ttFont

    def __getattr__(self, attr):
        if attr[:2] == '__':
            raise AttributeError(attr)
        if not hasattr(self, 'data'):
            raise AttributeError(attr)
        self.decompile()
        return getattr(self, attr)

    def compile(self, ttFont):
        return struct.pack(indexSubHeaderFormat, self.indexFormat, self.imageFormat, self.imageDataOffset)

    def toXML(self, writer, ttFont):
        writer.begintag(self.__class__.__name__, [('imageFormat', self.imageFormat), ('firstGlyphIndex', self.firstGlyphIndex), ('lastGlyphIndex', self.lastGlyphIndex)])
        writer.newline()
        self.writeMetrics(writer, ttFont)
        glyphIds = map(ttFont.getGlyphID, self.names)
        for glyphName, glyphId in zip(self.names, glyphIds):
            writer.simpletag('glyphLoc', name=glyphName, id=glyphId)
            writer.newline()
        writer.endtag(self.__class__.__name__)
        writer.newline()

    def fromXML(self, name, attrs, content, ttFont):
        self.imageFormat = safeEval(attrs['imageFormat'])
        self.firstGlyphIndex = safeEval(attrs['firstGlyphIndex'])
        self.lastGlyphIndex = safeEval(attrs['lastGlyphIndex'])
        self.readMetrics(name, attrs, content, ttFont)
        self.names = []
        for element in content:
            if not isinstance(element, tuple):
                continue
            name, attrs, content = element
            if name == 'glyphLoc':
                self.names.append(attrs['name'])

    def writeMetrics(self, writer, ttFont):
        pass

    def readMetrics(self, name, attrs, content, ttFont):
        pass

    def padBitmapData(self, data):
        return data

    def removeSkipGlyphs(self):

        def isValidLocation(args):
            name, (startByte, endByte) = args
            return startByte < endByte
        dataPairs = list(filter(isValidLocation, zip(self.names, self.locations)))
        self.names, self.locations = list(map(list, zip(*dataPairs)))

def _createOffsetArrayIndexSubTableMixin(formatStringForDataType):
    dataFormat = '>' + formatStringForDataType
    offsetDataSize = struct.calcsize(dataFormat)

    class OffsetArrayIndexSubTableMixin(object):

        def decompile(self):
            numGlyphs = self.lastGlyphIndex - self.firstGlyphIndex + 1
            indexingOffsets = [glyphIndex * offsetDataSize for glyphIndex in range(numGlyphs + 2)]
            indexingLocations = zip(indexingOffsets, indexingOffsets[1:])
            offsetArray = [struct.unpack(dataFormat, self.data[slice(*loc)])[0] for loc in indexingLocations]
            glyphIds = list(range(self.firstGlyphIndex, self.lastGlyphIndex + 1))
            modifiedOffsets = [offset + self.imageDataOffset for offset in offsetArray]
            self.locations = list(zip(modifiedOffsets, modifiedOffsets[1:]))
            self.names = list(map(self.ttFont.getGlyphName, glyphIds))
            self.removeSkipGlyphs()
            del self.data, self.ttFont

        def compile(self, ttFont):
            for curLoc, nxtLoc in zip(self.locations, self.locations[1:]):
                assert curLoc[1] == nxtLoc[0], 'Data must be consecutive in indexSubTable offset formats'
            glyphIds = list(map(ttFont.getGlyphID, self.names))
            assert all((glyphIds[i] < glyphIds[i + 1] for i in range(len(glyphIds) - 1)))
            idQueue = deque(glyphIds)
            locQueue = deque(self.locations)
            allGlyphIds = list(range(self.firstGlyphIndex, self.lastGlyphIndex + 1))
            allLocations = []
            for curId in allGlyphIds:
                if curId != idQueue[0]:
                    allLocations.append((locQueue[0][0], locQueue[0][0]))
                else:
                    idQueue.popleft()
                    allLocations.append(locQueue.popleft())
            offsets = list(allLocations[0]) + [loc[1] for loc in allLocations[1:]]
            self.imageDataOffset = min(offsets)
            offsetArray = [offset - self.imageDataOffset for offset in offsets]
            dataList = [EblcIndexSubTable.compile(self, ttFont)]
            dataList += [struct.pack(dataFormat, offsetValue) for offsetValue in offsetArray]
            if offsetDataSize * len(dataList) % 4 != 0:
                dataList.append(struct.pack(dataFormat, 0))
            return bytesjoin(dataList)
    return OffsetArrayIndexSubTableMixin

class FixedSizeIndexSubTableMixin(object):

    def writeMetrics(self, writer, ttFont):
        writer.simpletag('imageSize', value=self.imageSize)
        writer.newline()
        self.metrics.toXML(writer, ttFont)

    def readMetrics(self, name, attrs, content, ttFont):
        for element in content:
            if not isinstance(element, tuple):
                continue
            name, attrs, content = element
            if name == 'imageSize':
                self.imageSize = safeEval(attrs['value'])
            elif name == BigGlyphMetrics.__name__:
                self.metrics = BigGlyphMetrics()
                self.metrics.fromXML(name, attrs, content, ttFont)
            elif name == SmallGlyphMetrics.__name__:
                log.warning('SmallGlyphMetrics being ignored in format %d.', self.indexFormat)

    def padBitmapData(self, data):
        assert len(data) <= self.imageSize, 'Data in indexSubTable format %d must be less than the fixed size.' % self.indexFormat
        pad = (self.imageSize - len(data)) * b'\x00'
        return data + pad

class eblc_index_sub_table_1(_createOffsetArrayIndexSubTableMixin('L'), EblcIndexSubTable):
    pass

class eblc_index_sub_table_2(FixedSizeIndexSubTableMixin, EblcIndexSubTable):

    def decompile(self):
        self.imageSize, = struct.unpack('>L', self.data[:4])
        self.metrics = BigGlyphMetrics()
        sstruct.unpack2(bigGlyphMetricsFormat, self.data[4:], self.metrics)
        glyphIds = list(range(self.firstGlyphIndex, self.lastGlyphIndex + 1))
        offsets = [self.imageSize * i + self.imageDataOffset for i in range(len(glyphIds) + 1)]
        self.locations = list(zip(offsets, offsets[1:]))
        self.names = list(map(self.ttFont.getGlyphName, glyphIds))
        del self.data, self.ttFont

    def compile(self, ttFont):
        glyphIds = list(map(ttFont.getGlyphID, self.names))
        assert glyphIds == list(range(self.firstGlyphIndex, self.lastGlyphIndex + 1)), 'Format 2 ids must be consecutive.'
        self.imageDataOffset = min(next(iter(zip(*self.locations))))
        dataList = [EblcIndexSubTable.compile(self, ttFont)]
        dataList.append(struct.pack('>L', self.imageSize))
        dataList.append(sstruct.pack(bigGlyphMetricsFormat, self.metrics))
        return bytesjoin(dataList)

class eblc_index_sub_table_3(_createOffsetArrayIndexSubTableMixin('H'), EblcIndexSubTable):
    pass

class eblc_index_sub_table_4(EblcIndexSubTable):

    def decompile(self):
        numGlyphs, = struct.unpack('>L', self.data[:4])
        data = self.data[4:]
        indexingOffsets = [glyphIndex * codeOffsetPairSize for glyphIndex in range(numGlyphs + 2)]
        indexingLocations = zip(indexingOffsets, indexingOffsets[1:])
        glyphArray = [struct.unpack(codeOffsetPairFormat, data[slice(*loc)]) for loc in indexingLocations]
        glyphIds, offsets = list(map(list, zip(*glyphArray)))
        glyphIds.pop()
        offsets = [offset + self.imageDataOffset for offset in offsets]
        self.locations = list(zip(offsets, offsets[1:]))
        self.names = list(map(self.ttFont.getGlyphName, glyphIds))
        del self.data, self.ttFont

    def compile(self, ttFont):
        for curLoc, nxtLoc in zip(self.locations, self.locations[1:]):
            assert curLoc[1] == nxtLoc[0], 'Data must be consecutive in indexSubTable format 4'
        offsets = list(self.locations[0]) + [loc[1] for loc in self.locations[1:]]
        self.imageDataOffset = min(offsets)
        offsets = [offset - self.imageDataOffset for offset in offsets]
        glyphIds = list(map(ttFont.getGlyphID, self.names))
        idsPlusPad = list(itertools.chain(glyphIds, [0]))
        dataList = [EblcIndexSubTable.compile(self, ttFont)]
        dataList.append(struct.pack('>L', len(glyphIds)))
        tmp = [struct.pack(codeOffsetPairFormat, *cop) for cop in zip(idsPlusPad, offsets)]
        dataList += tmp
        data = bytesjoin(dataList)
        return data

class eblc_index_sub_table_5(FixedSizeIndexSubTableMixin, EblcIndexSubTable):

    def decompile(self):
        self.origDataLen = 0
        self.imageSize, = struct.unpack('>L', self.data[:4])
        data = self.data[4:]
        self.metrics, data = sstruct.unpack2(bigGlyphMetricsFormat, data, BigGlyphMetrics())
        numGlyphs, = struct.unpack('>L', data[:4])
        data = data[4:]
        glyphIds = [struct.unpack('>H', data[2 * i:2 * (i + 1)])[0] for i in range(numGlyphs)]
        offsets = [self.imageSize * i + self.imageDataOffset for i in range(len(glyphIds) + 1)]
        self.locations = list(zip(offsets, offsets[1:]))
        self.names = list(map(self.ttFont.getGlyphName, glyphIds))
        del self.data, self.ttFont

    def compile(self, ttFont):
        self.imageDataOffset = min(next(iter(zip(*self.locations))))
        dataList = [EblcIndexSubTable.compile(self, ttFont)]
        dataList.append(struct.pack('>L', self.imageSize))
        dataList.append(sstruct.pack(bigGlyphMetricsFormat, self.metrics))
        glyphIds = list(map(ttFont.getGlyphID, self.names))
        dataList.append(struct.pack('>L', len(glyphIds)))
        dataList += [struct.pack('>H', curId) for curId in glyphIds]
        if len(glyphIds) % 2 == 1:
            dataList.append(struct.pack('>H', 0))
        return bytesjoin(dataList)
eblc_sub_table_classes = {1: eblc_index_sub_table_1, 2: eblc_index_sub_table_2, 3: eblc_index_sub_table_3, 4: eblc_index_sub_table_4, 5: eblc_index_sub_table_5}
