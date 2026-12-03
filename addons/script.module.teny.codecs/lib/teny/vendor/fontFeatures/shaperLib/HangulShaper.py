# -*- coding: utf-8 -*-
from __future__ import absolute_import, division, unicode_literals
from teny.vendor._text_compat import text_type as str, unicode_chr as chr, VariableScalar, _assign
from teny.unicode_data import codepoint as ord, scalar_chars
from .BaseShaper import BaseShaper
from teny.vendor.fontFeatures.shaperLib.Buffer import BufferItem
LBase = 4352
VBase = 4449
TBase = 4519
LCount = 19
VCount = 21
TCount = 28
SBase = 44032
NCount = VCount * TCount
SCount = LCount * NCount

def isCombiningL(u):
    return LBase <= u <= LBase + LCount - 1

def isCombiningV(u):
    return VBase <= u <= VBase + VCount - 1

def isCombiningT(u):
    return TBase + 1 <= u <= TBase + TCount - 1

def isCombinedS(u):
    return SBase <= u <= SBase + SCount - 1

def isL(u):
    return 4352 <= u <= 4447 or 43360 <= u <= 43388

def isV(u):
    return 4448 <= u <= 4519 or 55216 <= u <= 55238

def isT(u):
    return 4520 <= u <= 4607 or 55243 <= u <= 55291

def isHangulTone(u):
    return 12334 <= u <= 12335

class HangulShaper(BaseShaper):

    def collect_features(self, shaper):
        shaper.add_features('ljmo', 'vjmo', 'tjmo')

    def override_features(self, shaper):
        shaper.disable_feature('calt')

    def preprocess_text(self):

        def cp(i):
            return self.buffer.items[i].codepoint

        def has_glyph(u):
            return self.font.unicode_map.get(u, None)
        for i in self.buffer.items:
            i.feature_masks['ljmo'] = False
            i.feature_masks['vjmo'] = False
            i.feature_masks['tjmo'] = False
        start, end, processed = (0, 0, 0)
        count = len(self.buffer.items)
        for i in range(count):
            u = cp(i)
            if isHangulTone(u):
                if start < end and end == processed:
                    if not self.is_zero_width_char(u):
                        l = self.buffer.items
                        l.insert(start, l.pop(end))
                elif has_glyph(9676):
                    if self.is_zero_width_char(u):
                        l.insert(i + 1, BufferItem.new_unicode(9676))
                    else:
                        l.insert(i, BufferItem.new_unicode(9676))
                start = end = i
                continue
            start = i
            if isL(u) and i + 1 < count:
                l = u
                v = cp(i + 1)
                if isV(v):
                    t, tindex = (0, 0)
                    if i + 2 < count:
                        t = cp(i + 2)
                        if isT(t):
                            tindex = t - TBase
                        else:
                            t = 0
                    if isCombiningL(l) and isCombiningV(v) and (not t or isCombiningT(t)):
                        s = SBase + (l - LBase) * NCount + (v - VBase) * TCount + tindex
                        if has_glyph(s):
                            if t:
                                self.buffer.items[i:i + 3] = [BufferItem.new_unicode(s)]
                            else:
                                self.buffer.items[i:i + 2] = [BufferItem.new_unicode(s)]
                            end = start + 1
                            continue
                    self.buffer.items[i].feature_masks['ljmo'] = True
                    self.buffer.items[i + 1].feature_masks['vjmo'] = True
                    if t:
                        self.buffer.items[i + 2].feature_masks['tjmo'] = True
                        end = start + 3
                    else:
                        end = start + 2
                    continue
            elif isCombinedS(u):
                s = u
                has_glyph_s = has_glyph(s)
                lindex = (s - SBase) // NCount
                nindex = (s - SBase) % NCount
                vindex = nindex // TCount
                tindex = nindex % TCount
                if not tindex and i + 1 < count and isCombiningT(self.buffer.items[i + 1].codepoint):
                    new_tindex = cp(i + 1) - TBase
                    new_s = s + new_tindex
                    if has_glyph(new_s):
                        self.buffer.items[i:i + 2] = [BufferItem.new_unicode(new_s)]
                        end = start + 1
                        continue
                    else:
                        pass
                if not has_glyph or (not tindex and i + 1 < count and isT(cp(i + 1))):
                    decomposed = [LBase + lindex, VBase + vindex, TBase + tindex]
                    if has_glyph(decomposed[0]) and has_glyph(decomposed[1]) and (not tindex or has_glyph(decomposed[2])):
                        if not tindex:
                            decomposed.pop()
                        s_len = len(decomposed)
                        self.buffer.items[i:i + s_len] = [BufferItem.new_unicode(u) for u in decomposed]
                        if has_glyph_s and (not tindex):
                            i = i + 1
                            s_len = s_len + 1
                        end = start + s_len
                        self.buffer.items[start + 1].feature_masks['ljmo'] = True
                        self.buffer.items[start + 2].feature_masks['vjmo'] = True
                        if start + 3 < end:
                            self.buffer.items[start + 3].feature_masks['tjmo'] = True
                        continue
                    elif not tindex and i + 1 < count and isT(cp(i + 1)):
                        pass
