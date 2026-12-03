from __future__ import absolute_import, division, unicode_literals
import hashlib
import struct
from .compat import text, text_type

def encode_fields(fields):
    result = []
    for field in fields:
        if not isinstance(field, text_type): raise TypeError('Unicode identity field required')
        data = field.encode('utf-8')
        result.extend([struct.pack('>I', len(data)), data])
    return b''.join(result)

def key(prefix, *fields):
    return prefix + ':' + hashlib.sha256(encode_fields(fields)).hexdigest()

def package_key(schema, publisher, package_id):
    return key('ck1', 'package', schema, publisher, package_id)

def archive_key(namespace, kind, edition_id, copy_key):
    return key('ck1', 'archive', namespace, kind, edition_id, copy_key)

def package_revision(data):
    return key('rk1', 'package-release', data['schema'], data.get('standard_version', ''),
               data['id'], data['version'], text(data.get('script_revision', '')))

def archive_revision(data):
    return key('rk1', 'archive-revision', data['edition_id'], data['copy_key'],
               data['sequence_id'], text(data['frame_count']), data.get('revision', ''))

def package_version(functional, modern):
    major, minor, patch = [int(x) for x in functional.split('.')]
    return '%d.%d.%d' % (major, minor, patch * 2 + int(bool(modern)))
