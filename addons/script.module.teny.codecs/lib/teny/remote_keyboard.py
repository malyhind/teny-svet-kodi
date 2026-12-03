"""A thin Kodi GUI adapter for hosts whose stock factory is touch-only."""
from __future__ import absolute_import,unicode_literals
import xbmcgui
from .keyboard_model import KeyboardModel,FOOTER
class RemoteKeyboard(xbmcgui.WindowXMLDialog):
    def onInit(self):
        self.getControl(700).setLabel(self.heading)
        if self.editor is None:
            self.editor=xbmcgui.ControlEdit(160,170,1600,84,'',font='font37',textColor='FFF4F3EE',disabledColor='FFF4F3EE')
            self.addControl(self.editor);self.editor.setEnabled(False)
        self.refresh();self.setFocusId(205)
    def update_editor(self):
        # This display is never editable/focusable: OK must not open the host's
        # touch keyboard. Keep secrets out of the GUI control on every Kodi API.
        self.editor.setText('*'*len(self.model.value) if self.hidden else self.model.value)
    def refresh(self):
        self.update_editor()
        keys=self.model.keys()
        for ident in range(100,148):
            control=self.getControl(ident);control.setLabel(keys.get(ident,''));control.setEnabled(ident in keys)
        labels=[self.tr('keyboard_space'),self.tr('keyboard_erase'),self.model.layout.upper(),self.tr('keyboard_upper') if self.model.shift else self.tr('keyboard_lower'),self.tr('keyboard_letters') if self.model.symbols else self.tr('keyboard_symbols'),self.tr('keyboard_done'),self.tr('cancel')]
        for ident,label in zip(FOOTER,labels):self.getControl(ident).setLabel(label)
        for ident,targets in self.model.navigation().items():self.getControl(ident).setNavigation(*(self.getControl(t) for t in targets))
    def onClick(self,ident):
        if ident==205:self.confirmed=True;self.close();return
        if ident==206:self.close();return
        self.model.activate(ident)
        if ident in (202,203,204):self.refresh()
        else:self.update_editor()
    def onAction(self,action):
        if action.getId() in (9,10,92,216,247):self.close()
def prompt(path,title,value,hidden,tr,layout=None):
    window=RemoteKeyboard('Keyboard.xml',path,'Default','1080i');window.heading=title;window.hidden=hidden;window.tr=tr
    window.model=KeyboardModel(value,layout or ('ru' if tr.language.split('-')[0]=='ru' else 'en'));window.confirmed=False;window.editor=None
    try:window.doModal();return window.model.value if window.confirmed else None
    finally:window.close()
