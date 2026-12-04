"""Figure overlays use the requested language and preserve the pose contract."""
import copy,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'addons/script.module.teny.codecs/lib'))
from teny.content_language import validate,figure_poses
from teny.errors import TenyError

def figure():
    return {'language':'ru','poses':[{'id':'one','titles':{'ru':'source pose','en':'English pose'},
        'shadow':'one.png','hands':'hands.png','hands_used':['left'],'grip':'source grip','orientation':'source side'}],
        'locales':{'en':{'poses':{'one':{'grip':'English grip'}}},'fr':{'poses':{'one':{'grip':'','orientation':'French side'}}}}}

class FigureLanguage(unittest.TestCase):
    def test_partial_empty_regional_and_original_fallback_do_not_mutate_pose(self):
        source=figure();before=copy.deepcopy(source);validate(source,'figure')
        en=figure_poses(source,'en-GB')[0];fr=figure_poses(source,'fr-CA')[0];ru=figure_poses(source,'ja')[0]
        self.assertEqual((en['title'],en['grip'],en['orientation']),('English pose','English grip','source side'))
        self.assertEqual((fr['grip'],fr['orientation']),('','French side'))
        self.assertEqual((ru['title'],ru['grip'],ru['orientation']),('source pose','source grip','source side'))
        for result in (en,fr,ru):
            for key in ('id','shadow','hands','hands_used'):self.assertEqual(result[key],source['poses'][0][key])
        self.assertEqual(source,before)

    def test_unknown_pose_duplicate_tags_types_and_technical_overrides_rejected(self):
        for values in ({'en':{'poses':{'missing':{'grip':'x'}}}}, {'en':{'poses':{'one':{'grip':[]}}}},
            {'en':{'poses':{'one':{'shadow':'elsewhere.png'}}}}, {'en':{},'EN':{}}, {'en':{'setup':'x'}}):
            source=figure();source['locales']=values
            with self.subTest(locales=values),self.assertRaises(TenyError):validate(source,'figure')

if __name__=='__main__':unittest.main()
