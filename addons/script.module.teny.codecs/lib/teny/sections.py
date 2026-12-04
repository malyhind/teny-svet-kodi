"""One profile visibility rule for navigation and every catalogue shelf."""
from __future__ import absolute_import, unicode_literals

KINDS = ('film', 'slides', 'theatre', 'hands')
SETTINGS = dict((kind, 'section_' + kind + '_enabled') for kind in KINDS)


def section_kind(kind):
    return 'hands' if kind in ('figure', 'lesson') else 'film' if kind == 'video' else kind


def visible(settings, kind):
    key = SETTINGS.get(section_kind(kind))
    # Older profiles and partial UI projections have no explicit override.
    return key is None or settings.get(key) is not False


def enabled(settings):
    return [kind for kind in KINDS if visible(settings, kind)]
