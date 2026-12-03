# -*- coding: utf-8 -*-
from __future__ import absolute_import, division, unicode_literals
from teny.vendor._text_compat import text_type as str, unicode_chr as chr, VariableScalar, _assign
from teny.unicode_data import codepoint as ord, scalar_chars
import logging
__all__ = ['apply_to_buffer']

def is_forward(rules):
    clearly_forward = False
    clearly_reverse = False
    for r in rules:
        if hasattr(r, 'reverse') and r.reverse:
            clearly_reverse = True
        else:
            clearly_forward = True
    if clearly_forward and clearly_reverse:
        logging.getLogger('fontFeatures.shaperLib').warn('There were forward and reverse rules in the same routine!')
        return True
    return not clearly_reverse

def apply_to_buffer(self, buf, stage=None, feature=None, namedclasses={}):
    from teny.font_rules import candidate_rules, feature_enabled
    buf.set_mask(self.flags, self.markFilteringSet, self.markAttachmentSet)
    if feature:
        buf.set_feature_mask(feature)
    if is_forward(self.rules):
        i = 0
        while i < len(buf):
            if not feature_enabled(buf[i], feature):
                i += 1
                continue
            for r in candidate_rules(self, buf, i, stage, namedclasses):
                if stage and r.stage != stage:
                    continue
                if r.flags:
                    buf.set_mask(r.flags, self.markFilteringSet, self.markAttachmentSet)
                if r.would_apply_at_position(buf, i, namedclasses=namedclasses):
                    logging.getLogger('fontFeatures.shaperLib').debug('Applying rule at position %i\n' % i)
                    delta = r._do_apply(buf, i, namedclasses=namedclasses)
                    buf.update()
                    if delta:
                        i = i + delta
                    break
            i = i + 1
    else:
        i = len(buf)
        while i >= 0:
            if i >= len(buf) or not feature_enabled(buf[i], feature):
                i -= 1
                continue
            for r in candidate_rules(self, buf, i, stage, namedclasses):
                if stage and r.stage != stage:
                    continue
                if r.flags:
                    buf.set_mask(r.flags, self.markFilteringSet, self.markAttachmentSet)
                if r.would_apply_at_position(buf, i, namedclasses=namedclasses):
                    logging.getLogger('fontFeatures.shaperLib').debug('Applying rule at position %i\n' % i)
                    delta = r._do_apply(buf, i, namedclasses=namedclasses)
                    buf.update()
                    break
            i = i - 1
