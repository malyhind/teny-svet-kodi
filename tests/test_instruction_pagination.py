"""Actual figure/lesson instructions remain readable and fully navigable."""
import json,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
import test_actor as actors
import test_ui as ui
from teny.engine import Prepared,Package
from teny.playback import Session
from teny.text_flow import TextFlow,windows_for

ROOT=Path(__file__).resolve().parents[1]

class InstructionPagination(unittest.TestCase):
    def test_every_pinned_figure_pose_keeps_full_manual_instruction(self):
        rows=json.loads((ROOT/'docs/spec/bundled-content-lock.json').read_text())['entries'];count=0
        for row in rows:
            if row['kind']!='figure':continue
            package=Package(str(ROOT/'source-data/bundled'/row['install_path']))
            try:units=package.units('ru')
            finally:package.close()
            context=SimpleNamespace(kind='figure',units=units,metadata={},text={},language='ru',nominal_subtitles=lambda i:None)
            context.caption=lambda i:Prepared.caption(context,i)
            for index,unit in enumerate(units):
                caption=context.caption(index)
                if not caption:continue
                window=windows_for(context,index,object())[0]
                self.assertEqual(window['text'],caption);self.assertTrue(window['manual_reading']);count+=1
        self.assertGreater(count,0)

    def test_real_giraffe_pages_preserve_all_characters_and_stay_until_turned(self):
        with tempfile.TemporaryDirectory(prefix='teny-instruction-') as folder:
            context=Prepared(str(ROOT/'source-data/bundled/hands/figures/giraffe-1.2.4.teny-figure'),folder)
            try:
                for index in range(len(context.units)):
                    windows=windows_for(context,index,object())
                    for size in (32,48):
                        layouts=context.prepare_text(windows,{'size':size},folder)
                        self.check_reading(context,index,windows,layouts)
            finally:context.close()

    def check_reading(self,context,index,windows,layouts):
        source=windows[0]['text'];pages=layouts[0]['pages']
        self.assertEqual(''.join(page['text'] for page in pages),source)
        self.assertEqual(pages[0]['start'],0);self.assertEqual(pages[-1]['end'],len(source))
        for a,b in zip(pages,pages[1:]):self.assertEqual(a['end'],b['start'])
        session=Session(kind=context.kind,clock=lambda:0);session.open(context.units,mode='auto')
        session.index=index;session.text_pages=windows;session.time_ms=600000
        owner=TextFlow();owner.session=session;owner.caption_layouts={row['id']:row for row in layouts};owner.text_pending=None;owner.text_options=lambda:{}
        def display():
            result={'caption':source,'caption_state':{}};owner.text_state(result);return result['caption_layout']
        self.assertEqual(display()['page'],0);self.assertEqual(session.mode,'manual')
        before=(session.generation,session.index,session.time_ms,session.explicit_pause)
        for wanted in range(1,len(pages)):
            session.dispatch('caption_turn',direction=1,page=wanted-1,page_count=len(pages),generation=session.generation,cue_index=0)
            self.assertEqual(display()['page'],wanted)
            self.assertEqual((session.generation,session.index,session.time_ms,session.explicit_pause),before)

    def test_real_long_lesson_uses_the_same_manual_reading_contract(self):
        rows=json.loads((ROOT/'docs/spec/bundled-content-lock.json').read_text())['entries']
        bank={(row['id'],row['version']):str(ROOT/'source-data/bundled'/row['install_path']) for row in rows if row['kind']=='figure'}
        with tempfile.TemporaryDirectory(prefix='teny-lesson-text-') as folder:
            context=Prepared(str(ROOT/'source-data/bundled/hands/lessons/catalog-zveri-1.4.6.teny-hands'),folder,bank)
            try:
                index=max(range(len(context.units)),key=lambda i:len(context.caption(i)))
                windows=windows_for(context,index,object());self.assertTrue(windows[0]['manual_reading'])
                layouts=context.prepare_text(windows,{'size':48},folder);self.assertGreater(len(layouts[0]['pages']),1)
                self.check_reading(context,index,windows,layouts)
            finally:context.close()

class RasterPageInput(unittest.TestCase):
    setUp=ui.UserInterfaceContract.setUp
    def test_four_text_kinds_turn_actual_raster_pages_without_hidden_box_metrics(self):
        app=self.app;app.caption_metrics=lambda:(_ for _ in ()).throw(AssertionError('Hidden textbox is not the raster page source'))
        app.draw_caption=lambda state:None;app.caption_binding=True;app.caption_target=None
        for kind in ('figure','lesson','theatre','hands'):
            with self.subTest(kind=kind):
                session=Session(kind=kind,clock=lambda:0);session.open([{'id':'one','duration_ms':0}],mode='manual')
                session.text_pages=[{'id':'one:text','text':'Full instruction'}];session.explicit_pause=True
                app.state=dict(session.snapshot(),caption='Full instruction',caption_cue={'index':0},caption_layout={'page_count':3,'page':0})
                calls=[]
                def command(name,**params):
                    calls.append((name,params));state=session.dispatch(name,**params)
                    app.state.update(state);app.state['caption_layout']['page']=session.caption_visual_page
                    return app.state
                app.command_sync=command
                generation=session.generation;app.turn_caption(1);app.turn_caption(1);app.turn_caption(-1)
                self.assertEqual([row[0] for row in calls],['caption_turn']*3)
                self.assertEqual([row[1]['page'] for row in calls],[0,1,2])
                self.assertEqual(session.caption_visual_page,1);self.assertEqual(session.index,0)
                self.assertEqual(session.generation,generation);self.assertTrue(session.explicit_pause)

class InstructionResume(unittest.TestCase):
    setUp=actors.ActorContract.setUp
    tearDown=actors.ActorContract.tearDown
    prepared=actors.ActorContract.prepared
    def test_real_giraffe_page_resume_and_font_change_keep_pose_media_and_source(self):
        path=ROOT/'source-data/bundled/hands/figures/giraffe-1.2.4.teny-figure'
        self.actor.call('open',{'item':{'path':str(path)},'resume':False});state=self.prepared(timeout=30)
        self.actor.call('command',{'command':'pause'});self.actor.call('frame_published',{'generation':state['generation'],'sequence':state['sequence']})
        state=self.actor.call('snapshot');layout=state['caption_layout'];self.assertEqual(layout['page'],0)
        count=layout['page_count'];self.assertGreater(count,1)
        params={'command':'caption_turn','generation':state['generation'],'cue_index':0,'direction':1,'page':0,'page_count':count}
        changed=self.actor.call('command',params);self.assertEqual(changed['caption_layout']['page'],1)
        for key in ('generation','index','time_ms','explicit_pause','frame'):self.assertEqual(changed[key],state[key])
        source=changed['caption_state']['source_offset'];self.assertGreater(source,0)
        current=changed['current'];self.actor.call('command',{'command':'close'})
        self.actor.call('open',{'item':current,'resume':True});reopened=self.prepared(timeout=30)
        self.assertEqual(reopened['caption_state']['source_offset'],source);self.assertEqual(reopened['caption_layout']['page'],1)
        self.assertTrue(reopened['explicit_pause']);self.assertEqual(reopened['index'],state['index'])
        plan=self.actor.plan;old=reopened['caption_layout']['key']
        self.actor.call('command',{'command':'text_preference','key':'text_size','value':48})
        import time
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            resized=self.actor.call('snapshot')
            if not resized.get('text_preparing') and resized.get('caption_layout',{}).get('key')!=old:break
            time.sleep(.02)
        else:self.fail('Resized instruction did not finish')
        self.assertIs(self.actor.plan,plan);self.assertEqual(resized['index'],reopened['index']);self.assertTrue(resized['explicit_pause'])
        self.assertLessEqual(resized['caption_layout']['start'],source);self.assertGreater(resized['caption_layout']['end'],source)

if __name__=='__main__':unittest.main()
