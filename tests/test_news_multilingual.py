# -*- coding: utf-8 -*-
from __future__ import absolute_import,division,unicode_literals
import copy,json,os,shutil,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'addons/script.module.teny.codecs/lib'))
from teny.database import Database
from teny.errors import TenyError
from teny.news import News,FEED_URLS,localized,markdown,revision,validate_feed
from teny.service import Actor
from teny.network import NetworkPort

def multilingual_feed():
    blocks={
        'ru':('Обновление каталога','В каталог добавлены новые произведения.'),
        'en':('Catalogue update','New works have been added to the catalogue.'),
        'es':('Actualización del catálogo','Se han añadido nuevas obras al catálogo.'),
        'fr':('Mise à jour du catalogue','De nouvelles œuvres ont été ajoutées au catalogue.'),
        'de':('Katalogaktualisierung','Dem Katalog wurden neue Werke hinzugefügt.')}
    rows={code:dict(title=title,summary=body,content_text='**'+body+'**') for code,(title,body) in blocks.items()}
    item=dict(rows['ru'],id='one',url='https://tenireel.ru/news/one/',date_published='2026-01-01T00:00:00Z',
              _teny={'format':'markdown','translations':{k:v for k,v in rows.items() if k!='ru'}})
    return {'version':'https://jsonfeed.org/version/1.1','title':'Новости проекта',
            'home_page_url':'https://tenireel.ru/news/','feed_url':FEED_URLS[0],'language':'ru','items':[item]}

class MultilingualNewsContract(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.mkdtemp(prefix='teny-multilingual-news-');self.path=os.path.join(self.folder,'db.sqlite')
        self.schema=str(ROOT/'docs/spec/contracts/profile-schema.sql');self.db=Database(self.path,self.schema)
        self.now=10000;self.calls=[];self.feed=multilingual_feed();self.responses={}
        def network(method,params):
            self.calls.append((method,copy.deepcopy(params)));response=self.responses.get(params['url'])
            if isinstance(response,BaseException):raise response
            return copy.deepcopy(response if response is not None else self.response())
        self.network=network;self.news=News(self.db,self.network,clock=lambda:self.now)
        self.actor=Actor.__new__(Actor);self.actor.news=self.news
    def response(self):return {'status':200,'value':self.feed,'headers':{'etag':'"news-1"','last-modified':'Thu, 01 Jan 2026 00:00:00 GMT','content-type':'application/feed+json; charset=utf-8'}}
    def tearDown(self):self.db.close();shutil.rmtree(self.folder)
    def test_complete_blocks_and_legacy_ru_validate_without_accepting_partial_replacements(self):
        self.news.refresh();before=self.news.snapshot()['feed_json']
        self.assertIs(validate_feed(self.feed),self.feed)
        legacy=copy.deepcopy(self.feed);legacy['items'][0]['_teny'].pop('translations');validate_feed(legacy)
        self.assertEqual(localized(legacy['items'][0],'de')['content_text'],legacy['items'][0]['content_text'])
        variants=[]
        for field in ('title','content_text','summary'):
            bad=copy.deepcopy(self.feed);bad['items'][0]['_teny']['translations']['en'].pop(field);variants.append(bad)
        bad=copy.deepcopy(self.feed);bad['items'][0]['_teny']['translations'].pop('fr');variants.append(bad)
        bad=copy.deepcopy(self.feed);bad['items'][0]['_teny']['translations']['es']['content_html']='<p>no</p>';variants.append(bad)
        bad=copy.deepcopy(self.feed);bad['items'][0]['_teny']['translations']['de']=[];variants.append(bad)
        bad=copy.deepcopy(self.feed);bad['items'][0]['url']='https://teny.oopssre.ru/news/one/';variants.append(bad)
        for bad in variants:
            self.responses={url:dict(self.response(),value=bad) for url in FEED_URLS}
            with self.assertRaises(TenyError):self.news.refresh(manual=True)
            self.assertEqual(self.news.snapshot()['feed_json'],before);self.assertEqual(self.news.state()['phase'],'error')
            self.assertFalse(self.news.busy)
    def test_actor_selects_five_complete_blocks_and_english_fallback_without_network(self):
        self.news.refresh();original=self.news.snapshot()['feed_json'];self.calls=[]
        source=self.feed['items'][0]
        for language,selected in [('ru','ru'),('en','en'),('es','es'),('fr','fr'),('de','de'),('de-DE','de'),('es_MX','es'),('pt-BR','en')]:
            expected=source if selected=='ru' else source['_teny']['translations'][selected]
            rows=self.actor.dispatch('news.list',{'language':language})['items']
            item=rows[0];value=self.actor.dispatch('news.read',{'scope_id':'public','id':item['id'],'language':language})
            for field in ('title','summary','content_text'):self.assertEqual(item[field],expected[field])
            self.assertEqual(value['item']['title'],expected['title']);self.assertEqual(value['body'],markdown(expected['content_text']))
            self.assertEqual((item['id'],item['url'],revision(item)),(source['id'],source['url'],revision(source)))
        self.assertFalse(self.calls);self.assertEqual(self.news.snapshot()['feed_json'],original)
    def test_offline_restart_retains_all_languages_read_marks_and_attempt_time(self):
        self.news.refresh();self.news.mark(self.news.items()[0]);saved=self.news.snapshot();self.db.close()
        self.db=Database(self.path,self.schema);again=News(self.db,self.network,clock=lambda:self.now);self.calls=[]
        self.assertFalse(again.refresh(online=False));self.assertEqual(again.snapshot(),saved)
        for language in ('ru','en','es','fr','de'):
            expected=localized(self.feed['items'][0],language)
            self.assertEqual(again.items(language)[0]['content_text'],expected['content_text'])
        self.assertFalse(again.unread());self.assertFalse(self.calls)
    def test_translation_edit_has_one_shared_read_revision_and_keeps_publication_order(self):
        older=copy.deepcopy(self.feed['items'][0]);older.update(id='older',date_published='2025-12-01T00:00:00Z')
        self.feed['items'].append(older);self.news.refresh();self.news.mark(self.news.items()[0])
        for language in ('en','fr','de'):
            self.assertEqual(self.actor.dispatch('news.list',{'language':language})['unread'],['older'])
        self.feed['items'][0]['_teny']['translations']['fr']['content_text']='Texte révisé.'
        self.feed['items'][0]['date_modified']='2026-01-02T00:00:00Z';self.news.refresh(manual=True)
        for language in ('ru','en','es','fr','de'):
            value=self.actor.dispatch('news.list',{'language':language})
            self.assertEqual([x['id'] for x in value['items']],['one','older'])
            self.assertEqual(value['unread'],['one','older'])
        self.news.mark(self.news.items('de')[0]);self.assertEqual([x['id'] for x in self.news.unread()],['older'])
    def test_fallback_uses_only_two_domains_and_retains_canonical_identity(self):
        invalid=dict(self.response(),value={'items':[]})
        for failure in (TenyError('transport.network'),ValueError('bad JSON'),{'status':503},invalid,
                        dict(self.response(),headers={'content-type':'text/html'})):
            self.calls=[];self.responses={FEED_URLS[0]:failure};self.news.refresh(manual=True)
            self.assertEqual([p['url'] for m,p in self.calls],list(FEED_URLS))
            self.assertEqual(self.news.items()[0]['url'],'https://tenireel.ru/news/one/')
            self.assertEqual(json.loads(self.news.snapshot()['feed_json'])['feed_url'],FEED_URLS[0])
        self.responses={};self.calls=[];self.news.refresh(manual=True)
        self.assertEqual([p['url'] for m,p in self.calls],[FEED_URLS[0]])
        self.assertNotIn('tenireel.org',' '.join(FEED_URLS))
    def test_conditional_304_hour_errors_and_empty_feed_are_distinct(self):
        self.news.refresh();saved=self.news.snapshot()['feed_json'];self.news.mark(self.news.items()[0])
        self.now+=3599;self.assertFalse(self.news.begin());self.now+=1
        self.responses={url:{'status':304,'headers':{},'value':None} for url in FEED_URLS}
        self.calls=[];self.news.refresh();self.assertEqual(len(self.calls),1)
        self.assertEqual(self.calls[0][1]['headers'],{'If-None-Match':'"news-1"','If-Modified-Since':'Thu, 01 Jan 2026 00:00:00 GMT'})
        self.assertEqual(self.news.snapshot()['feed_json'],saved);self.assertFalse(self.news.unread())
        fresh=News(self.db,self.network,scope='fresh',clock=lambda:self.now)
        with self.assertRaises(TenyError):fresh.refresh()
        self.assertFalse(fresh.state()['cached']);self.assertEqual(fresh.state()['phase'],'error')
        previous=self.news.snapshot()['feed_json'];self.now+=3600
        self.responses={url:TenyError('transport.network') for url in FEED_URLS};self.calls=[]
        with self.assertRaises(TenyError):self.news.refresh()
        self.assertEqual(len(self.calls),2);self.assertFalse(self.news.begin());self.assertEqual(self.news.snapshot()['feed_json'],previous)
        self.feed['items']=[];self.responses={url:dict(self.response(),headers={}) for url in FEED_URLS};self.news.refresh(manual=True)
        self.assertEqual(self.news.items(),[]);self.assertEqual(self.news.state()['phase'],'ready')
        self.assertTrue(self.news.state()['cached']);self.assertIsNone(self.news.snapshot()['etag']);self.assertIsNone(self.news.snapshot()['last_modified'])
    def test_home_scope_stale_results_and_cancel_preserve_transport_boundaries(self):
        self.news.refresh();self.news.mark(self.news.items()[0]);saved=self.news.snapshot()['feed_json']
        routes=[];port=NetworkPort()
        def home_network(method,params):
            routes.append(port.map_home(params['url'],{'home_base':'http://home.test:8080','public_base':'https://tenireel.ru'}))
            return self.response()
        home=News(self.db,home_network,scope='home:test',clock=lambda:self.now);home.refresh()
        self.assertTrue(routes[0].startswith('http://home.test:8080/api/v1/upstream/'))
        self.assertEqual(len(home.unread()),1);self.assertFalse(self.news.unread())
        request=self.news.begin(manual=True);result=self.news.fetch(request);result['scope_id']='wrong'
        with self.assertRaises(TenyError):self.news.finish(result)
        self.assertEqual(self.news.snapshot()['feed_json'],saved)
        for code in ('transport.offline','transport.scope_changed','job.cancelled'):
            self.responses={FEED_URLS[0]:TenyError(code)};self.calls=[]
            with self.assertRaises(TenyError):self.news.refresh(manual=True)
            self.assertEqual(len(self.calls),1);self.assertEqual(self.news.snapshot()['feed_json'],saved)

if __name__=='__main__':unittest.main()
