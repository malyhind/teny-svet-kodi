"""Native card information comes from known metadata and copy receipts."""
import json,unittest
import test_loading as loading
from teny.card_info import plot,frame_count
from teny.catalog import Catalog
from teny.localization import Localizer


class CardInformationContract(unittest.TestCase):
    def setUp(self):self.tr=Localizer('ru',native=False)
    def test_archive_annotations_authors_and_known_count_without_source_addresses(self):
        item={'kind':'film','author':'Ирина Токмакова','artist':'Ольга Гвоздева','studio':'Диафильм',
              'copy_key':'su:1','descriptions':[{'source':'other','text':'Other copy'},{'source':'su:1','text':'Краткое описание.'}],
              'playback':{'voice_base':{'frame_count':42}},'source':'https://user:secret@example.test/film','path':'/private/source.cbz'}
        value=plot(item,self.tr)
        for expected in ['Автор: Ирина Токмакова','Художник: Ольга Гвоздева','Студия: Диафильм','Кадров: 42','Краткое описание.']:self.assertIn(expected,value)
        for hidden in ['Other copy','https:','secret','private','cbz']:self.assertNotIn(hidden,value)
    def test_empty_unknown_and_non_film_counts_are_hidden_in_all_sections(self):
        for kind in ['film','slides','theatre','hands','figure','lesson']:
            with self.subTest(kind=kind):self.assertEqual(plot({'kind':kind,'author':' ','description':'','state':'ready','ownership':'managed-saved'},self.tr),'')
        for count in [True,False,0,-1,'42',None]:self.assertIsNone(frame_count({'kind':'film','frame_count':count}))
        self.assertIsNone(frame_count({'kind':'slides','frame_count':42,'frames':[1,2]}))
        self.assertEqual(frame_count({'kind':'film','playback':{'frames':['one','two']}}),2)
    def test_native_plot_selects_existing_localized_description(self):
        item={'kind':'theatre','description':'Legacy text','descriptions':{'ru':'Описание','en':'Description'}}
        self.assertEqual(plot(item,self.tr),'Описание');self.assertEqual(plot(item,Localizer('en',native=False)),'Description')
    def test_synthesis_origin_is_preserved_and_available_speech_is_bound_to_exact_scan(self):
        base={'edition_id':'e','copy_key':'c','sequence_id':'s','frame_count':3}
        voice={'base':base,'mode':'recorded','method':'synthesized','reviewed':True}
        item={'kind':'film','voice_base':base,'available_voices':[voice], 'playback':{'archive_audio':['a',None]}}
        value=plot(item,self.tr)
        self.assertIn(self.tr('sound_archive'),value);self.assertIn(self.tr('sound_reviewed_synthesis'),value)
        self.assertNotIn(self.tr('sound_authored'),value);self.assertNotIn(self.tr('sound_machine'),value)
        item['voice_base']=dict(base,copy_key='other');self.assertNotIn(self.tr('sound_reviewed_synthesis'),plot(item,self.tr))
    def test_offline_notice_requires_explicit_complete_receipt_and_available_source(self):
        for item,expected in [({},False),({'offline_complete':False},False),({'ownership':'managed-saved','state':'ready'},False),({'offline_complete':True},True),({'offline_complete':True,'source_available':False},False)]:
            self.assertEqual(self.tr('card_offline_complete') in plot(item,self.tr),expected)
    def test_release_metadata_cannot_lend_offline_state_to_another_or_missing_copy(self):
        catalog=object.__new__(Catalog);catalog.scope='public';catalog.unavailable_copies=set()
        row={'metadata_json':json.dumps({'title':'A','kind':'film','offline_complete':True}), 'uri':'/selected/storage','copy_id':'one','state':'ready','provenance_json':json.dumps({'complete':False})}
        self.assertFalse(catalog.local_item(row)['offline_complete'])
        row['provenance_json']=json.dumps({'complete':True});self.assertTrue(catalog.local_item(row)['offline_complete'])
        row['state']='viewable';self.assertFalse(catalog.local_item(row)['offline_complete'])
        row['state']='ready';catalog.unavailable_copies.add('one');self.assertFalse(catalog.local_item(row)['offline_complete'])
        row['provenance_json']='{}';self.assertNotIn('offline_complete',catalog.local_item(row))


class CardInformationLifecycle(unittest.TestCase):
    setUp=loading.LoadingContract.setUp
    tearDown=loading.LoadingContract.tearDown
    start=loading.LoadingContract.start
    stop=loading.LoadingContract.stop
    wait=loading.LoadingContract.wait
    job=loading.LoadingContract.job
    package=loading.LoadingContract.package
    offer=loading.LoadingContract.offer
    voice=loading.LoadingContract.voice
    def test_save_offline_restart_history_and_delete_refresh_the_copy_information(self):
        item,path=self.package('theatre','card-info');self.voice(item)
        saved=self.job(self.actor.call('download',{'item':item})['job_id']);self.assertEqual(saved['state'],'ready',saved)
        self.stop();self.fetch.online=False;self.start();calls=list(self.fetch.calls)
        rows=self.actor.call('catalog.query',{'view':'downloaded'})['items'];copy=next(i for i in rows if i.get('copy_id')==saved['copy_id'])
        self.assertTrue(copy['offline_complete'])
        self.actor.call('open',{'item':copy,'resume':False});self.wait(lambda s:s.get('frame') and self.actor.prepared and self.actor.session.resources_ready)
        self.actor.call('command',{'command':'close'})
        history=self.actor.call('history',{'artwork':True});self.assertTrue(json.loads(history[0]['metadata_json'])['offline_complete'])
        self.assertEqual(self.fetch.calls,calls)
        removed=self.job(self.actor.call('storage.delete',{'content_key':saved['content_key'],'copy_id':saved['copy_id']})['job_id']);self.assertEqual(removed['state'],'ready',removed)
        self.assertFalse(self.actor.call('catalog.query',{'view':'downloaded'})['items'])
        history=self.actor.call('history',{'artwork':True});self.assertFalse(json.loads(history[0]['metadata_json']).get('offline_complete',False))

if __name__=='__main__':unittest.main()
