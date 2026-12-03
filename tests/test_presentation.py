import json
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from presentation import trail_class, render_properties, verified_route, poi_icon


class PresentationTests(unittest.TestCase):
    def test_asphalt_precedes_grade_without_inventing_grade(self):
        p = trail_class({'highway':'track','surface':'asphalt','colour':'red'}, [])
        self.assertEqual((p['bd_class'], p['bd_grade'], p['bd_color']), ('track_asphalt',0,'red'))
        self.assertEqual(trail_class({'highway':'track','tracktype':'grade1'}, [])['bd_class'],'track_grade1')

    def test_approved_reference_grade_and_fallback_cases(self):
        for grade in range(1,6):
            p=trail_class({'highway':'track','tracktype':f'grade{grade}'},[])
            self.assertEqual(p['bd_class'],f'track_grade{grade}')
        self.assertEqual(trail_class({'highway':'track'},[])['bd_class'],'track_unknown')
        self.assertFalse(trail_class({'highway':'track','surface':'concrete'},[])['bd_supported'])
        self.assertFalse(trail_class({'highway':'track','colour':'red;blue'},[])['bd_supported'])

    def test_local_relation_only_and_transparent_override(self):
        relation={'id':1,'tags':{'type':'route','route':'hiking','network':'lwn','osmc:symbol':'red:white:green_stripe'}}
        self.assertEqual(trail_class({'highway':'path'},[relation])['bd_color'],'green')
        self.assertEqual(trail_class({'highway':'path','colour':'transparent'},[relation])['bd_color'],'neutral')
        relation['tags']['network']='nwn'
        self.assertEqual(trail_class({'highway':'path'},[relation])['bd_color'],'neutral')

    def test_exact_trail_identity_and_current_name_required(self):
        relation={'id':282071,'tags':{'type':'route','route':'hiking','name':'שביל ישראל','osmc:symbol':'orange:orange:white_right:blue_stripe'}}
        self.assertEqual(verified_route(relation)['icon_id'],'route_israel')
        relation['id']=123
        self.assertIsNone(verified_route(relation))
        relation['id']=282071;relation['tags']['name']='different trail'
        self.assertIsNone(verified_route(relation))

    def test_poi_narrow_rules(self):
        self.assertEqual(poi_icon({'tourism':'camp_site'},'node/1'),'poi_s73')
        self.assertEqual(poi_icon({'historic':'archaeological_site'},'node/1'),'poi_s81')
        self.assertEqual(poi_icon({'tourism':'viewpoint'},'node/1'),'poi_s104')
        self.assertEqual(poi_icon({'heritage':'2','historic':'ruins'},'node/1'),'')
        self.assertEqual(poi_icon({'religion':'jewish'},'node/1'),'')

    def test_verified_override_requires_current_name(self):
        self.assertEqual(poi_icon({'name':'מצדה'},'way/32231475'),'poi_s92')
        self.assertEqual(poi_icon({'name':'different'},'way/32231475'),'')

    def test_common_road_rendering_keeps_raw_source_tags_untouched(self):
        tags={'highway':'track','tracktype':'grade2','surface':'asphalt','colour':'red','name:he':'דרך'}
        before=dict(tags);p=render_properties(tags,[],'way/1')
        self.assertEqual(tags,before)
        self.assertEqual(p['bd_class'],'track_asphalt')
        self.assertEqual(p['bd_name'],'דרך')


if __name__=='__main__':unittest.main()
