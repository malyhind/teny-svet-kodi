# -*- coding: utf-8 -*-
from __future__ import print_function, division, absolute_import
from teny.vendor._text_compat import _frombytes, _tobytes
from teny.vendor.fontTools.misc.py23 import *
from teny.vendor.fontTools.misc import sstruct
from teny.vendor.fontTools.misc.textTools import safeEval, num2binary, binary2num
from teny.vendor.fontTools.ttLib.tables import DefaultTable
import logging
log = logging.getLogger(__name__)
panoseFormat = '\n\tbFamilyType:        B\n\tbSerifStyle:        B\n\tbWeight:            B\n\tbProportion:        B\n\tbContrast:          B\n\tbStrokeVariation:   B\n\tbArmStyle:          B\n\tbLetterForm:        B\n\tbMidline:           B\n\tbXHeight:           B\n'

class Panose(object):

    def toXML(self, writer, ttFont):
        formatstring, names, fixes = sstruct.getformat(panoseFormat)
        for name in names:
            writer.simpletag(name, value=getattr(self, name))
            writer.newline()

    def fromXML(self, name, attrs, content, ttFont):
        setattr(self, name, safeEval(attrs['value']))
OS2_format_0 = '\n\t>   # big endian\n\tversion:                H       # version\n\txAvgCharWidth:          h       # average character width\n\tusWeightClass:          H       # degree of thickness of strokes\n\tusWidthClass:           H       # aspect ratio\n\tfsType:                 H       # type flags\n\tySubscriptXSize:        h       # subscript horizontal font size\n\tySubscriptYSize:        h       # subscript vertical font size\n\tySubscriptXOffset:      h       # subscript x offset\n\tySubscriptYOffset:      h       # subscript y offset\n\tySuperscriptXSize:      h       # superscript horizontal font size\n\tySuperscriptYSize:      h       # superscript vertical font size\n\tySuperscriptXOffset:    h       # superscript x offset\n\tySuperscriptYOffset:    h       # superscript y offset\n\tyStrikeoutSize:         h       # strikeout size\n\tyStrikeoutPosition:     h       # strikeout position\n\tsFamilyClass:           h       # font family class and subclass\n\tpanose:                 10s     # panose classification number\n\tulUnicodeRange1:        L       # character range\n\tulUnicodeRange2:        L       # character range\n\tulUnicodeRange3:        L       # character range\n\tulUnicodeRange4:        L       # character range\n\tachVendID:              4s      # font vendor identification\n\tfsSelection:            H       # font selection flags\n\tusFirstCharIndex:       H       # first unicode character index\n\tusLastCharIndex:        H       # last unicode character index\n\tsTypoAscender:          h       # typographic ascender\n\tsTypoDescender:         h       # typographic descender\n\tsTypoLineGap:           h       # typographic line gap\n\tusWinAscent:            H       # Windows ascender\n\tusWinDescent:           H       # Windows descender\n'
OS2_format_1_addition = '\n\tulCodePageRange1:   L\n\tulCodePageRange2:   L\n'
OS2_format_2_addition = OS2_format_1_addition + '\n\tsxHeight:           h\n\tsCapHeight:         h\n\tusDefaultChar:      H\n\tusBreakChar:        H\n\tusMaxContext:       H\n'
OS2_format_5_addition = OS2_format_2_addition + '\n\tusLowerOpticalPointSize:    H\n\tusUpperOpticalPointSize:    H\n'
bigendian = '\t>\t# big endian\n'
OS2_format_1 = OS2_format_0 + OS2_format_1_addition
OS2_format_2 = OS2_format_0 + OS2_format_2_addition
OS2_format_5 = OS2_format_0 + OS2_format_5_addition
OS2_format_1_addition = bigendian + OS2_format_1_addition
OS2_format_2_addition = bigendian + OS2_format_2_addition
OS2_format_5_addition = bigendian + OS2_format_5_addition

class table_O_S_2f_2(DefaultTable.DefaultTable):
    """the OS/2 table"""
    dependencies = ['head']

    def decompile(self, data, ttFont):
        dummy, data = sstruct.unpack2(OS2_format_0, data, self)
        if self.version == 1:
            dummy, data = sstruct.unpack2(OS2_format_1_addition, data, self)
        elif self.version in (2, 3, 4):
            dummy, data = sstruct.unpack2(OS2_format_2_addition, data, self)
        elif self.version == 5:
            dummy, data = sstruct.unpack2(OS2_format_5_addition, data, self)
            self.usLowerOpticalPointSize /= 20
            self.usUpperOpticalPointSize /= 20
        elif self.version != 0:
            from teny.vendor.fontTools import ttLib
            raise ttLib.TTLibError('unknown format for OS/2 table: version %s' % self.version)
        if len(data):
            log.warning("too much 'OS/2' table data")
        self.panose = sstruct.unpack(panoseFormat, self.panose, Panose())

    def compile(self, ttFont):
        self.updateFirstAndLastCharIndex(ttFont)
        panose = self.panose
        head = ttFont['head']
        if self.fsSelection & 1 and (not head.macStyle & 1 << 1):
            log.warning('fsSelection bit 0 (italic) and head table macStyle bit 1 (italic) should match')
        if self.fsSelection & 1 << 5 and (not head.macStyle & 1):
            log.warning('fsSelection bit 5 (bold) and head table macStyle bit 0 (bold) should match')
        if self.fsSelection & 1 << 6 and self.fsSelection & 1 + (1 << 5):
            log.warning('fsSelection bit 6 (regular) is set, bits 0 (italic) and 5 (bold) must be clear')
        if self.version < 4 and self.fsSelection & 896:
            log.warning('fsSelection bits 7, 8 and 9 are only defined in OS/2 table version 4 and up: version %s', self.version)
        self.panose = sstruct.pack(panoseFormat, self.panose)
        if self.version == 0:
            data = sstruct.pack(OS2_format_0, self)
        elif self.version == 1:
            data = sstruct.pack(OS2_format_1, self)
        elif self.version in (2, 3, 4):
            data = sstruct.pack(OS2_format_2, self)
        elif self.version == 5:
            d = self.__dict__.copy()
            d['usLowerOpticalPointSize'] = round(self.usLowerOpticalPointSize * 20)
            d['usUpperOpticalPointSize'] = round(self.usUpperOpticalPointSize * 20)
            data = sstruct.pack(OS2_format_5, d)
        else:
            from teny.vendor.fontTools import ttLib
            raise ttLib.TTLibError('unknown format for OS/2 table: version %s' % self.version)
        self.panose = panose
        return data

    def toXML(self, writer, ttFont):
        writer.comment("The fields 'usFirstCharIndex' and 'usLastCharIndex'\nwill be recalculated by the compiler")
        writer.newline()
        if self.version == 1:
            format = OS2_format_1
        elif self.version in (2, 3, 4):
            format = OS2_format_2
        elif self.version == 5:
            format = OS2_format_5
        else:
            format = OS2_format_0
        formatstring, names, fixes = sstruct.getformat(format)
        for name in names:
            value = getattr(self, name)
            if name == 'panose':
                writer.begintag('panose')
                writer.newline()
                value.toXML(writer, ttFont)
                writer.endtag('panose')
            elif name in ('ulUnicodeRange1', 'ulUnicodeRange2', 'ulUnicodeRange3', 'ulUnicodeRange4', 'ulCodePageRange1', 'ulCodePageRange2'):
                writer.simpletag(name, value=num2binary(value))
            elif name in ('fsType', 'fsSelection'):
                writer.simpletag(name, value=num2binary(value, 16))
            elif name == 'achVendID':
                writer.simpletag(name, value=repr(value)[1:-1])
            else:
                writer.simpletag(name, value=value)
            writer.newline()

    def fromXML(self, name, attrs, content, ttFont):
        if name == 'panose':
            self.panose = panose = Panose()
            for element in content:
                if isinstance(element, tuple):
                    name, attrs, content = element
                    panose.fromXML(name, attrs, content, ttFont)
        elif name in ('ulUnicodeRange1', 'ulUnicodeRange2', 'ulUnicodeRange3', 'ulUnicodeRange4', 'ulCodePageRange1', 'ulCodePageRange2', 'fsType', 'fsSelection'):
            setattr(self, name, binary2num(attrs['value']))
        elif name == 'achVendID':
            setattr(self, name, safeEval("'''" + attrs['value'] + "'''"))
        else:
            setattr(self, name, safeEval(attrs['value']))

    def updateFirstAndLastCharIndex(self, ttFont):
        if 'cmap' not in ttFont:
            return
        codes = set()
        for table in getattr(ttFont['cmap'], 'tables', []):
            if table.isUnicode():
                codes.update(table.cmap.keys())
        if codes:
            minCode = min(codes)
            maxCode = max(codes)
            self.usFirstCharIndex = min(65535, minCode)
            self.usLastCharIndex = min(65535, maxCode)

    @property
    def usMaxContex(self):
        return self.usMaxContext

    @usMaxContex.setter
    def usMaxContex(self, value):
        self.usMaxContext = value

    @property
    def fsFirstCharIndex(self):
        return self.usFirstCharIndex

    @fsFirstCharIndex.setter
    def fsFirstCharIndex(self, value):
        self.usFirstCharIndex = value

    @property
    def fsLastCharIndex(self):
        return self.usLastCharIndex

    @fsLastCharIndex.setter
    def fsLastCharIndex(self, value):
        self.usLastCharIndex = value

    def getUnicodeRanges(self):
        """ Return the set of 'ulUnicodeRange*' bits currently enabled. """
        bits = set()
        ul1, ul2 = (self.ulUnicodeRange1, self.ulUnicodeRange2)
        ul3, ul4 = (self.ulUnicodeRange3, self.ulUnicodeRange4)
        for i in range(32):
            if ul1 & 1 << i:
                bits.add(i)
            if ul2 & 1 << i:
                bits.add(i + 32)
            if ul3 & 1 << i:
                bits.add(i + 64)
            if ul4 & 1 << i:
                bits.add(i + 96)
        return bits

    def setUnicodeRanges(self, bits):
        """ Set the 'ulUnicodeRange*' fields to the specified 'bits'. """
        ul1, ul2, ul3, ul4 = (0, 0, 0, 0)
        for bit in bits:
            if 0 <= bit < 32:
                ul1 |= 1 << bit
            elif 32 <= bit < 64:
                ul2 |= 1 << bit - 32
            elif 64 <= bit < 96:
                ul3 |= 1 << bit - 64
            elif 96 <= bit < 123:
                ul4 |= 1 << bit - 96
            else:
                raise ValueError('expected 0 <= int <= 122, found: %r' % bit)
        self.ulUnicodeRange1, self.ulUnicodeRange2 = (ul1, ul2)
        self.ulUnicodeRange3, self.ulUnicodeRange4 = (ul3, ul4)

    def recalcUnicodeRanges(self, ttFont, pruneOnly=False):
        """ Intersect the codepoints in the font's Unicode cmap subtables with
		the Unicode block ranges defined in the OpenType specification (v1.7),
		and set the respective 'ulUnicodeRange*' bits if there is at least ONE
		intersection.
		If 'pruneOnly' is True, only clear unused bits with NO intersection.
		"""
        unicodes = set()
        for table in ttFont['cmap'].tables:
            if table.isUnicode():
                unicodes.update(table.cmap.keys())
        if pruneOnly:
            empty = intersectUnicodeRanges(unicodes, inverse=True)
            bits = self.getUnicodeRanges() - empty
        else:
            bits = intersectUnicodeRanges(unicodes)
        self.setUnicodeRanges(bits)
        return bits
OS2_UNICODE_RANGES = ((('Basic Latin', (0, 127)),), (('Latin-1 Supplement', (128, 255)),), (('Latin Extended-A', (256, 383)),), (('Latin Extended-B', (384, 591)),), (('IPA Extensions', (592, 687)), ('Phonetic Extensions', (7424, 7551)), ('Phonetic Extensions Supplement', (7552, 7615))), (('Spacing Modifier Letters', (688, 767)), ('Modifier Tone Letters', (42752, 42783))), (('Combining Diacritical Marks', (768, 879)), ('Combining Diacritical Marks Supplement', (7616, 7679))), (('Greek and Coptic', (880, 1023)),), (('Coptic', (11392, 11519)),), (('Cyrillic', (1024, 1279)), ('Cyrillic Supplement', (1280, 1327)), ('Cyrillic Extended-A', (11744, 11775)), ('Cyrillic Extended-B', (42560, 42655))), (('Armenian', (1328, 1423)),), (('Hebrew', (1424, 1535)),), (('Vai', (42240, 42559)),), (('Arabic', (1536, 1791)), ('Arabic Supplement', (1872, 1919))), (('NKo', (1984, 2047)),), (('Devanagari', (2304, 2431)),), (('Bengali', (2432, 2559)),), (('Gurmukhi', (2560, 2687)),), (('Gujarati', (2688, 2815)),), (('Oriya', (2816, 2943)),), (('Tamil', (2944, 3071)),), (('Telugu', (3072, 3199)),), (('Kannada', (3200, 3327)),), (('Malayalam', (3328, 3455)),), (('Thai', (3584, 3711)),), (('Lao', (3712, 3839)),), (('Georgian', (4256, 4351)), ('Georgian Supplement', (11520, 11567))), (('Balinese', (6912, 7039)),), (('Hangul Jamo', (4352, 4607)),), (('Latin Extended Additional', (7680, 7935)), ('Latin Extended-C', (11360, 11391)), ('Latin Extended-D', (42784, 43007))), (('Greek Extended', (7936, 8191)),), (('General Punctuation', (8192, 8303)), ('Supplemental Punctuation', (11776, 11903))), (('Superscripts And Subscripts', (8304, 8351)),), (('Currency Symbols', (8352, 8399)),), (('Combining Diacritical Marks For Symbols', (8400, 8447)),), (('Letterlike Symbols', (8448, 8527)),), (('Number Forms', (8528, 8591)),), (('Arrows', (8592, 8703)), ('Supplemental Arrows-A', (10224, 10239)), ('Supplemental Arrows-B', (10496, 10623)), ('Miscellaneous Symbols and Arrows', (11008, 11263))), (('Mathematical Operators', (8704, 8959)), ('Supplemental Mathematical Operators', (10752, 11007)), ('Miscellaneous Mathematical Symbols-A', (10176, 10223)), ('Miscellaneous Mathematical Symbols-B', (10624, 10751))), (('Miscellaneous Technical', (8960, 9215)),), (('Control Pictures', (9216, 9279)),), (('Optical Character Recognition', (9280, 9311)),), (('Enclosed Alphanumerics', (9312, 9471)),), (('Box Drawing', (9472, 9599)),), (('Block Elements', (9600, 9631)),), (('Geometric Shapes', (9632, 9727)),), (('Miscellaneous Symbols', (9728, 9983)),), (('Dingbats', (9984, 10175)),), (('CJK Symbols And Punctuation', (12288, 12351)),), (('Hiragana', (12352, 12447)),), (('Katakana', (12448, 12543)), ('Katakana Phonetic Extensions', (12784, 12799))), (('Bopomofo', (12544, 12591)), ('Bopomofo Extended', (12704, 12735))), (('Hangul Compatibility Jamo', (12592, 12687)),), (('Phags-pa', (43072, 43135)),), (('Enclosed CJK Letters And Months', (12800, 13055)),), (('CJK Compatibility', (13056, 13311)),), (('Hangul Syllables', (44032, 55215)),), (('Non-Plane 0 *', (55296, 57343)),), (('Phoenician', (67840, 67871)),), (('CJK Unified Ideographs', (19968, 40959)), ('CJK Radicals Supplement', (11904, 12031)), ('Kangxi Radicals', (12032, 12255)), ('Ideographic Description Characters', (12272, 12287)), ('CJK Unified Ideographs Extension A', (13312, 19903)), ('CJK Unified Ideographs Extension B', (131072, 173791)), ('Kanbun', (12688, 12703))), (('Private Use Area (plane 0)', (57344, 63743)),), (('CJK Strokes', (12736, 12783)), ('CJK Compatibility Ideographs', (63744, 64255)), ('CJK Compatibility Ideographs Supplement', (194560, 195103))), (('Alphabetic Presentation Forms', (64256, 64335)),), (('Arabic Presentation Forms-A', (64336, 65023)),), (('Combining Half Marks', (65056, 65071)),), (('Vertical Forms', (65040, 65055)), ('CJK Compatibility Forms', (65072, 65103))), (('Small Form Variants', (65104, 65135)),), (('Arabic Presentation Forms-B', (65136, 65279)),), (('Halfwidth And Fullwidth Forms', (65280, 65519)),), (('Specials', (65520, 65535)),), (('Tibetan', (3840, 4095)),), (('Syriac', (1792, 1871)),), (('Thaana', (1920, 1983)),), (('Sinhala', (3456, 3583)),), (('Myanmar', (4096, 4255)),), (('Ethiopic', (4608, 4991)), ('Ethiopic Supplement', (4992, 5023)), ('Ethiopic Extended', (11648, 11743))), (('Cherokee', (5024, 5119)),), (('Unified Canadian Aboriginal Syllabics', (5120, 5759)),), (('Ogham', (5760, 5791)),), (('Runic', (5792, 5887)),), (('Khmer', (6016, 6143)), ('Khmer Symbols', (6624, 6655))), (('Mongolian', (6144, 6319)),), (('Braille Patterns', (10240, 10495)),), (('Yi Syllables', (40960, 42127)), ('Yi Radicals', (42128, 42191))), (('Tagalog', (5888, 5919)), ('Hanunoo', (5920, 5951)), ('Buhid', (5952, 5983)), ('Tagbanwa', (5984, 6015))), (('Old Italic', (66304, 66351)),), (('Gothic', (66352, 66383)),), (('Deseret', (66560, 66639)),), (('Byzantine Musical Symbols', (118784, 119039)), ('Musical Symbols', (119040, 119295)), ('Ancient Greek Musical Notation', (119296, 119375))), (('Mathematical Alphanumeric Symbols', (119808, 120831)),), (('Private Use (plane 15)', (983040, 1048573)), ('Private Use (plane 16)', (1048576, 1114109))), (('Variation Selectors', (65024, 65039)), ('Variation Selectors Supplement', (917760, 917999))), (('Tags', (917504, 917631)),), (('Limbu', (6400, 6479)),), (('Tai Le', (6480, 6527)),), (('New Tai Lue', (6528, 6623)),), (('Buginese', (6656, 6687)),), (('Glagolitic', (11264, 11359)),), (('Tifinagh', (11568, 11647)),), (('Yijing Hexagram Symbols', (19904, 19967)),), (('Syloti Nagri', (43008, 43055)),), (('Linear B Syllabary', (65536, 65663)), ('Linear B Ideograms', (65664, 65791)), ('Aegean Numbers', (65792, 65855))), (('Ancient Greek Numbers', (65856, 65935)),), (('Ugaritic', (66432, 66463)),), (('Old Persian', (66464, 66527)),), (('Shavian', (66640, 66687)),), (('Osmanya', (66688, 66735)),), (('Cypriot Syllabary', (67584, 67647)),), (('Kharoshthi', (68096, 68191)),), (('Tai Xuan Jing Symbols', (119552, 119647)),), (('Cuneiform', (73728, 74751)), ('Cuneiform Numbers and Punctuation', (74752, 74879))), (('Counting Rod Numerals', (119648, 119679)),), (('Sundanese', (7040, 7103)),), (('Lepcha', (7168, 7247)),), (('Ol Chiki', (7248, 7295)),), (('Saurashtra', (43136, 43231)),), (('Kayah Li', (43264, 43311)),), (('Rejang', (43312, 43359)),), (('Cham', (43520, 43615)),), (('Ancient Symbols', (65936, 65999)),), (('Phaistos Disc', (66000, 66047)),), (('Carian', (66208, 66271)), ('Lycian', (66176, 66207)), ('Lydian', (67872, 67903))), (('Domino Tiles', (127024, 127135)), ('Mahjong Tiles', (126976, 127023))))
_unicodeRangeSets = []

def _getUnicodeRangeSets():
    if not _unicodeRangeSets:
        for bit, blocks in enumerate(OS2_UNICODE_RANGES):
            rangeset = set()
            for _, (start, stop) in blocks:
                rangeset.update(set(range(start, stop + 1)))
            if bit == 57:
                rangeset.update(set(range(65536, 1114112)))
            _unicodeRangeSets.append(rangeset)
    return _unicodeRangeSets

def intersectUnicodeRanges(unicodes, inverse=False):
    """ Intersect a sequence of (int) Unicode codepoints with the Unicode block
	ranges defined in the OpenType specification v1.7, and return the set of
	'ulUnicodeRanges' bits for which there is at least ONE intersection.
	If 'inverse' is True, return the the bits for which there is NO intersection.

	>>> intersectUnicodeRanges([0x0410]) == {9}
	True
	>>> intersectUnicodeRanges([0x0410, 0x1F000]) == {9, 57, 122}
	True
	>>> intersectUnicodeRanges([0x0410, 0x1F000], inverse=True) == (
	...     set(range(123)) - {9, 57, 122})
	True
	"""
    unicodes = set(unicodes)
    uniranges = _getUnicodeRangeSets()
    bits = set([bit for bit, unirange in enumerate(uniranges) if not unirange.isdisjoint(unicodes) ^ inverse])
    return bits
if __name__ == '__main__':
    import doctest, sys
    sys.exit(doctest.testmod().failed)
