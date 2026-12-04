from __future__ import absolute_import,division,unicode_literals
import json
import re
import time
from .compat import json_bytes,text,urlsplit
from .errors import require,TenyError

FEED_URL='https://tenireel.ru/news/index.json'
FEED_URLS=(FEED_URL,'https://teny.oopssre.ru/news/index.json')
HOME_URL='https://tenireel.ru/news/'
TRANSLATIONS=('en','es','fr','de')
DATE=re.compile(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$')

def nonempty(value):return isinstance(value,type(text(''))) and bool(value.strip())

def validate_feed(feed):
    require(isinstance(feed,dict) and feed.get('version')=='https://jsonfeed.org/version/1.1' and isinstance(feed.get('items'),list),'news.schema')
    require(nonempty(feed.get('title')) and feed.get('home_page_url')==HOME_URL and feed.get('feed_url')==FEED_URL and feed.get('language')=='ru','news.schema')
    ids=set()
    for item in feed['items']:
        require(isinstance(item,dict) and nonempty(item.get('id')) and item['id'] not in ids and nonempty(item.get('title')),'news.item')
        require(nonempty(item.get('url')),'news.url')
        address=urlsplit(item['url'])
        require(address.scheme=='https' and address.hostname=='tenireel.ru' and not address.username and not address.password,'news.url')
        require(nonempty(item.get('content_text')) and 'content_html' not in item,'news.content')
        require(isinstance(item.get('_teny'),dict) and item['_teny'].get('format')=='markdown','news.content_format')
        if 'translations' in item['_teny']:
            translations=item['_teny']['translations']
            require(isinstance(translations,dict) and all(code in translations for code in TRANSLATIONS),'news.content')
            for code in TRANSLATIONS:
                block=translations[code]
                require(isinstance(block,dict) and nonempty(block.get('title')) and nonempty(block.get('content_text')) and 'content_html' not in block,'news.content')
                if 'summary' in block or 'summary' in item:require(nonempty(block.get('summary')),'news.summary')
        require(nonempty(item.get('date_published')) and DATE.match(item['date_published']),'news.date')
        if 'date_modified' in item:require(nonempty(item['date_modified']) and DATE.match(item['date_modified']),'news.date')
        if 'summary' in item:require(nonempty(item['summary']),'news.summary')
        ids.add(item['id'])
    return feed

def revision(item):return item.get('date_modified') or item.get('date_published') or ''

def localized(item,language=None):
    code=text(language or 'ru').replace('_','-').split('-',1)[0].lower()
    if code not in ('ru',)+TRANSLATIONS:code='en'
    result=dict(item)
    translations=(item.get('_teny') or {}).get('translations')
    if code=='ru' or translations is None:return result
    block=translations[code]
    # Identity, dates and read revision always come from the shared record.
    for field in ('title','summary','content_text'):
        result.pop(field,None)
        if field in block:result[field]=block[field]
    return result

def markdown(value):
    """Readable news text; links and QR were cancelled for the Kodi UI."""
    value=re.sub(r'\[([^\]]+)\]\(([^)]+)\)',r'\1',value)
    value=re.sub(r'<[^>]*>','',value)
    value=re.sub(r'^#{1,6}\s*','',value,flags=re.M)
    value=re.sub(r'\*\*([^*]+)\*\*',r'\1',value)
    return value

class News(object):
    def __init__(self,db,network,scope='public',base='https://tenireel.ru',clock=None):
        self.db,self.network,self.scope,self.base,self.clock=db,network,scope,base,clock or time.time
        self.busy=False;self.error=None
        if not db.readonly:
            with db.transaction() as con:con.execute('INSERT OR IGNORE INTO sources VALUES(?,?,?,?,?)',(scope,'news',base,None,'{}'))
    def snapshot(self):
        rows=self.db.query('SELECT * FROM feed_state WHERE scope_id=?',(self.scope,))
        return rows[0] if rows else {'scope_id':self.scope,'feed_json':'{"version":"https://jsonfeed.org/version/1.1","items":[]}'}
    def due(self):
        value=self.snapshot().get('last_attempt_utc')
        return value is None or self.clock()-float(value)>=3600
    def begin(self,manual=False,online=True):
        """Actor side: record the attempt before a worker can make a request."""
        if self.busy or not online or not (manual or self.due()):return False
        self.busy=True;saved=self.snapshot();attempt=str(self.clock())
        with self.db.transaction() as con:
            con.execute('INSERT OR REPLACE INTO feed_state VALUES(?,?,?,?,?,?)',
                        (self.scope,saved.get('etag'),saved.get('last_modified'),attempt,saved.get('last_success_utc'),saved['feed_json']))
        headers={}
        if saved.get('etag'):headers['If-None-Match']=saved['etag']
        if saved.get('last_modified'):headers['If-Modified-Since']=saved['last_modified']
        return {'scope_id':self.scope,'url':FEED_URL,'urls':list(FEED_URLS),
                'headers':headers,'attempt':attempt,'has_snapshot':saved.get('last_success_utc') is not None}
    def fetch(self,request):
        """Worker side: no Database access, including on transport/schema failure."""
        last_error=None
        for url in request.get('urls') or (request['url'],):
            try:
                result=self.network('fetch_json',{'url':url,'headers':request['headers']})
                require(isinstance(result,dict) and result.get('status') in (200,304),'news.http')
                if result['status']==200:
                    headers=result.get('headers') or {}
                    content_type=headers.get('content-type','').split(';',1)[0].strip().lower()
                    require(not content_type or content_type in ('application/json','application/feed+json'),'news.content_format')
                    validate_feed(result['value'])
                else:require(request.get('has_snapshot',False),'news.schema')
                return {'scope_id':request['scope_id'],'attempt':request['attempt'],'response':result}
            except TenyError as error:
                if error.code in ('transport.offline','transport.scope_changed','job.cancelled'):raise
                last_error=error
            except (IOError,OSError,ValueError,TypeError,KeyError) as error:last_error=error
        raise last_error
    def finish(self,result=None,error=None):
        """Actor side; an old scope result cannot replace the current snapshot."""
        try:
            if result is None:
                if error:self.error=error
                return False
            require(result['scope_id']==self.scope,'news.stale_scope')
            response=result['response'];saved=self.snapshot()
            require(result['attempt']==saved.get('last_attempt_utc'),'news.stale_attempt')
            metadata=response.get('headers',{})
            feed_json=saved['feed_json'] if response['status']==304 else json_bytes(validate_feed(response['value'])).decode('utf8')
            previous=saved if response['status']==304 else {}
            with self.db.transaction() as con:
                con.execute('INSERT OR REPLACE INTO feed_state VALUES(?,?,?,?,?,?)',
                        (self.scope,metadata.get('etag',previous.get('etag')),metadata.get('last-modified',previous.get('last_modified')),result['attempt'],str(self.clock()),feed_json))
            self.error=None
            return True
        finally:self.busy=False
    def refresh(self,manual=False,online=True):
        request=self.begin(manual,online)
        if not request:return False
        try:return self.finish(self.fetch(request))
        except (TenyError,IOError,OSError,ValueError,TypeError,KeyError) as error:
            self.finish(error=error.as_dict() if isinstance(error,TenyError) else {'code':'news.schema'})
            raise
        finally:self.busy=False
    def items(self,language=None):
        items=json.loads(self.snapshot()['feed_json'])['items']
        return items if language is None else [localized(item,language) for item in items]
    def state(self):
        saved=self.snapshot()
        return {'phase':'error' if self.error else 'ready' if saved.get('last_success_utc') is not None else 'missing',
                'error':self.error,'cached':saved.get('last_success_utc') is not None}
    def unread(self):
        read={r['item_id']:r['read_revision'] for r in self.db.query('SELECT * FROM news_read WHERE scope_id=?',(self.scope,))}
        return [i for i in self.items() if i['id'] not in read or read[i['id']]!=revision(i)]
    def mark(self,item):
        with self.db.transaction() as con:con.execute('INSERT OR REPLACE INTO news_read VALUES(?,?,?)',(self.scope,item['id'],revision(item)))
