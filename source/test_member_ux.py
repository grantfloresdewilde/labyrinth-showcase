import unittest
import test_labyrinth
from labyrinth import byte_range, url

class MemberUXTest(test_labyrinth.PortalTest):
    def test_help_saved_and_js(self):
        for route,needle in [('/help',b'Find the right file'),('/saved',b'id="saved-list"'),('/portal.js',b'labyrinth.saved.v1')]:
            status,body,headers=self.request(route);self.assertEqual(status,200);self.assertIn(needle,body)
        self.assertIn("script-src 'self'",self.request('/')[2]['Content-Security-Policy'])
        self.assertIn(b'data-save="photo.png"',self.request('/file?p=photo.png')[1])
    def test_sort_link_preserves_filters(self):
        body=self.request('/search?q=frame&cat=cad&sort=size')[1]
        self.assertIn(b'q=frame&amp;cat=cad',body);self.assertIn(b'sort=size-desc',body)
        self.assertIn(b'sort=date',body)
    def test_ranges(self):
        self.add_file('large.zip',b'0123456789',0)
        for requested,expected,content in [('bytes=2-5',b'2345','bytes 2-5/10'),('bytes=8-',b'89','bytes 8-9/10'),('bytes=-3',b'789','bytes 7-9/10'),('bytes=8-100',b'89','bytes 8-9/10')]:
            status,body,headers=self.request('/download?p=large.zip',headers={'Range':requested});self.assertEqual((status,body),(206,expected));self.assertEqual(headers['Content-Range'],content);self.assertEqual(int(headers['Content-Length']),len(expected))
        for bad in ['bytes=100-','bytes=-0','bytes=3-1','bytes=0-1,3-4','bad']:
            status,body,headers=self.request('/download?p=large.zip',headers={'Range':bad});self.assertEqual(status,416);self.assertEqual(headers['Content-Range'],'bytes */10')
        self.assertEqual(self.request('/download?p=large.zip',headers={'Range':'bytes=5-','If-Range':'"unverified"'})[:2],(200,b'0123456789'))
    def test_zero_size(self):
        self.add_file('zero.zip',b'',0)
        self.assertEqual(self.request('/download?p=zero.zip')[:2],(200,b''))
        self.assertEqual(self.request('/download?p=zero.zip',headers={'Range':'bytes=0-'})[0],416)
    def test_range_not_bypass(self):
        self.assertEqual(self.request(url('/download',p='../outside.txt'),headers={'Range':'bytes=0-1'})[0],404)

# Run only new tests with reused fixture, not inherited original tests twice.
for name in dir(test_labyrinth.PortalTest):
    if name.startswith('test_'):setattr(MemberUXTest,name,None)
# unittest only collects callable test methods.
if __name__=='__main__':unittest.main()
