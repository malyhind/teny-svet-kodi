"""Durable feed/actor checks, using cached JSON and no network or native GUI."""
import copy,json,os,shutil,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'addons/script.module.teny.codecs/lib'))
from teny.database import Database,Preferences
from teny.errors import TenyError
from teny.news import News,markdown
from teny.service import Actor

class TextNewsContract(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.mkdtemp(prefix='teny-text-news-');self.path=os.path.join(self.folder,'db')
        self.schema=str(ROOT/'docs/spec/contracts/profile-schema.sql');self.db=Database(self.path,self.schema)
        self.now=10000;self.calls=[]
        self.feed={'version':'https://jsonfeed.org/version/1.1','title':'Новости','home_page_url':'https://tenireel.ru/news/',
                   'feed_url':'https://tenireel.ru/news/index.json','language':'ru',
                   'items':[{'id':'one','url':'https://tenireel.ru/news/one/','title':'Заметка','content_text':'# Заголовок\n\n**Текст** и [страница](https://example.test/).',
                             'date_published':'2026-01-01T00:00:00Z','_teny':{'format':'markdown'}}]}
        def network(method,params):
            self.calls.append((method,copy.deepcopy(params)))
            return {'status':200,'value':copy.deepcopy(self.feed),'headers':{'etag':'"revision"','last-modified':'Thu, 01 Jan 2026 00:00:00 GMT'}}
        self.network=network;self.news=News(self.db,network,clock=lambda:self.now)
    def tearDown(self):self.db.close();shutil.rmtree(self.folder)
    def test_explicit_actor_read_is_cached_text_without_link_payload_or_network(self):
        self.news.refresh();actor=Actor.__new__(Actor);actor.news=self.news;self.calls=[]
        self.assertEqual(len(actor.dispatch('news.list',{})['unread']),1)
        result=actor.dispatch('news.read',{'scope_id':'public','id':'one'})
        self.assertEqual(set(result),{'item','body'});self.assertEqual(result['body'],'Заголовок\n\nТекст и страница.')
        self.assertFalse(self.calls);self.assertFalse(actor.dispatch('news.list',{})['unread'])
        with self.assertRaises(TenyError):actor.dispatch('news.read',{'scope_id':'old-scope','id':'one'})
    def test_restart_offline_keeps_body_read_revision_and_attempt(self):
        self.news.refresh();self.news.mark(self.news.items()[0]);saved=self.news.snapshot();self.db.close()
        self.db=Database(self.path,self.schema);again=News(self.db,self.network,clock=lambda:self.now);self.calls=[]
        self.assertFalse(again.refresh(online=False));self.assertEqual(again.snapshot(),saved);self.assertFalse(again.unread());self.assertFalse(self.calls)
        self.assertEqual(again.items()[0]['content_text'],self.feed['items'][0]['content_text'])
        self.now+=3599;self.assertFalse(again.due());self.now+=1;self.assertTrue(again.due())
        request=again.begin();self.assertEqual(request['headers'],{'If-None-Match':'"revision"','If-Modified-Since':'Thu, 01 Jan 2026 00:00:00 GMT'})
        again.finish(dict(request,response={'status':304,'headers':{},'value':None}))
        self.assertEqual(again.items(),json.loads(saved['feed_json'])['items']);self.assertFalse(again.unread())
    def test_hiding_home_does_not_change_feed_schedule_or_empty_snapshot(self):
        self.news.refresh();Preferences(self.db).set('news_on_home',False);self.now+=3600;self.feed['items']=[]
        self.assertTrue(self.news.refresh());self.assertEqual(len(self.calls),2);self.assertEqual(self.news.items(),[])
        self.db.close();self.db=Database(self.path,self.schema)
        self.assertFalse(Preferences(self.db).get('news_on_home'));self.assertEqual(News(self.db,self.network).items(),[])
    def test_invalid_replacement_and_changed_revision_preserve_correct_read_state(self):
        self.news.refresh();self.news.mark(self.news.items()[0]);saved=self.news.snapshot()['feed_json']
        del self.feed['items'][0]['_teny']
        with self.assertRaises(TenyError):self.news.refresh(manual=True)
        self.assertEqual(self.news.snapshot()['feed_json'],saved);self.assertFalse(self.news.unread());self.assertFalse(self.news.busy)
        network=self.news.network;self.news.network=lambda *args:json.loads('{')
        with self.assertRaises(ValueError):self.news.refresh(manual=True)
        self.assertEqual(self.news.snapshot()['feed_json'],saved);self.assertFalse(self.news.busy);self.news.network=network
        self.feed['items'][0].update(_teny={'format':'markdown'},date_modified='2026-01-02T00:00:00Z')
        self.news.refresh(manual=True);self.assertEqual(len(self.news.unread()),1)

if __name__=='__main__':unittest.main()
