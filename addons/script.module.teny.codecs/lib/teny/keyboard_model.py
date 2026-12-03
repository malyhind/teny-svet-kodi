# -*- coding: utf-8 -*-
"""Small remote-input model; layout and navigation have no platform rules."""
from __future__ import absolute_import,division,unicode_literals
import unicodedata
LETTERS={'en':['1234567890','qwertyuiop','asdfghjkl','zxcvbnm'],
         'ru':['1234567890','йцукенгшщзхъ','фывапролджэ','ячсмитьбюё']}
SYMBOLS=['/:.-_?&=%#@+','!$;(),[]{}~*',"'\"\\|<>^`",'1234567890']
FOOTER=tuple(range(200,207))
class KeyboardModel(object):
    def __init__(self,value='',layout='en'):
        self.value=value;self.layout=layout if layout in LETTERS else 'en';self.shift=False;self.symbols=False
    def keys(self):
        rows=SYMBOLS if self.symbols else LETTERS[self.layout]
        return {100+row*12+col:char.upper() if self.shift else char for row,line in enumerate(rows) for col,char in enumerate(line)}
    def navigation(self):
        keys=self.keys();rows=[[k for k in sorted(keys) if (k-100)//12==row] for row in range(4)];nav={}
        for row,line in enumerate(rows):
            for col,ident in enumerate(line):
                previous=rows[row-1] if row else None;following=rows[row+1] if row<3 else None
                up=previous[min(col,len(previous)-1)] if previous else FOOTER[min(len(FOOTER)-1,col*len(FOOTER)//12)]
                down=following[min(col,len(following)-1)] if following else FOOTER[min(len(FOOTER)-1,col*len(FOOTER)//12)]
                nav[ident]=(up,down,line[(col-1)%len(line)],line[(col+1)%len(line)])
        for index,ident in enumerate(FOOTER):
            col=index*12//len(FOOTER)
            nav[ident]=(rows[-1][min(col,len(rows[-1])-1)],rows[0][min(col,len(rows[0])-1)],FOOTER[(index-1)%len(FOOTER)],FOOTER[(index+1)%len(FOOTER)])
        return nav
    def activate(self,ident):
        keys=self.keys()
        if ident in keys:self.value+=keys[ident]
        elif ident==200:self.value+=' '
        elif ident==201 and self.value:
            end=len(self.value)-1
            while end>0 and unicodedata.combining(self.value[end]):end-=1
            if end>0 and 0xDC00<=ord(self.value[end])<=0xDFFF and 0xD800<=ord(self.value[end-1])<=0xDBFF:end-=1
            self.value=self.value[:end]
        elif ident==202:self.layout='ru' if self.layout=='en' else 'en';self.symbols=False
        elif ident==203:self.shift=not self.shift
        elif ident==204:self.symbols=not self.symbols
