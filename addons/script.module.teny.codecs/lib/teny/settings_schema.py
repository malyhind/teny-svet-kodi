# -*- coding: utf-8 -*-
"""The native Kodi controls project the existing profile settings."""
from __future__ import absolute_import, division, unicode_literals
from .database import DEFAULTS
from .slide_timing import INTERVALS
from .errors import require
from .sections import SETTINGS as SECTION_SETTINGS

# key, control, choices, choice labels, unit. Stored enums use stable indices,
# never translated text. Profile values keep their existing types and names.
FIELDS = [
    ('ui_language', 'enum', ('auto', 'ru', 'en', 'es-es', 'fr-fr', 'de-de'),
     ('system', 'native_ru', 'native_en', 'native_es', 'native_fr', 'native_de'), 1),
    ('theme', 'enum', ('auto', 'light', 'dark'), ('theme_auto', 'light_theme', 'dark_theme'), 1),
    ('section_film_enabled', 'bool', (), (), 1),
    ('section_slides_enabled', 'bool', (), (), 1),
    ('section_theatre_enabled', 'bool', (), (), 1),
    ('section_hands_enabled', 'bool', (), (), 1),
    ('mode', 'enum', ('manual', 'auto'), ('manual', 'auto'), 1),
    ('text_enabled', 'bool', (), (), 1),
    ('text_size', 'enum', (24, 32, 40, 48), (), 1),
    ('text_font', 'enum', ('package', 'standard'), ('font_package', 'font_standard'), 1),
    ('text_initials', 'bool', (), (), 1),
    ('frame_seconds', 'enum', INTERVALS, (), 1),
    ('resume_prompt', 'bool', (), (), 1),
    ('projector_hum', 'bool', (), (), 1),
    ('frame_click', 'bool', (), (), 1),
    ('voice_mode_film', 'enum', ('off', 'auto'), ('off', 'automatic'), 1),
    ('auto_voice_film', 'bool', (), (), 1),
    ('voice_mode_theatre', 'enum', ('off', 'auto'), ('off', 'automatic'), 1),
    ('auto_voice_theatre', 'bool', (), (), 1),
    ('voice_mode_hands', 'enum', ('off', 'auto'), ('off', 'automatic'), 1),
    ('auto_voice_hands', 'bool', (), (), 1),
    ('adult_access', 'bool', (), (), 1),
    ('auto_update_installed', 'bool', (), (), 1),
    ('online', 'bool', (), (), 1),
    ('temp_budget', 'number', (), (), 1024 * 1024),
    ('saved_budget', 'number', (), (), 1024 * 1024),
    ('protect_favorites', 'bool', (), (), 1),
    ('news_on_home', 'bool', (), (), 1),
    ('update_interval', 'enum', ('manual', 'startup', '1h', '6h', '24h'),
     ('interval_manual', 'interval_startup', 'interval_1h', 'interval_6h', 'interval_24h'), 1),
    ('update_mode', 'enum', ('check_only', 'check_and_download'), ('check_only', 'check_and_download'), 1),
    ('update_on_home', 'bool', (), (), 1),
]
BY_KEY = dict((field[0], field) for field in FIELDS)
PREFIX = 'teny.'
ACCESS = 'teny.settings_access'


def encode(field, value):
    key, control, choices, labels, unit = field
    if control == 'enum':
        if key == 'ui_language':
            value = {'ru-ru': 'ru', 'en-gb': 'en', 'es': 'es-es', 'fr': 'fr-fr', 'de': 'de-de'}.get(str(value).lower().replace('_', '-'), value)
        return str(choices.index(value) if value in choices else choices.index(DEFAULTS[key]))
    if control == 'bool':return 'true' if value else 'false'
    return str(int(value) // unit)


def decode(field, value):
    key, control, choices, labels, unit = field
    if control == 'bool':
        require(value in ('true', 'false'), 'catalog.invalid_setting')
        return value == 'true'
    require(value and value.isdigit(), 'catalog.invalid_setting')
    number = int(value)
    if control == 'enum':
        require(number < len(choices), 'catalog.invalid_setting')
        return choices[number]
    return number * unit


def projection(values):
    return dict((key, encode(field, values.get(key, DEFAULTS[key]))) for key, field in BY_KEY.items())


def changes(previous, current):
    # Validate the entire submitted form before sending any command.
    return [(key, decode(BY_KEY[key], current[key])) for key in BY_KEY
            if current.get(key) != previous.get(key)]


# Categories are native tabs. Only compound operations open their existing
# domain dialogs; scalar values are ordinary Kodi controls, not action rows.
CATEGORIES = [
    ('access', [('action', 'unlock_settings'), ('action', 'pin')]),
    ('appearance', ['ui_language', 'theme', ('action', 'keyboard_layouts')]),
    ('sections', ['section_film_enabled', 'section_slides_enabled',
                  'section_theatre_enabled', 'section_hands_enabled']),
    ('show', ['mode', 'text_enabled', 'text_size', 'text_font', 'text_initials',
              'frame_seconds', 'resume_prompt', 'projector_hum', 'frame_click']),
    ('voice', [('heading', 'film'), 'voice_mode_film', 'auto_voice_film',
               ('heading', 'theatre'), 'voice_mode_theatre', 'auto_voice_theatre',
               ('heading', 'hands'), 'voice_mode_hands', 'auto_voice_hands',
               ('action', 'voice_import'), ('action', 'saved_voice')]),
    ('catalog_settings', [('action', 'catalog_film'), ('action', 'catalog_slides'),
                          ('action', 'catalog_theatre'), ('action', 'catalog_hands'),
                          'adult_access', 'auto_update_installed', ('action', 'refresh_catalogue')]),
    ('network', ['online', ('action', 'network')]),
    ('storage', [('action', 'jobs'), ('action', 'read_folder'), ('action', 'save_folder'),
                 ('action', 'thumbnails'),
                 'temp_budget', 'saved_budget', 'protect_favorites',
                 ('action', 'cleanup'), ('action', 'cleanup_covers')]),
    ('news', ['news_on_home', ('action', 'news')]),
    ('updates', ['update_interval', 'update_mode', 'update_on_home',
                 ('action', 'check_update'), ('action', 'prepare_update'), ('action', 'open_kodi')]),
    ('about', [('action', 'info'), ('action', 'project_site'), ('action', 'application_site'),
               ('action', 'project_channel'), ('action', 'sources'), ('action', 'licenses')]),
]


def label(key):
    if key in SECTION_SETTINGS.values():return next(kind for kind,value in SECTION_SETTINGS.items() if value==key)
    if key == 'jobs':return 'download_queue'
    if key in ('temp_budget', 'saved_budget'):return key + '_mib'
    if key == 'ui_language':return 'language'
    if key.startswith('voice_mode_'):return 'voice'
    if key.startswith('auto_voice_'):return 'voice_auto_download'
    if key == 'update_on_home':return 'show_on_home'
    if key == 'online':return 'online_access'
    return {'saved_voice': 'saved', 'catalog_film': 'film', 'catalog_slides': 'slides',
            'catalog_theatre': 'theatre', 'catalog_hands': 'hands'}.get(key, key)
