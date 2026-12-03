import sys,unittest
from pathlib import Path
from shapely.geometry import box,Point
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from collect import minzoom,label_feature,tile_properties

class VisibilityTests(unittest.TestCase):
    def test_water_overview_is_selected_from_real_geometry_size(self):
        self.assertEqual(minzoom('water',{'natural':'water'},'Polygon',box(35,31,35.1,31.1)),5)
        self.assertGreaterEqual(minzoom('water',{'natural':'water'},'Polygon',box(35,31,35.0001,31.0001)),12)
        self.assertEqual(minzoom('waterways',{'waterway':'river'},'LineString'),6)
        self.assertEqual(minzoom('waterways',{'waterway':'stream','name:he':'נחל פארן'},'LineString'),8)

    def test_common_osm_services_receive_a_real_anchor_without_changing_tags(self):
        for key,value in [('shop','supermarket'),('amenity','restaurant'),('office','government'),('healthcare','clinic')]:
            tags={key:value,'name':'Original name','description':'Original description'}
            p=tile_properties('node',1,tags,[])
            self.assertEqual(p['bd_category'],'osm_other')
            self.assertEqual(p[key],value)
            anchor=label_feature('node',1,'poi',Point(35,31),p)
            self.assertEqual(anchor['geometry']['coordinates'],[35,31])
            self.assertEqual(anchor['properties']['description'],'Original description')

    def test_country_and_city_labels_are_present_at_country_scales(self):
        self.assertEqual(minzoom('places',{'place':'city'},'Point'),5)
        self.assertEqual(minzoom('places',{'place':'town'},'Point'),7)

if __name__=='__main__':unittest.main()
