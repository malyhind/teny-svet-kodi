# -*- coding: utf-8 -*-
"""Extend the Python codecs module with a few encodings that are used in OpenType (name table)
but missing from Python.  See https://github.com/fonttools/fonttools/issues/236 for details."""
from __future__ import print_function, division, absolute_import
from teny.vendor._text_compat import _frombytes, _tobytes
from teny.vendor.fontTools.misc.py23 import *
import codecs
import encodings

class ExtendCodec(codecs.Codec):

    def __init__(self, name, base_encoding, mapping):
        self.name = name
        self.base_encoding = base_encoding
        self.mapping = mapping
        self.reverse = {v: k for k, v in mapping.items()}
        self.max_len = max((len(v) for v in mapping.values()))
        self.info = codecs.CodecInfo(name=self.name, encode=self.encode, decode=self.decode)
        codecs.register_error(name, self.error)

    def encode(self, input, errors='strict'):
        assert errors == 'strict'
        length = len(input)
        out = b''
        while input:
            try:
                part = codecs.encode(input, self.base_encoding)
                out += part
                input = ''
            except UnicodeEncodeError as e:
                out += codecs.encode(input[:e.start], self.base_encoding)
                replacement, pos = self.error(e)
                out += replacement
                input = input[pos:]
        return (out, length)

    def decode(self, input, errors='strict'):
        assert errors == 'strict'
        return (codecs.decode(input, self.base_encoding, self.name), len(input))

    def error(self, e):
        if isinstance(e, UnicodeDecodeError):
            for end in range(e.start + 1, e.end + 1):
                s = e.object[e.start:end]
                if s in self.mapping:
                    return (self.mapping[s], end)
        elif isinstance(e, UnicodeEncodeError):
            for end in range(e.start + 1, e.start + self.max_len + 1):
                s = e.object[e.start:end]
                if s in self.reverse:
                    return (self.reverse[s], end)
        e.encoding = self.name
        raise e
_extended_encodings = {'x_mac_japanese_ttx': ('shift_jis', {b'\xfc': unichr(124), b'~': unichr(126), b'\x80': unichr(92), b'\xa0': unichr(160), b'\xfd': unichr(169), b'\xfe': unichr(8482), b'\xff': unichr(8230)}), 'x_mac_trad_chinese_ttx': ('big5', {b'\x80': unichr(92), b'\xa0': unichr(160), b'\xfd': unichr(169), b'\xfe': unichr(8482), b'\xff': unichr(8230)}), 'x_mac_korean_ttx': ('euc_kr', {b'\x80': unichr(160), b'\x81': unichr(8361), b'\x82': unichr(8212), b'\x83': unichr(169), b'\xfe': unichr(8482), b'\xff': unichr(8230)}), 'x_mac_simp_chinese_ttx': ('gb2312', {b'\x80': unichr(252), b'\xa0': unichr(160), b'\xfd': unichr(169), b'\xfe': unichr(8482), b'\xff': unichr(8230)})}
_cache = {}

def search_function(name):
    name = encodings.normalize_encoding(name)
    if name in _extended_encodings:
        if name not in _cache:
            base_encoding, mapping = _extended_encodings[name]
            assert name[-4:] == '_ttx'
            base_encodings = [name[:-4], base_encoding]
            for base_encoding in base_encodings:
                try:
                    codecs.lookup(base_encoding)
                except LookupError:
                    continue
                _cache[name] = ExtendCodec(name, base_encoding, mapping)
                break
        return _cache[name].info
    return None
codecs.register(search_function)
