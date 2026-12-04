"""Actual actor/workers/journal lifecycle, with local fixture transfers only."""
import os,unittest
import test_loading as fixtures
from teny.image import Image

class ThumbnailRuntime(unittest.TestCase):
    setUp=fixtures.LoadingContract.setUp
    tearDown=fixtures.LoadingContract.tearDown
    start=fixtures.LoadingContract.start
    stop=fixtures.LoadingContract.stop
    job=fixtures.LoadingContract.job
    wait=fixtures.LoadingContract.wait
    def test_public_job_finishes_then_survives_shutdown_and_offline_restart(self):
        image=os.path.join(self.temp,'cover.png');Image.solid(8,6,(110,65,20,255)).save(image)
        self.actor.catalog.bundled=[{'id':'one','kind':'film','title':'One','cover':'/covers/one.png','cover_stamp':'one'}]
        self.fetch.files['https://site.test/covers/one.png?v=one']=image
        self.actor.network_config['online']=True;self.actor.startup_check=False
        result=self.actor.call('thumbnails.start');job=self.job(result['job_id'])
        self.assertEqual(job['state'],'ready',job);self.assertEqual((job['done'],job['total']),(1,1))
        state=self.actor.call('thumbnails.state');self.assertEqual(state['stored'],1);calls=list(self.fetch.calls)
        self.stop();self.fetch.online=False;self.start()
        state=self.actor.call('thumbnails.state');self.assertEqual(state['stored'],1);self.assertEqual(state['phase'],'ready')
        self.assertEqual(self.actor.call('thumbnails.start'),{'scheduled':False,'offline':True});self.assertEqual(self.fetch.calls,calls)
        self.assertTrue(self.actor.call('thumbnails.clear'));self.assertEqual(self.actor.call('thumbnails.state')['stored'],0)

if __name__=='__main__':unittest.main()
