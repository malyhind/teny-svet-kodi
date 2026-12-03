# -*- coding: utf-8 -*-
from __future__ import print_function, division, absolute_import
from teny.vendor._text_compat import _frombytes, _tobytes
import sys

def main(args=None):
    if args is None:
        args = sys.argv[1:]
    mod = 'teny.vendor.fontTools.' + sys.argv[1]
    sys.argv[1] = sys.argv[0] + ' ' + sys.argv[1]
    del sys.argv[0]
    import runpy
    runpy.run_module(mod, run_name='__main__')
if __name__ == '__main__':
    sys.exit(main())
