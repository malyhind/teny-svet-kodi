# -*- coding: utf-8 -*-
from __future__ import print_function, division, absolute_import
from teny.vendor._text_compat import _frombytes, _tobytes
from teny.vendor.fontTools.misc.py23 import *
from teny.vendor.fontTools.misc.textTools import safeEval, readHex
from teny.vendor.fontTools.misc.encodingTools import getEncoding
from teny.vendor.fontTools.ttLib import getSearchRange
from teny.vendor.fontTools.unicode import Unicode
from . import DefaultTable
import sys
import struct
import array
import logging
log = logging.getLogger(__name__)

def _make_map(font, chars, gids):
    assert len(chars) == len(gids)
    cmap = {}
    glyphOrder = font.getGlyphOrder()
    for char, gid in zip(chars, gids):
        if gid == 0:
            continue
        try:
            name = glyphOrder[gid]
        except IndexError:
            name = font.getGlyphName(gid)
        cmap[char] = name
    return cmap

class table__c_m_a_p(DefaultTable.DefaultTable):

    def getcmap(self, platformID, platEncID):
        for subtable in self.tables:
            if subtable.platformID == platformID and subtable.platEncID == platEncID:
                return subtable
        return None

    def getBestCmap(self, cmapPreferences=((3, 10), (0, 6), (0, 4), (3, 1), (0, 3), (0, 2), (0, 1), (0, 0))):
        """Return the 'best' unicode cmap dictionary available in the font,
		or None, if no unicode cmap subtable is available.

		By default it will search for the following (platformID, platEncID)
		pairs:
			(3, 10), (0, 6), (0, 4), (3, 1), (0, 3), (0, 2), (0, 1), (0, 0)
		This can be customized via the cmapPreferences argument.
		"""
        for platformID, platEncID in cmapPreferences:
            cmapSubtable = self.getcmap(platformID, platEncID)
            if cmapSubtable is not None:
                return cmapSubtable.cmap
        return None

    def buildReversed(self):
        """Returns a reverse cmap such as {'one':{0x31}, 'A':{0x41,0x391}}.

		The values are sets of Unicode codepoints because
		some fonts map different codepoints to the same glyph.
		For example, U+0041 LATIN CAPITAL LETTER A and U+0391
		GREEK CAPITAL LETTER ALPHA are sometimes the same glyph.
		"""
        result = {}
        for subtable in self.tables:
            if subtable.isUnicode():
                for codepoint, name in subtable.cmap.items():
                    result.setdefault(name, set()).add(codepoint)
        return result

    def decompile(self, data, ttFont):
        tableVersion, numSubTables = struct.unpack('>HH', data[:4])
        self.tableVersion = int(tableVersion)
        self.tables = tables = []
        seenOffsets = {}
        for i in range(numSubTables):
            platformID, platEncID, offset = struct.unpack('>HHl', data[4 + i * 8:4 + (i + 1) * 8])
            platformID, platEncID = (int(platformID), int(platEncID))
            format, length = struct.unpack('>HH', data[offset:offset + 4])
            if format in [8, 10, 12, 13]:
                format, reserved, length = struct.unpack('>HHL', data[offset:offset + 8])
            elif format in [14]:
                format, length = struct.unpack('>HL', data[offset:offset + 6])
            if not length:
                log.error('cmap subtable is reported as having zero length: platformID %s, platEncID %s, format %s offset %s. Skipping table.', platformID, platEncID, format, offset)
                continue
            table = CmapSubtable.newSubtable(format)
            table.platformID = platformID
            table.platEncID = platEncID
            table.decompileHeader(data[offset:offset + int(length)], ttFont)
            if offset in seenOffsets:
                table.data = None
                table.cmap = tables[seenOffsets[offset]].cmap
            else:
                seenOffsets[offset] = i
            tables.append(table)

    def compile(self, ttFont):
        self.tables.sort()
        numSubTables = len(self.tables)
        totalOffset = 4 + 8 * numSubTables
        data = struct.pack('>HH', self.tableVersion, numSubTables)
        tableData = b''
        seen = {}
        done = {}
        for table in self.tables:
            try:
                offset = seen[id(table.cmap)]
            except KeyError:
                chunk = table.compile(ttFont)
                if chunk in done:
                    offset = done[chunk]
                else:
                    offset = seen[id(table.cmap)] = done[chunk] = totalOffset + len(tableData)
                    tableData = tableData + chunk
            data = data + struct.pack('>HHl', table.platformID, table.platEncID, offset)
        return data + tableData

    def toXML(self, writer, ttFont):
        writer.simpletag('tableVersion', version=self.tableVersion)
        writer.newline()
        for table in self.tables:
            table.toXML(writer, ttFont)

    def fromXML(self, name, attrs, content, ttFont):
        if name == 'tableVersion':
            self.tableVersion = safeEval(attrs['version'])
            return
        if name[:12] != 'cmap_format_':
            return
        if not hasattr(self, 'tables'):
            self.tables = []
        format = safeEval(name[12:])
        table = CmapSubtable.newSubtable(format)
        table.platformID = safeEval(attrs['platformID'])
        table.platEncID = safeEval(attrs['platEncID'])
        table.fromXML(name, attrs, content, ttFont)
        self.tables.append(table)

class CmapSubtable(object):

    @staticmethod
    def getSubtableClass(format):
        """Return the subtable class for a format."""
        return cmap_classes.get(format, cmap_format_unknown)

    @staticmethod
    def newSubtable(format):
        """Return a new instance of a subtable for format."""
        subtableClass = CmapSubtable.getSubtableClass(format)
        return subtableClass(format)

    def __init__(self, format):
        self.format = format
        self.data = None
        self.ttFont = None

    def __getattr__(self, attr):
        if attr[:2] == '__':
            raise AttributeError(attr)
        if self.data is None:
            raise AttributeError(attr)
        self.decompile(None, None)
        self.data = None
        return getattr(self, attr)

    def decompileHeader(self, data, ttFont):
        format, length, language = struct.unpack('>HHH', data[:6])
        assert len(data) == length, 'corrupt cmap table format %d (data length: %d, header length: %d)' % (format, len(data), length)
        self.format = int(format)
        self.length = int(length)
        self.language = int(language)
        self.data = data[6:]
        self.ttFont = ttFont

    def toXML(self, writer, ttFont):
        writer.begintag(self.__class__.__name__, [('platformID', self.platformID), ('platEncID', self.platEncID), ('language', self.language)])
        writer.newline()
        codes = sorted(self.cmap.items())
        self._writeCodes(codes, writer)
        writer.endtag(self.__class__.__name__)
        writer.newline()

    def getEncoding(self, default=None):
        """Returns the Python encoding name for this cmap subtable based on its platformID,
		platEncID, and language.  If encoding for these values is not known, by default
		None is returned.  That can be overriden by passing a value to the default
		argument.

		Note that if you want to choose a "preferred" cmap subtable, most of the time
		self.isUnicode() is what you want as that one only returns true for the modern,
		commonly used, Unicode-compatible triplets, not the legacy ones.
		"""
        return getEncoding(self.platformID, self.platEncID, self.language, default)

    def isUnicode(self):
        return self.platformID == 0 or (self.platformID == 3 and self.platEncID in [0, 1, 10])

    def isSymbol(self):
        return self.platformID == 3 and self.platEncID == 0

    def _writeCodes(self, codes, writer):
        isUnicode = self.isUnicode()
        for code, name in codes:
            writer.simpletag('map', code=hex(code), name=name)
            if isUnicode:
                writer.comment(Unicode[code])
            writer.newline()

    def __lt__(self, other):
        if not isinstance(other, CmapSubtable):
            return NotImplemented
        selfTuple = (getattr(self, 'platformID', None), getattr(self, 'platEncID', None), getattr(self, 'language', None), self.__dict__)
        otherTuple = (getattr(other, 'platformID', None), getattr(other, 'platEncID', None), getattr(other, 'language', None), other.__dict__)
        return selfTuple < otherTuple

class cmap_format_0(CmapSubtable):

    def decompile(self, data, ttFont):
        if data is not None and ttFont is not None:
            self.decompileHeader(data, ttFont)
        else:
            assert data is None and ttFont is None, 'Need both data and ttFont arguments'
        data = self.data
        assert 262 == self.length, 'Format 0 cmap subtable not 262 bytes'
        gids = array.array('B')
        _frombytes(gids, self.data)
        charCodes = list(range(len(gids)))
        self.cmap = _make_map(self.ttFont, charCodes, gids)

    def compile(self, ttFont):
        if self.data:
            return struct.pack('>HHH', 0, 262, self.language) + self.data
        cmap = self.cmap
        assert set(cmap.keys()).issubset(range(256))
        getGlyphID = ttFont.getGlyphID
        valueList = [getGlyphID(cmap[i]) if i in cmap else 0 for i in range(256)]
        gids = array.array('B', valueList)
        data = struct.pack('>HHH', 0, 262, self.language) + _tobytes(gids)
        assert len(data) == 262
        return data

    def fromXML(self, name, attrs, content, ttFont):
        self.language = safeEval(attrs['language'])
        if not hasattr(self, 'cmap'):
            self.cmap = {}
        cmap = self.cmap
        for element in content:
            if not isinstance(element, tuple):
                continue
            name, attrs, content = element
            if name != 'map':
                continue
            cmap[safeEval(attrs['code'])] = attrs['name']
subHeaderFormat = '>HHhH'

class SubHeader(object):

    def __init__(self):
        self.firstCode = None
        self.entryCount = None
        self.idDelta = None
        self.idRangeOffset = None
        self.glyphIndexArray = []

class cmap_format_2(CmapSubtable):

    def setIDDelta(self, subHeader):
        subHeader.idDelta = 0
        minGI = subHeader.glyphIndexArray[0]
        for gid in subHeader.glyphIndexArray:
            if gid != 0 and gid < minGI:
                minGI = gid
        if minGI > 1:
            if minGI > 32767:
                subHeader.idDelta = -(65536 - minGI) - 1
            else:
                subHeader.idDelta = minGI - 1
            idDelta = subHeader.idDelta
            for i in range(subHeader.entryCount):
                gid = subHeader.glyphIndexArray[i]
                if gid > 0:
                    subHeader.glyphIndexArray[i] = gid - idDelta

    def decompile(self, data, ttFont):
        if data is not None and ttFont is not None:
            self.decompileHeader(data, ttFont)
        else:
            assert data is None and ttFont is None, 'Need both data and ttFont arguments'
        data = self.data
        subHeaderKeys = []
        maxSubHeaderindex = 0
        allKeys = array.array('H')
        _frombytes(allKeys, data[:512])
        data = data[512:]
        if sys.byteorder != 'big':
            allKeys.byteswap()
        subHeaderKeys = [key // 8 for key in allKeys]
        maxSubHeaderindex = max(subHeaderKeys)
        subHeaderList = []
        pos = 0
        for i in range(maxSubHeaderindex + 1):
            subHeader = SubHeader()
            subHeader.firstCode, subHeader.entryCount, subHeader.idDelta, subHeader.idRangeOffset = struct.unpack(subHeaderFormat, data[pos:pos + 8])
            pos += 8
            giDataPos = pos + subHeader.idRangeOffset - 2
            giList = array.array('H')
            _frombytes(giList, data[giDataPos:giDataPos + subHeader.entryCount * 2])
            if sys.byteorder != 'big':
                giList.byteswap()
            subHeader.glyphIndexArray = giList
            subHeaderList.append(subHeader)
        self.data = b''
        cmap = {}
        notdefGI = 0
        for firstByte in range(256):
            subHeadindex = subHeaderKeys[firstByte]
            subHeader = subHeaderList[subHeadindex]
            if subHeadindex == 0:
                if firstByte < subHeader.firstCode or firstByte >= subHeader.firstCode + subHeader.entryCount:
                    continue
                else:
                    charCode = firstByte
                    offsetIndex = firstByte - subHeader.firstCode
                    gi = subHeader.glyphIndexArray[offsetIndex]
                    if gi != 0:
                        gi = (gi + subHeader.idDelta) % 65536
                    else:
                        continue
                cmap[charCode] = gi
            elif subHeader.entryCount:
                charCodeOffset = firstByte * 256 + subHeader.firstCode
                for offsetIndex in range(subHeader.entryCount):
                    charCode = charCodeOffset + offsetIndex
                    gi = subHeader.glyphIndexArray[offsetIndex]
                    if gi != 0:
                        gi = (gi + subHeader.idDelta) % 65536
                    else:
                        continue
                    cmap[charCode] = gi
        gids = list(cmap.values())
        charCodes = list(cmap.keys())
        self.cmap = _make_map(self.ttFont, charCodes, gids)

    def compile(self, ttFont):
        if self.data:
            return struct.pack('>HHH', self.format, self.length, self.language) + self.data
        kEmptyTwoCharCodeRange = -1
        notdefGI = 0
        items = sorted(self.cmap.items())
        charCodes = [item[0] for item in items]
        names = [item[1] for item in items]
        nameMap = ttFont.getReverseGlyphMap()
        try:
            gids = [nameMap[name] for name in names]
        except KeyError:
            nameMap = ttFont.getReverseGlyphMap(rebuild=True)
            try:
                gids = [nameMap[name] for name in names]
            except KeyError:
                gids = []
                for name in names:
                    try:
                        gid = nameMap[name]
                    except KeyError:
                        try:
                            if name[:3] == 'gid':
                                gid = int(name[3:])
                            else:
                                gid = ttFont.getGlyphID(name)
                        except:
                            raise KeyError(name)
                    gids.append(gid)
        subHeaderKeys = [kEmptyTwoCharCodeRange for x in range(256)]
        subHeaderList = []
        charCode = charCodes[0]
        if charCode > 255:
            subHeader = SubHeader()
            subHeader.firstCode = 0
            subHeader.entryCount = 0
            subHeader.idDelta = 0
            subHeader.idRangeOffset = 0
            subHeaderList.append(subHeader)
        lastFirstByte = -1
        items = zip(charCodes, gids)
        for charCode, gid in items:
            if gid == 0:
                continue
            firstbyte = charCode >> 8
            secondByte = charCode & 255
            if firstbyte != lastFirstByte:
                if lastFirstByte > -1:
                    self.setIDDelta(subHeader)
                    if lastFirstByte == 0:
                        for index in range(subHeader.entryCount):
                            charCode = subHeader.firstCode + index
                            subHeaderKeys[charCode] = 0
                    assert subHeader.entryCount == len(subHeader.glyphIndexArray), 'Error - subhead entry count does not match len of glyphID subrange.'
                subHeader = SubHeader()
                subHeader.firstCode = secondByte
                subHeader.entryCount = 1
                subHeader.glyphIndexArray.append(gid)
                subHeaderList.append(subHeader)
                subHeaderKeys[firstbyte] = len(subHeaderList) - 1
                lastFirstByte = firstbyte
            else:
                codeDiff = secondByte - (subHeader.firstCode + subHeader.entryCount)
                for i in range(codeDiff):
                    subHeader.glyphIndexArray.append(notdefGI)
                subHeader.glyphIndexArray.append(gid)
                subHeader.entryCount = subHeader.entryCount + codeDiff + 1
        self.setIDDelta(subHeader)
        subHeader = SubHeader()
        subHeader.firstCode = 0
        subHeader.entryCount = 0
        subHeader.idDelta = 0
        subHeader.idRangeOffset = 2
        subHeaderList.append(subHeader)
        emptySubheadIndex = len(subHeaderList) - 1
        for index in range(256):
            if subHeaderKeys[index] == kEmptyTwoCharCodeRange:
                subHeaderKeys[index] = emptySubheadIndex
        idRangeOffset = (len(subHeaderList) - 1) * 8 + 2
        subheadRangeLen = len(subHeaderList) - 1
        for index in range(subheadRangeLen):
            subHeader = subHeaderList[index]
            subHeader.idRangeOffset = 0
            for j in range(index):
                prevSubhead = subHeaderList[j]
                if prevSubhead.glyphIndexArray == subHeader.glyphIndexArray:
                    subHeader.idRangeOffset = prevSubhead.idRangeOffset - (index - j) * 8
                    subHeader.glyphIndexArray = []
                    break
            if subHeader.idRangeOffset == 0:
                subHeader.idRangeOffset = idRangeOffset
                idRangeOffset = idRangeOffset - 8 + subHeader.entryCount * 2
            else:
                idRangeOffset = idRangeOffset - 8
        length = 6 + 512 + 8 * len(subHeaderList)
        for subhead in subHeaderList[:-1]:
            length = length + len(subhead.glyphIndexArray) * 2
        dataList = [struct.pack('>HHH', 2, length, self.language)]
        for index in subHeaderKeys:
            dataList.append(struct.pack('>H', index * 8))
        for subhead in subHeaderList:
            dataList.append(struct.pack(subHeaderFormat, subhead.firstCode, subhead.entryCount, subhead.idDelta, subhead.idRangeOffset))
        for subhead in subHeaderList[:-1]:
            for gi in subhead.glyphIndexArray:
                dataList.append(struct.pack('>H', gi))
        data = bytesjoin(dataList)
        assert len(data) == length, 'Error: cmap format 2 is not same length as calculated! actual: ' + str(len(data)) + ' calc : ' + str(length)
        return data

    def fromXML(self, name, attrs, content, ttFont):
        self.language = safeEval(attrs['language'])
        if not hasattr(self, 'cmap'):
            self.cmap = {}
        cmap = self.cmap
        for element in content:
            if not isinstance(element, tuple):
                continue
            name, attrs, content = element
            if name != 'map':
                continue
            cmap[safeEval(attrs['code'])] = attrs['name']
cmap_format_4_format = '>7H'

def splitRange(startCode, endCode, cmap):
    if startCode == endCode:
        return ([], [endCode])
    lastID = cmap[startCode]
    lastCode = startCode
    inOrder = None
    orderedBegin = None
    subRanges = []
    for code in range(startCode + 1, endCode + 1):
        glyphID = cmap[code]
        if glyphID - 1 == lastID:
            if inOrder is None or not inOrder:
                inOrder = 1
                orderedBegin = lastCode
        elif inOrder:
            inOrder = 0
            subRanges.append((orderedBegin, lastCode))
            orderedBegin = None
        lastID = glyphID
        lastCode = code
    if inOrder:
        subRanges.append((orderedBegin, lastCode))
    assert lastCode == endCode
    newRanges = []
    for b, e in subRanges:
        if b == startCode and e == endCode:
            break
        if b == startCode or e == endCode:
            threshold = 4
        else:
            threshold = 8
        if e - b + 1 > threshold:
            newRanges.append((b, e))
    subRanges = newRanges
    if not subRanges:
        return ([], [endCode])
    if subRanges[0][0] != startCode:
        subRanges.insert(0, (startCode, subRanges[0][0] - 1))
    if subRanges[-1][1] != endCode:
        subRanges.append((subRanges[-1][1] + 1, endCode))
    i = 1
    while i < len(subRanges):
        if subRanges[i - 1][1] + 1 != subRanges[i][0]:
            subRanges.insert(i, (subRanges[i - 1][1] + 1, subRanges[i][0] - 1))
            i = i + 1
        i = i + 1
    start = []
    end = []
    for b, e in subRanges:
        start.append(b)
        end.append(e)
    start.pop(0)
    assert len(start) + 1 == len(end)
    return (start, end)

class cmap_format_4(CmapSubtable):

    def decompile(self, data, ttFont):
        if data is not None and ttFont is not None:
            self.decompileHeader(data, ttFont)
        else:
            assert data is None and ttFont is None, 'Need both data and ttFont arguments'
        data = self.data
        segCountX2, searchRange, entrySelector, rangeShift = struct.unpack('>4H', data[:8])
        data = data[8:]
        segCount = segCountX2 // 2
        allCodes = array.array('H')
        _frombytes(allCodes, data)
        self.data = data = None
        if sys.byteorder != 'big':
            allCodes.byteswap()
        endCode = allCodes[:segCount]
        allCodes = allCodes[segCount + 1:]
        startCode = allCodes[:segCount]
        allCodes = allCodes[segCount:]
        idDelta = allCodes[:segCount]
        allCodes = allCodes[segCount:]
        idRangeOffset = allCodes[:segCount]
        glyphIndexArray = allCodes[segCount:]
        lenGIArray = len(glyphIndexArray)
        charCodes = []
        gids = []
        for i in range(len(startCode) - 1):
            start = startCode[i]
            delta = idDelta[i]
            rangeOffset = idRangeOffset[i]
            partial = rangeOffset // 2 - start + i - len(idRangeOffset)
            rangeCharCodes = list(range(startCode[i], endCode[i] + 1))
            charCodes.extend(rangeCharCodes)
            if rangeOffset == 0:
                gids.extend([charCode + delta & 65535 for charCode in rangeCharCodes])
            else:
                for charCode in rangeCharCodes:
                    index = charCode + partial
                    assert index < lenGIArray, 'In format 4 cmap, range (%d), the calculated index (%d) into the glyph index array is not less than the length of the array (%d) !' % (i, index, lenGIArray)
                    if glyphIndexArray[index] != 0:
                        glyphID = glyphIndexArray[index] + delta
                    else:
                        glyphID = 0
                    gids.append(glyphID & 65535)
        self.cmap = _make_map(self.ttFont, charCodes, gids)

    def compile(self, ttFont):
        if self.data:
            return struct.pack('>HHH', self.format, self.length, self.language) + self.data
        charCodes = list(self.cmap.keys())
        if not charCodes:
            startCode = [65535]
            endCode = [65535]
        else:
            charCodes.sort()
            names = [self.cmap[code] for code in charCodes]
            nameMap = ttFont.getReverseGlyphMap()
            try:
                gids = [nameMap[name] for name in names]
            except KeyError:
                nameMap = ttFont.getReverseGlyphMap(rebuild=True)
                try:
                    gids = [nameMap[name] for name in names]
                except KeyError:
                    gids = []
                    for name in names:
                        try:
                            gid = nameMap[name]
                        except KeyError:
                            try:
                                if name[:3] == 'gid':
                                    gid = int(name[3:])
                                else:
                                    gid = ttFont.getGlyphID(name)
                            except:
                                raise KeyError(name)
                        gids.append(gid)
            cmap = {}
            for code, gid in zip(charCodes, gids):
                cmap[code] = gid
            lastCode = charCodes[0]
            endCode = []
            startCode = [lastCode]
            for charCode in charCodes[1:]:
                if charCode == lastCode + 1:
                    lastCode = charCode
                    continue
                start, end = splitRange(startCode[-1], lastCode, cmap)
                startCode.extend(start)
                endCode.extend(end)
                startCode.append(charCode)
                lastCode = charCode
            start, end = splitRange(startCode[-1], lastCode, cmap)
            startCode.extend(start)
            endCode.extend(end)
            startCode.append(65535)
            endCode.append(65535)
        idDelta = []
        idRangeOffset = []
        glyphIndexArray = []
        for i in range(len(endCode) - 1):
            indices = []
            for charCode in range(startCode[i], endCode[i] + 1):
                indices.append(cmap[charCode])
            if indices == list(range(indices[0], indices[0] + len(indices))):
                idDelta.append((indices[0] - startCode[i]) % 65536)
                idRangeOffset.append(0)
            else:
                idDelta.append(0)
                idRangeOffset.append(2 * (len(endCode) + len(glyphIndexArray) - i))
                glyphIndexArray.extend(indices)
        idDelta.append(1)
        idRangeOffset.append(0)
        segCount = len(endCode)
        segCountX2 = segCount * 2
        searchRange, entrySelector, rangeShift = getSearchRange(segCount, 2)
        charCodeArray = array.array('H', endCode + [0] + startCode)
        idDeltaArray = array.array('H', idDelta)
        restArray = array.array('H', idRangeOffset + glyphIndexArray)
        if sys.byteorder != 'big':
            charCodeArray.byteswap()
        if sys.byteorder != 'big':
            idDeltaArray.byteswap()
        if sys.byteorder != 'big':
            restArray.byteswap()
        data = _tobytes(charCodeArray) + _tobytes(idDeltaArray) + _tobytes(restArray)
        length = struct.calcsize(cmap_format_4_format) + len(data)
        header = struct.pack(cmap_format_4_format, self.format, length, self.language, segCountX2, searchRange, entrySelector, rangeShift)
        return header + data

    def fromXML(self, name, attrs, content, ttFont):
        self.language = safeEval(attrs['language'])
        if not hasattr(self, 'cmap'):
            self.cmap = {}
        cmap = self.cmap
        for element in content:
            if not isinstance(element, tuple):
                continue
            nameMap, attrsMap, dummyContent = element
            if nameMap != 'map':
                assert 0, 'Unrecognized keyword in cmap subtable'
            cmap[safeEval(attrsMap['code'])] = attrsMap['name']

class cmap_format_6(CmapSubtable):

    def decompile(self, data, ttFont):
        if data is not None and ttFont is not None:
            self.decompileHeader(data, ttFont)
        else:
            assert data is None and ttFont is None, 'Need both data and ttFont arguments'
        data = self.data
        firstCode, entryCount = struct.unpack('>HH', data[:4])
        firstCode = int(firstCode)
        data = data[4:]
        gids = array.array('H')
        _frombytes(gids, data[:2 * int(entryCount)])
        if sys.byteorder != 'big':
            gids.byteswap()
        self.data = data = None
        charCodes = list(range(firstCode, firstCode + len(gids)))
        self.cmap = _make_map(self.ttFont, charCodes, gids)

    def compile(self, ttFont):
        if self.data:
            return struct.pack('>HHH', self.format, self.length, self.language) + self.data
        cmap = self.cmap
        codes = sorted(cmap.keys())
        if codes:
            codes = list(range(codes[0], codes[-1] + 1))
            firstCode = codes[0]
            valueList = [ttFont.getGlyphID(cmap[code]) if code in cmap else 0 for code in codes]
            gids = array.array('H', valueList)
            if sys.byteorder != 'big':
                gids.byteswap()
            data = _tobytes(gids)
        else:
            data = b''
            firstCode = 0
        header = struct.pack('>HHHHH', 6, len(data) + 10, self.language, firstCode, len(codes))
        return header + data

    def fromXML(self, name, attrs, content, ttFont):
        self.language = safeEval(attrs['language'])
        if not hasattr(self, 'cmap'):
            self.cmap = {}
        cmap = self.cmap
        for element in content:
            if not isinstance(element, tuple):
                continue
            name, attrs, content = element
            if name != 'map':
                continue
            cmap[safeEval(attrs['code'])] = attrs['name']

class cmap_format_12_or_13(CmapSubtable):

    def __init__(self, format):
        self.format = format
        self.reserved = 0
        self.data = None
        self.ttFont = None

    def decompileHeader(self, data, ttFont):
        format, reserved, length, language, nGroups = struct.unpack('>HHLLL', data[:16])
        assert len(data) == 16 + nGroups * 12 == length, 'corrupt cmap table format %d (data length: %d, header length: %d)' % (self.format, len(data), length)
        self.format = format
        self.reserved = reserved
        self.length = length
        self.language = language
        self.nGroups = nGroups
        self.data = data[16:]
        self.ttFont = ttFont

    def decompile(self, data, ttFont):
        if data is not None and ttFont is not None:
            self.decompileHeader(data, ttFont)
        else:
            assert data is None and ttFont is None, 'Need both data and ttFont arguments'
        data = self.data
        charCodes = []
        gids = []
        pos = 0
        for i in range(self.nGroups):
            startCharCode, endCharCode, glyphID = struct.unpack('>LLL', data[pos:pos + 12])
            pos += 12
            lenGroup = 1 + endCharCode - startCharCode
            charCodes.extend(list(range(startCharCode, endCharCode + 1)))
            gids.extend(self._computeGIDs(glyphID, lenGroup))
        self.data = data = None
        self.cmap = _make_map(self.ttFont, charCodes, gids)

    def compile(self, ttFont):
        if self.data:
            return struct.pack('>HHLLL', self.format, self.reserved, self.length, self.language, self.nGroups) + self.data
        charCodes = list(self.cmap.keys())
        names = list(self.cmap.values())
        nameMap = ttFont.getReverseGlyphMap()
        try:
            gids = [nameMap[name] for name in names]
        except KeyError:
            nameMap = ttFont.getReverseGlyphMap(rebuild=True)
            try:
                gids = [nameMap[name] for name in names]
            except KeyError:
                gids = []
                for name in names:
                    try:
                        gid = nameMap[name]
                    except KeyError:
                        try:
                            if name[:3] == 'gid':
                                gid = int(name[3:])
                            else:
                                gid = ttFont.getGlyphID(name)
                        except:
                            raise KeyError(name)
                    gids.append(gid)
        cmap = {}
        for code, gid in zip(charCodes, gids):
            cmap[code] = gid
        charCodes.sort()
        index = 0
        startCharCode = charCodes[0]
        startGlyphID = cmap[startCharCode]
        lastGlyphID = startGlyphID - self._format_step
        lastCharCode = startCharCode - 1
        nGroups = 0
        dataList = []
        maxIndex = len(charCodes)
        for index in range(maxIndex):
            charCode = charCodes[index]
            glyphID = cmap[charCode]
            if not self._IsInSameRun(glyphID, lastGlyphID, charCode, lastCharCode):
                dataList.append(struct.pack('>LLL', startCharCode, lastCharCode, startGlyphID))
                startCharCode = charCode
                startGlyphID = glyphID
                nGroups = nGroups + 1
            lastGlyphID = glyphID
            lastCharCode = charCode
        dataList.append(struct.pack('>LLL', startCharCode, lastCharCode, startGlyphID))
        nGroups = nGroups + 1
        data = bytesjoin(dataList)
        lengthSubtable = len(data) + 16
        assert len(data) == nGroups * 12 == lengthSubtable - 16
        return struct.pack('>HHLLL', self.format, self.reserved, lengthSubtable, self.language, nGroups) + data

    def toXML(self, writer, ttFont):
        writer.begintag(self.__class__.__name__, [('platformID', self.platformID), ('platEncID', self.platEncID), ('format', self.format), ('reserved', self.reserved), ('length', self.length), ('language', self.language), ('nGroups', self.nGroups)])
        writer.newline()
        codes = sorted(self.cmap.items())
        self._writeCodes(codes, writer)
        writer.endtag(self.__class__.__name__)
        writer.newline()

    def fromXML(self, name, attrs, content, ttFont):
        self.format = safeEval(attrs['format'])
        self.reserved = safeEval(attrs['reserved'])
        self.length = safeEval(attrs['length'])
        self.language = safeEval(attrs['language'])
        self.nGroups = safeEval(attrs['nGroups'])
        if not hasattr(self, 'cmap'):
            self.cmap = {}
        cmap = self.cmap
        for element in content:
            if not isinstance(element, tuple):
                continue
            name, attrs, content = element
            if name != 'map':
                continue
            cmap[safeEval(attrs['code'])] = attrs['name']

class cmap_format_12(cmap_format_12_or_13):
    _format_step = 1

    def __init__(self, format=12):
        cmap_format_12_or_13.__init__(self, format)

    def _computeGIDs(self, startingGlyph, numberOfGlyphs):
        return list(range(startingGlyph, startingGlyph + numberOfGlyphs))

    def _IsInSameRun(self, glyphID, lastGlyphID, charCode, lastCharCode):
        return glyphID == 1 + lastGlyphID and charCode == 1 + lastCharCode

class cmap_format_13(cmap_format_12_or_13):
    _format_step = 0

    def __init__(self, format=13):
        cmap_format_12_or_13.__init__(self, format)

    def _computeGIDs(self, startingGlyph, numberOfGlyphs):
        return [startingGlyph] * numberOfGlyphs

    def _IsInSameRun(self, glyphID, lastGlyphID, charCode, lastCharCode):
        return glyphID == lastGlyphID and charCode == 1 + lastCharCode

def cvtToUVS(threeByteString):
    data = b'\x00' + threeByteString
    val, = struct.unpack('>L', data)
    return val

def cvtFromUVS(val):
    assert 0 <= val < 16777216
    fourByteString = struct.pack('>L', val)
    return fourByteString[1:]

class cmap_format_14(CmapSubtable):

    def decompileHeader(self, data, ttFont):
        format, length, numVarSelectorRecords = struct.unpack('>HLL', data[:10])
        self.data = data[10:]
        self.length = length
        self.numVarSelectorRecords = numVarSelectorRecords
        self.ttFont = ttFont
        self.language = 255

    def decompile(self, data, ttFont):
        if data is not None and ttFont is not None:
            self.decompileHeader(data, ttFont)
        else:
            assert data is None and ttFont is None, 'Need both data and ttFont arguments'
        data = self.data
        self.cmap = {}
        uvsDict = {}
        recOffset = 0
        for n in range(self.numVarSelectorRecords):
            uvs, defOVSOffset, nonDefUVSOffset = struct.unpack('>3sLL', data[recOffset:recOffset + 11])
            recOffset += 11
            varUVS = cvtToUVS(uvs)
            if defOVSOffset:
                startOffset = defOVSOffset - 10
                numValues, = struct.unpack('>L', data[startOffset:startOffset + 4])
                startOffset += 4
                for r in range(numValues):
                    uv, addtlCnt = struct.unpack('>3sB', data[startOffset:startOffset + 4])
                    startOffset += 4
                    firstBaseUV = cvtToUVS(uv)
                    cnt = addtlCnt + 1
                    baseUVList = list(range(firstBaseUV, firstBaseUV + cnt))
                    glyphList = [None] * cnt
                    localUVList = zip(baseUVList, glyphList)
                    try:
                        uvsDict[varUVS].extend(localUVList)
                    except KeyError:
                        uvsDict[varUVS] = list(localUVList)
            if nonDefUVSOffset:
                startOffset = nonDefUVSOffset - 10
                numRecs, = struct.unpack('>L', data[startOffset:startOffset + 4])
                startOffset += 4
                localUVList = []
                for r in range(numRecs):
                    uv, gid = struct.unpack('>3sH', data[startOffset:startOffset + 5])
                    startOffset += 5
                    uv = cvtToUVS(uv)
                    glyphName = self.ttFont.getGlyphName(gid)
                    localUVList.append((uv, glyphName))
                try:
                    uvsDict[varUVS].extend(localUVList)
                except KeyError:
                    uvsDict[varUVS] = localUVList
        self.uvsDict = uvsDict

    def toXML(self, writer, ttFont):
        writer.begintag(self.__class__.__name__, [('platformID', self.platformID), ('platEncID', self.platEncID)])
        writer.newline()
        uvsDict = self.uvsDict
        uvsList = sorted(uvsDict.keys())
        for uvs in uvsList:
            uvList = uvsDict[uvs]
            uvList.sort(key=lambda item: (item[1] is not None, item[0], item[1]))
            for uv, gname in uvList:
                attrs = [('uv', hex(uv)), ('uvs', hex(uvs))]
                if gname is not None:
                    attrs.append(('name', gname))
                writer.simpletag('map', attrs)
                writer.newline()
        writer.endtag(self.__class__.__name__)
        writer.newline()

    def fromXML(self, name, attrs, content, ttFont):
        self.language = 255
        if not hasattr(self, 'cmap'):
            self.cmap = {}
        if not hasattr(self, 'uvsDict'):
            self.uvsDict = {}
            uvsDict = self.uvsDict
        _hasGlyphNamedNone = None
        for element in content:
            if not isinstance(element, tuple):
                continue
            name, attrs, content = element
            if name != 'map':
                continue
            uvs = safeEval(attrs['uvs'])
            uv = safeEval(attrs['uv'])
            gname = attrs.get('name')
            if gname == 'None':
                if _hasGlyphNamedNone is None:
                    _hasGlyphNamedNone = 'None' in ttFont.getGlyphOrder()
                if not _hasGlyphNamedNone:
                    gname = None
            try:
                uvsDict[uvs].append((uv, gname))
            except KeyError:
                uvsDict[uvs] = [(uv, gname)]

    def compile(self, ttFont):
        if self.data:
            return struct.pack('>HLL', self.format, self.length, self.numVarSelectorRecords) + self.data
        uvsDict = self.uvsDict
        uvsList = sorted(uvsDict.keys())
        self.numVarSelectorRecords = len(uvsList)
        offset = 10 + self.numVarSelectorRecords * 11
        data = []
        varSelectorRecords = []
        for uvs in uvsList:
            entryList = uvsDict[uvs]
            defList = [entry for entry in entryList if entry[1] is None]
            if defList:
                defList = [entry[0] for entry in defList]
                defOVSOffset = offset
                defList.sort()
                lastUV = defList[0]
                cnt = -1
                defRecs = []
                for defEntry in defList:
                    cnt += 1
                    if lastUV + cnt != defEntry:
                        rec = struct.pack('>3sB', cvtFromUVS(lastUV), cnt - 1)
                        lastUV = defEntry
                        defRecs.append(rec)
                        cnt = 0
                rec = struct.pack('>3sB', cvtFromUVS(lastUV), cnt)
                defRecs.append(rec)
                numDefRecs = len(defRecs)
                data.append(struct.pack('>L', numDefRecs))
                data.extend(defRecs)
                offset += 4 + numDefRecs * 4
            else:
                defOVSOffset = 0
            ndefList = [entry for entry in entryList if entry[1] is not None]
            if ndefList:
                nonDefUVSOffset = offset
                ndefList.sort()
                numNonDefRecs = len(ndefList)
                data.append(struct.pack('>L', numNonDefRecs))
                offset += 4 + numNonDefRecs * 5
                for uv, gname in ndefList:
                    gid = ttFont.getGlyphID(gname)
                    ndrec = struct.pack('>3sH', cvtFromUVS(uv), gid)
                    data.append(ndrec)
            else:
                nonDefUVSOffset = 0
            vrec = struct.pack('>3sLL', cvtFromUVS(uvs), defOVSOffset, nonDefUVSOffset)
            varSelectorRecords.append(vrec)
        data = bytesjoin(varSelectorRecords) + bytesjoin(data)
        self.length = 10 + len(data)
        headerdata = struct.pack('>HLL', self.format, self.length, self.numVarSelectorRecords)
        return headerdata + data

class cmap_format_unknown(CmapSubtable):

    def toXML(self, writer, ttFont):
        cmapName = self.__class__.__name__[:12] + str(self.format)
        writer.begintag(cmapName, [('platformID', self.platformID), ('platEncID', self.platEncID)])
        writer.newline()
        writer.dumphex(self.data)
        writer.endtag(cmapName)
        writer.newline()

    def fromXML(self, name, attrs, content, ttFont):
        self.data = readHex(content)
        self.cmap = {}

    def decompileHeader(self, data, ttFont):
        self.language = 0
        self.data = data

    def decompile(self, data, ttFont):
        if data is not None and ttFont is not None:
            self.decompileHeader(data, ttFont)
        else:
            assert data is None and ttFont is None, 'Need both data and ttFont arguments'

    def compile(self, ttFont):
        if self.data:
            return self.data
        else:
            return None
cmap_classes = {0: cmap_format_0, 2: cmap_format_2, 4: cmap_format_4, 6: cmap_format_6, 12: cmap_format_12, 13: cmap_format_13, 14: cmap_format_14}
