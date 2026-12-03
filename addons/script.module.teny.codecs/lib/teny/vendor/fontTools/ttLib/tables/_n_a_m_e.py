# -*- coding: utf-8 -*-
from __future__ import print_function, division, absolute_import
from __future__ import unicode_literals
from teny.vendor._text_compat import _frombytes, _tobytes
from teny.vendor.fontTools.misc.py23 import *
from teny.vendor.fontTools.misc import sstruct
from teny.vendor.fontTools.misc.textTools import safeEval
from teny.vendor.fontTools.misc.encodingTools import getEncoding
from teny.vendor.fontTools.ttLib import newTable
from . import DefaultTable
import struct
import logging
log = logging.getLogger(__name__)
nameRecordFormat = '\n\t\t>\t# big endian\n\t\tplatformID:\tH\n\t\tplatEncID:\tH\n\t\tlangID:\t\tH\n\t\tnameID:\t\tH\n\t\tlength:\t\tH\n\t\toffset:\t\tH\n'
nameRecordSize = sstruct.calcsize(nameRecordFormat)

class table__n_a_m_e(DefaultTable.DefaultTable):
    dependencies = ['ltag']

    def decompile(self, data, ttFont):
        format, n, stringOffset = struct.unpack(b'>HHH', data[:6])
        expectedStringOffset = 6 + n * nameRecordSize
        if stringOffset != expectedStringOffset:
            log.error("'name' table stringOffset incorrect. Expected: %s; Actual: %s", expectedStringOffset, stringOffset)
        stringData = data[stringOffset:]
        data = data[6:]
        self.names = []
        for i in range(n):
            if len(data) < 12:
                log.error('skipping malformed name record #%d', i)
                continue
            name, data = sstruct.unpack2(nameRecordFormat, data, NameRecord())
            name.string = stringData[name.offset:name.offset + name.length]
            if name.offset + name.length > len(stringData):
                log.error('skipping malformed name record #%d', i)
                continue
            assert len(name.string) == name.length
            del name.offset, name.length
            self.names.append(name)

    def compile(self, ttFont):
        if not hasattr(self, 'names'):
            self.names = []
        names = self.names
        names.sort()
        stringData = b''
        format = 0
        n = len(names)
        stringOffset = 6 + n * sstruct.calcsize(nameRecordFormat)
        data = struct.pack(b'>HHH', format, n, stringOffset)
        lastoffset = 0
        done = {}
        for name in names:
            string = name.toBytes()
            if string in done:
                name.offset, name.length = done[string]
            else:
                name.offset, name.length = done[string] = (len(stringData), len(string))
                stringData = bytesjoin([stringData, string])
            data = data + sstruct.pack(nameRecordFormat, name)
        return data + stringData

    def toXML(self, writer, ttFont):
        for name in self.names:
            name.toXML(writer, ttFont)

    def fromXML(self, name, attrs, content, ttFont):
        if name != 'namerecord':
            return
        if not hasattr(self, 'names'):
            self.names = []
        name = NameRecord()
        self.names.append(name)
        name.fromXML(name, attrs, content, ttFont)

    def getName(self, nameID, platformID, platEncID, langID=None):
        for namerecord in self.names:
            if namerecord.nameID == nameID and namerecord.platformID == platformID and (namerecord.platEncID == platEncID):
                if langID is None or namerecord.langID == langID:
                    return namerecord
        return None

    def getDebugName(self, nameID):
        englishName = someName = None
        for name in self.names:
            if name.nameID != nameID:
                continue
            try:
                unistr = name.toUnicode()
            except UnicodeDecodeError:
                continue
            someName = unistr
            if (name.platformID, name.langID) in ((1, 0), (3, 1033)):
                englishName = unistr
                break
        if englishName:
            return englishName
        elif someName:
            return someName
        else:
            return None

    def setName(self, string, nameID, platformID, platEncID, langID):
        """ Set the 'string' for the name record identified by 'nameID', 'platformID',
		'platEncID' and 'langID'. If a record with that nameID doesn't exist, create it
		and append to the name table.

		'string' can be of type `str` (`unicode` in PY2) or `bytes`. In the latter case,
		it is assumed to be already encoded with the correct plaform-specific encoding
		identified by the (platformID, platEncID, langID) triplet. A warning is issued
		to prevent unexpected results.
		"""
        if not hasattr(self, 'names'):
            self.names = []
        if not isinstance(string, unicode):
            if isinstance(string, bytes):
                log.warning("name string is bytes, ensure it's correctly encoded: %r", string)
            else:
                raise TypeError('expected unicode or bytes, found %s: %r' % (type(string).__name__, string))
        namerecord = self.getName(nameID, platformID, platEncID, langID)
        if namerecord:
            namerecord.string = string
        else:
            self.names.append(makeName(string, nameID, platformID, platEncID, langID))

    def _findUnusedNameID(self, minNameID=256):
        """Finds an unused name id.

		The nameID is assigned in the range between 'minNameID' and 32767 (inclusive),
		following the last nameID in the name table.
		"""
        names = getattr(self, 'names', [])
        nameID = 1 + max([n.nameID for n in names] + [minNameID - 1])
        if nameID > 32767:
            raise ValueError('nameID must be less than 32768')
        return nameID

    def addMultilingualName(self, names, ttFont=None, nameID=None, windows=True, mac=True):
        """Add a multilingual name, returning its name ID

		'names' is a dictionary with the name in multiple languages,
		such as {'en': 'Pale', 'de': 'Blaß', 'de-CH': 'Blass'}.
		The keys can be arbitrary IETF BCP 47 language codes;
		the values are Unicode strings.

		'ttFont' is the TTFont to which the names are added, or None.
		If present, the font's 'ltag' table can get populated
		to store exotic language codes, which allows encoding
		names that otherwise cannot get encoded at all.

		'nameID' is the name ID to be used, or None to let the library
		pick an unused name ID.

		If 'windows' is True, a platformID=3 name record will be added.
		If 'mac' is True, a platformID=1 name record will be added.
		"""
        if not hasattr(self, 'names'):
            self.names = []
        if nameID is None:
            nameID = self._findUnusedNameID()
        for lang, name in sorted(names.items()):
            if windows:
                windowsName = _makeWindowsName(name, nameID, lang)
                if windowsName is not None:
                    self.names.append(windowsName)
                else:
                    mac = True
            if mac:
                macName = _makeMacName(name, nameID, lang, ttFont)
                if macName is not None:
                    self.names.append(macName)
        return nameID

    def addName(self, string, platforms=((1, 0, 0), (3, 1, 1033)), minNameID=255):
        """ Add a new name record containing 'string' for each (platformID, platEncID,
		langID) tuple specified in the 'platforms' list.

		The nameID is assigned in the range between 'minNameID'+1 and 32767 (inclusive),
		following the last nameID in the name table.
		If no 'platforms' are specified, two English name records are added, one for the
		Macintosh (platformID=0), and one for the Windows platform (3).

		The 'string' must be a Unicode string, so it can be encoded with different,
		platform-specific encodings.

		Return the new nameID.
		"""
        assert len(platforms) > 0, "'platforms' must contain at least one (platformID, platEncID, langID) tuple"
        if not hasattr(self, 'names'):
            self.names = []
        if not isinstance(string, unicode):
            raise TypeError('expected %s, found %s: %r' % (unicode.__name__, type(string).__name__, string))
        nameID = self._findUnusedNameID(minNameID + 1)
        for platformID, platEncID, langID in platforms:
            self.names.append(makeName(string, nameID, platformID, platEncID, langID))
        return nameID

def makeName(string, nameID, platformID, platEncID, langID):
    name = NameRecord()
    name.string, name.nameID, name.platformID, name.platEncID, name.langID = (string, nameID, platformID, platEncID, langID)
    return name

def _makeWindowsName(name, nameID, language):
    """Create a NameRecord for the Microsoft Windows platform

	'language' is an arbitrary IETF BCP 47 language identifier such
	as 'en', 'de-CH', 'de-AT-1901', or 'fa-Latn'. If Microsoft Windows
	does not support the desired language, the result will be None.
	Future versions of fonttools might return a NameRecord for the
	OpenType 'name' table format 1, but this is not implemented yet.
	"""
    langID = _WINDOWS_LANGUAGE_CODES.get(language.lower())
    if langID is not None:
        return makeName(name, nameID, 3, 1, langID)
    else:
        log.warning('cannot add Windows name in language %s because fonttools does not yet support name table format 1' % language)
        return None

def _makeMacName(name, nameID, language, font=None):
    """Create a NameRecord for Apple platforms

	'language' is an arbitrary IETF BCP 47 language identifier such
	as 'en', 'de-CH', 'de-AT-1901', or 'fa-Latn'. When possible, we
	create a Macintosh NameRecord that is understood by old applications
	(platform ID 1 and an old-style Macintosh language enum). If this
	is not possible, we create a Unicode NameRecord (platform ID 0)
	whose language points to the font’s 'ltag' table. The latter
	can encode any string in any language, but legacy applications
	might not recognize the format (in which case they will ignore
	those names).

	'font' should be the TTFont for which you want to create a name.
	If 'font' is None, we only return NameRecords for legacy Macintosh;
	in that case, the result will be None for names that need to
	be encoded with an 'ltag' table.

	See the section “The language identifier” in Apple’s specification:
	https://developer.apple.com/fonts/TrueType-Reference-Manual/RM06/Chap6name.html
	"""
    macLang = _MAC_LANGUAGE_CODES.get(language.lower())
    macScript = _MAC_LANGUAGE_TO_SCRIPT.get(macLang)
    if macLang is not None and macScript is not None:
        encoding = getEncoding(1, macScript, macLang, default='ascii')
        try:
            _ = tobytes(name, encoding, errors='strict')
            return makeName(name, nameID, 1, macScript, macLang)
        except UnicodeEncodeError:
            pass
    if font is not None:
        ltag = font.tables.get('ltag')
        if ltag is None:
            ltag = font['ltag'] = newTable('ltag')
        return makeName(name, nameID, 0, 4, ltag.addTag(language))
    else:
        log.warning("cannot store language %s into 'ltag' table without having access to the TTFont object" % language)
        return None

class NameRecord(object):

    def getEncoding(self, default='ascii'):
        """Returns the Python encoding name for this name entry based on its platformID,
		platEncID, and langID.  If encoding for these values is not known, by default
		'ascii' is returned.  That can be overriden by passing a value to the default
		argument.
		"""
        return getEncoding(self.platformID, self.platEncID, self.langID, default)

    def encodingIsUnicodeCompatible(self):
        return self.getEncoding(None) in ['utf_16_be', 'ucs2be', 'ascii', 'latin1']

    def __str__(self):
        return self.toStr(errors='backslashreplace')

    def isUnicode(self):
        return self.platformID == 0 or (self.platformID == 3 and self.platEncID in [0, 1, 10])

    def toUnicode(self, errors='strict'):
        """
		If self.string is a Unicode string, return it; otherwise try decoding the
		bytes in self.string to a Unicode string using the encoding of this
		entry as returned by self.getEncoding(); Note that  self.getEncoding()
		returns 'ascii' if the encoding is unknown to the library.

		Certain heuristics are performed to recover data from bytes that are
		ill-formed in the chosen encoding, or that otherwise look misencoded
		(mostly around bad UTF-16BE encoded bytes, or bytes that look like UTF-16BE
		but marked otherwise).  If the bytes are ill-formed and the heuristics fail,
		the error is handled according to the errors parameter to this function, which is
		passed to the underlying decode() function; by default it throws a
		UnicodeDecodeError exception.

		Note: The mentioned heuristics mean that roundtripping a font to XML and back
		to binary might recover some misencoded data whereas just loading the font
		and saving it back will not change them.
		"""

        def isascii(b):
            return b >= 32 and b <= 126 or b in [9, 10, 13]
        encoding = self.getEncoding()
        string = self.string
        if encoding == 'utf_16_be' and len(string) % 2 == 1:
            if byteord(string[-1]) == 0:
                string = string[:-1]
            elif all((byteord(b) == 0 if i % 2 else isascii(byteord(b)) for i, b in enumerate(string))):
                string = b'\x00' + string
            elif byteord(string[0]) == 0 and all((isascii(byteord(b)) for b in string[1:])):
                string = bytesjoin((b'\x00' + bytechr(byteord(b)) for b in string[1:]))
        string = tounicode(string, encoding=encoding, errors=errors)
        if all((ord(c) == 0 if i % 2 == 0 else isascii(ord(c)) for i, c in enumerate(string))):
            string = ''.join((c for c in string[1::2]))
        return string

    def toBytes(self, errors='strict'):
        """ If self.string is a bytes object, return it; otherwise try encoding
		the Unicode string in self.string to bytes using the encoding of this
		entry as returned by self.getEncoding(); Note that self.getEncoding()
		returns 'ascii' if the encoding is unknown to the library.

		If the Unicode string cannot be encoded to bytes in the chosen encoding,
		the error is handled according to the errors parameter to this function,
		which is passed to the underlying encode() function; by default it throws a
		UnicodeEncodeError exception.
		"""
        return tobytes(self.string, encoding=self.getEncoding(), errors=errors)

    def toStr(self, errors='strict'):
        if str == bytes:
            return self.toBytes(errors)
        else:
            return self.toUnicode(errors)

    def toXML(self, writer, ttFont):
        try:
            unistr = self.toUnicode()
        except UnicodeDecodeError:
            unistr = None
        attrs = [('nameID', self.nameID), ('platformID', self.platformID), ('platEncID', self.platEncID), ('langID', hex(self.langID))]
        if unistr is None or not self.encodingIsUnicodeCompatible():
            attrs.append(('unicode', unistr is not None))
        writer.begintag('namerecord', attrs)
        writer.newline()
        if unistr is not None:
            writer.write(unistr)
        else:
            writer.write8bit(self.string)
        writer.newline()
        writer.endtag('namerecord')
        writer.newline()

    def fromXML(self, name, attrs, content, ttFont):
        self.nameID = safeEval(attrs['nameID'])
        self.platformID = safeEval(attrs['platformID'])
        self.platEncID = safeEval(attrs['platEncID'])
        self.langID = safeEval(attrs['langID'])
        s = strjoin(content).strip()
        encoding = self.getEncoding()
        if self.encodingIsUnicodeCompatible() or safeEval(attrs.get('unicode', 'False')):
            self.string = s.encode(encoding)
        else:
            self.string = s.encode('latin1')

    def __lt__(self, other):
        if type(self) != type(other):
            return NotImplemented
        selfTuple = (getattr(self, 'platformID', None), getattr(self, 'platEncID', None), getattr(self, 'langID', None), getattr(self, 'nameID', None), getattr(self, 'string', None))
        otherTuple = (getattr(other, 'platformID', None), getattr(other, 'platEncID', None), getattr(other, 'langID', None), getattr(other, 'nameID', None), getattr(other, 'string', None))
        return selfTuple < otherTuple

    def __repr__(self):
        return '<NameRecord NameID=%d; PlatformID=%d; LanguageID=%d>' % (self.nameID, self.platformID, self.langID)
_WINDOWS_LANGUAGES = {1078: 'af', 1052: 'sq', 1156: 'gsw', 1118: 'am', 5121: 'ar-DZ', 15361: 'ar-BH', 3073: 'ar', 2049: 'ar-IQ', 11265: 'ar-JO', 13313: 'ar-KW', 12289: 'ar-LB', 4097: 'ar-LY', 6145: 'ary', 8193: 'ar-OM', 16385: 'ar-QA', 1025: 'ar-SA', 10241: 'ar-SY', 7169: 'aeb', 14337: 'ar-AE', 9217: 'ar-YE', 1067: 'hy', 1101: 'as', 2092: 'az-Cyrl', 1068: 'az', 1133: 'ba', 1069: 'eu', 1059: 'be', 2117: 'bn', 1093: 'bn-IN', 8218: 'bs-Cyrl', 5146: 'bs', 1150: 'br', 1026: 'bg', 1027: 'ca', 3076: 'zh-HK', 5124: 'zh-MO', 2052: 'zh', 4100: 'zh-SG', 1028: 'zh-TW', 1155: 'co', 1050: 'hr', 4122: 'hr-BA', 1029: 'cs', 1030: 'da', 1164: 'prs', 1125: 'dv', 2067: 'nl-BE', 1043: 'nl', 3081: 'en-AU', 10249: 'en-BZ', 4105: 'en-CA', 9225: 'en-029', 16393: 'en-IN', 6153: 'en-IE', 8201: 'en-JM', 17417: 'en-MY', 5129: 'en-NZ', 13321: 'en-PH', 18441: 'en-SG', 7177: 'en-ZA', 11273: 'en-TT', 2057: 'en-GB', 1033: 'en', 12297: 'en-ZW', 1061: 'et', 1080: 'fo', 1124: 'fil', 1035: 'fi', 2060: 'fr-BE', 3084: 'fr-CA', 1036: 'fr', 5132: 'fr-LU', 6156: 'fr-MC', 4108: 'fr-CH', 1122: 'fy', 1110: 'gl', 1079: 'ka', 3079: 'de-AT', 1031: 'de', 5127: 'de-LI', 4103: 'de-LU', 2055: 'de-CH', 1032: 'el', 1135: 'kl', 1095: 'gu', 1128: 'ha', 1037: 'he', 1081: 'hi', 1038: 'hu', 1039: 'is', 1136: 'ig', 1057: 'id', 1117: 'iu', 2141: 'iu-Latn', 2108: 'ga', 1076: 'xh', 1077: 'zu', 1040: 'it', 2064: 'it-CH', 1041: 'ja', 1099: 'kn', 1087: 'kk', 1107: 'km', 1158: 'quc', 1159: 'rw', 1089: 'sw', 1111: 'kok', 1042: 'ko', 1088: 'ky', 1108: 'lo', 1062: 'lv', 1063: 'lt', 2094: 'dsb', 1134: 'lb', 1071: 'mk', 2110: 'ms-BN', 1086: 'ms', 1100: 'ml', 1082: 'mt', 1153: 'mi', 1146: 'arn', 1102: 'mr', 1148: 'moh', 1104: 'mn', 2128: 'mn-CN', 1121: 'ne', 1044: 'nb', 2068: 'nn', 1154: 'oc', 1096: 'or', 1123: 'ps', 1045: 'pl', 1046: 'pt', 2070: 'pt-PT', 1094: 'pa', 1131: 'qu-BO', 2155: 'qu-EC', 3179: 'qu', 1048: 'ro', 1047: 'rm', 1049: 'ru', 9275: 'smn', 4155: 'smj-NO', 5179: 'smj', 3131: 'se-FI', 1083: 'se', 2107: 'se-SE', 8251: 'sms', 6203: 'sma-NO', 7227: 'sms', 1103: 'sa', 7194: 'sr-Cyrl-BA', 3098: 'sr', 6170: 'sr-Latn-BA', 2074: 'sr-Latn', 1132: 'nso', 1074: 'tn', 1115: 'si', 1051: 'sk', 1060: 'sl', 11274: 'es-AR', 16394: 'es-BO', 13322: 'es-CL', 9226: 'es-CO', 5130: 'es-CR', 7178: 'es-DO', 12298: 'es-EC', 17418: 'es-SV', 4106: 'es-GT', 18442: 'es-HN', 2058: 'es-MX', 19466: 'es-NI', 6154: 'es-PA', 15370: 'es-PY', 10250: 'es-PE', 20490: 'es-PR', 3082: 'es', 1034: 'es', 21514: 'es-US', 14346: 'es-UY', 8202: 'es-VE', 2077: 'sv-FI', 1053: 'sv', 1114: 'syr', 1064: 'tg', 2143: 'tzm', 1097: 'ta', 1092: 'tt', 1098: 'te', 1054: 'th', 1105: 'bo', 1055: 'tr', 1090: 'tk', 1152: 'ug', 1058: 'uk', 1070: 'hsb', 1056: 'ur', 2115: 'uz-Cyrl', 1091: 'uz', 1066: 'vi', 1106: 'cy', 1160: 'wo', 1157: 'sah', 1144: 'ii', 1130: 'yo'}
_MAC_LANGUAGES = {0: 'en', 1: 'fr', 2: 'de', 3: 'it', 4: 'nl', 5: 'sv', 6: 'es', 7: 'da', 8: 'pt', 9: 'no', 10: 'he', 11: 'ja', 12: 'ar', 13: 'fi', 14: 'el', 15: 'is', 16: 'mt', 17: 'tr', 18: 'hr', 19: 'zh-Hant', 20: 'ur', 21: 'hi', 22: 'th', 23: 'ko', 24: 'lt', 25: 'pl', 26: 'hu', 27: 'es', 28: 'lv', 29: 'se', 30: 'fo', 31: 'fa', 32: 'ru', 33: 'zh', 34: 'nl-BE', 35: 'ga', 36: 'sq', 37: 'ro', 38: 'cz', 39: 'sk', 40: 'sl', 41: 'yi', 42: 'sr', 43: 'mk', 44: 'bg', 45: 'uk', 46: 'be', 47: 'uz', 48: 'kk', 49: 'az-Cyrl', 50: 'az-Arab', 51: 'hy', 52: 'ka', 53: 'mo', 54: 'ky', 55: 'tg', 56: 'tk', 57: 'mn-CN', 58: 'mn', 59: 'ps', 60: 'ks', 61: 'ku', 62: 'sd', 63: 'bo', 64: 'ne', 65: 'sa', 66: 'mr', 67: 'bn', 68: 'as', 69: 'gu', 70: 'pa', 71: 'or', 72: 'ml', 73: 'kn', 74: 'ta', 75: 'te', 76: 'si', 77: 'my', 78: 'km', 79: 'lo', 80: 'vi', 81: 'id', 82: 'tl', 83: 'ms', 84: 'ms-Arab', 85: 'am', 86: 'ti', 87: 'om', 88: 'so', 89: 'sw', 90: 'rw', 91: 'rn', 92: 'ny', 93: 'mg', 94: 'eo', 128: 'cy', 129: 'eu', 130: 'ca', 131: 'la', 132: 'qu', 133: 'gn', 134: 'ay', 135: 'tt', 136: 'ug', 137: 'dz', 138: 'jv', 139: 'su', 140: 'gl', 141: 'af', 142: 'br', 143: 'iu', 144: 'gd', 145: 'gv', 146: 'ga', 147: 'to', 148: 'el-polyton', 149: 'kl', 150: 'az', 151: 'nn'}
_WINDOWS_LANGUAGE_CODES = {lang.lower(): code for code, lang in _WINDOWS_LANGUAGES.items()}
_MAC_LANGUAGE_CODES = {lang.lower(): code for code, lang in _MAC_LANGUAGES.items()}
_MAC_LANGUAGE_TO_SCRIPT = {0: 0, 1: 0, 2: 0, 3: 0, 4: 0, 5: 0, 6: 0, 7: 0, 8: 0, 9: 0, 10: 5, 11: 1, 12: 4, 13: 0, 14: 6, 15: 0, 16: 0, 17: 0, 18: 0, 19: 2, 20: 4, 21: 9, 22: 21, 23: 3, 24: 29, 25: 29, 26: 29, 27: 29, 28: 29, 29: 0, 30: 0, 31: 4, 32: 7, 33: 25, 34: 0, 35: 0, 36: 0, 37: 0, 38: 29, 39: 29, 40: 0, 41: 5, 42: 7, 43: 7, 44: 7, 45: 7, 46: 7, 47: 7, 48: 7, 49: 7, 50: 4, 51: 24, 52: 23, 53: 7, 54: 7, 55: 7, 56: 7, 57: 27, 58: 7, 59: 4, 60: 4, 61: 4, 62: 4, 63: 26, 64: 9, 65: 9, 66: 9, 67: 13, 68: 13, 69: 11, 70: 10, 71: 12, 72: 17, 73: 16, 74: 14, 75: 15, 76: 18, 77: 19, 78: 20, 79: 22, 80: 30, 81: 0, 82: 0, 83: 0, 84: 4, 85: 28, 86: 28, 87: 28, 88: 0, 89: 0, 90: 0, 91: 0, 92: 0, 93: 0, 94: 0, 128: 0, 129: 0, 130: 0, 131: 0, 132: 0, 133: 0, 134: 0, 135: 7, 136: 4, 137: 26, 138: 0, 139: 0, 140: 0, 141: 0, 142: 0, 143: 28, 144: 0, 145: 0, 146: 0, 147: 0, 148: 6, 149: 0, 150: 0, 151: 0}
