from __future__ import absolute_import, unicode_literals

class TenyError(Exception):
    def __init__(self, code, message='', detail=None):
        self.code, self.message, self.detail = code, message or code, detail or {}
        Exception.__init__(self, self.message)

    def as_dict(self):
        return {'code': self.code, 'message': self.message, 'detail': self.detail}

def require(condition, code, message='', **detail):
    if not condition:
        raise TenyError(code, message, detail)
