import importlib.util
import json
from pathlib import Path
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import Request, urlopen
from urllib.error import HTTPError

spec = importlib.util.spec_from_file_location('serve', Path(__file__).resolve().parents[1] / 'serve.py')
serve = importlib.util.module_from_spec(spec)
spec.loader.exec_module(serve)

class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = serve.ThreadingHTTPServer(('127.0.0.1', 0), serve.Handler)
        cls.server.api_port = None
        cls.url = f'http://127.0.0.1:{cls.server.server_port}'
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
    def get(self, path, headers=None, method='GET'):
        request=Request(self.url+path,headers=headers or {},method=method)
        try:
            with urlopen(request,timeout=2) as r:return r.status,r.read()
        except HTTPError as e:return e.code,e.read()
    def test_index(self):
        status,body=self.get('/')
        self.assertEqual(status,200)
        self.assertIn(b'integration.js',body)
    def test_brand_svg(self):
        with urlopen(self.url+'/assets/mz-mark.svg', timeout=2) as response:
            self.assertEqual(response.status,200)
            self.assertEqual(response.headers.get_content_type(),'image/svg+xml')
            self.assertIn(b'<svg',response.read())
    def test_js(self):self.assertEqual(self.get('/integration.js')[0],200)
    def test_disabled_api(self):self.assertEqual(self.get('/api/v1/health')[0],503)
    def test_admin_blocked(self):self.assertEqual(self.get('/api/collect')[0],404)
    def test_write_blocked(self):self.assertEqual(self.get('/api/v1/foods',method='POST')[0],405)
    def test_foreign_origin(self):self.assertEqual(self.get('/api/v1/health',{'Origin':'https://evil.test'})[0],403)
    def test_foreign_host(self):self.assertEqual(self.get('/',{'Host':'evil.test'})[0],403)
    def test_no_listing(self):self.assertEqual(self.get('/fixtures/')[0],404)
    def test_hidden_file(self):self.assertEqual(self.get('/.env')[0],404)
    def test_no_source(self):self.assertEqual(self.get('/../serve.py')[0],404)
    def test_rankings_path_is_allowed(self):self.assertEqual(self.get('/api/v1/trends/rankings?source=instagram_graph&period=7d')[0],503)
    def test_new_detail_paths_are_allowed(self):
        for path in ('/api/v1/foods/FOOD_A/instagram-insights', '/api/v1/foods/FOOD_A/trends-explore', '/api/v1/foods/FOOD_A/trend', '/api/v1/foods/FOOD_A/search-trends',
                     '/api/v1/trends/lists?type=rising&limit=5', '/api/v1/trends/top', '/api/v1/trends/top?limit=10'):
            self.assertEqual(self.get(path)[0], 503, path)  # allowed, the API is just not running in this test
        for path in ('/api/trends-explore', '/api/gt/status', '/api/v1/foods/FOOD_A/search-trends/x', '/api/v1/foods/FOOD_A/trends-explore/x', '/api/v1/foods/FOOD_A/trend/x', '/api/v1/trends/lists/x',
                     '/api/trend-admin/overview', '/api/v1/trends/candidates', '/api/v1/trends/candidates/TERM_A/x', '/api/v1/trends/candidates/' + 'x' * 129,
                     '/api/v1/trends/candidates/TERM%2F..', '/api/v1/trends/top/x',
                     # 2026-12-14 (trend-v2.0, F06): unverified candidates are admin-only, the gateway no longer forwards their detail
                     '/api/v1/trends/candidates/TERM_0123456789abcdef0123456789abcdef'):
            self.assertEqual(self.get(path)[0], 404, path)
    def test_public_data_paths_are_allowed(self):
        for path in ('/api/v1/public-data/products?food_id=FOOD_A&match=core', '/api/v1/public-data/products/20200280351531',
                     '/api/v1/public-data/ingredients', '/api/v1/public-data/makers', '/api/v1/public-data/food-types',
                     '/api/v1/public-data/status', '/api/v1/public-data/foods/FOOD_A/analysis?match=core'):
            self.assertEqual(self.get(path)[0], 503, path)  # allowed, the API is just not running in this test
        for path in ('/api/v1/public-data', '/api/v1/public-data/products/12a', '/api/v1/public-data/products/1/x',
                     '/api/v1/public-data/foods/FOOD_A', '/api/v1/public-data/admin', '/api/v1/public-data/products/' + '1' * 21):
            self.assertEqual(self.get(path)[0], 404, path)
    def test_public_supply_path_is_allowed(self):
        # 503 = passed the allow-list, only the B8 port is missing
        self.assertEqual(self.get('/api/v1/foods/FOOD_A/public-supply')[0],503)
    def test_other_paths_stay_blocked(self):
        for path in ('/api/v1/trends/rankings/x','/api/v1/trends','/api/v1/foods/FOOD_A/public-supply/products','/api/v1/foods/'+'x'*129,
                     '/api/v1/foods/FOOD_A/../../admin','/api/admin/ops','/api/v1/foods/FOOD%2F..'):
            self.assertEqual(self.get(path)[0],404,path)


class FakeB8(BaseHTTPRequestHandler):
    """Upstream stand-in: answers by path so the proxy's forwarding can be checked."""
    def log_message(self,*args):pass
    def do_GET(self):
        self.server.seen.append((self.path,self.headers.get('Host')))
        routes={'/api/v1/foods/FOOD_A/public-supply':(200,{'data':{'state':'NOT_COLLECTED'},'meta':{'data_mode':'database'}}),
                '/api/v1/foods/FOOD_GONE':(404,{'error':{'code':'FOOD_NOT_FOUND','message':'음식을 찾을 수 없습니다.','details':[]},'meta':{}}),
                '/api/v1/foods/FOOD_BROKEN/public-supply':(503,{'error':{'code':'DATA_UNAVAILABLE','message':'x','details':[{'reason':'public_supply_record_unreadable'}]},'meta':{}}),
                '/api/v1/health':(500,'<html>trace with secrets</html>')}
        status,body=routes.get(self.path.split('?')[0],(404,'nope'))
        data=(json.dumps(body) if isinstance(body,dict) else body).encode()
        self.send_response(status);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)


class ProxyForwarding(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.upstream=ThreadingHTTPServer(('127.0.0.1',0),FakeB8);cls.upstream.seen=[]
        cls.server=serve.ThreadingHTTPServer(('127.0.0.1',0),serve.Handler);cls.server.api_port=cls.upstream.server_port
        cls.url=f'http://127.0.0.1:{cls.server.server_port}'
        cls.threads=[threading.Thread(target=s.serve_forever,daemon=True) for s in (cls.upstream,cls.server)]
        for t in cls.threads:t.start()
    @classmethod
    def tearDownClass(cls):
        for s in (cls.server,cls.upstream):s.shutdown();s.server_close()
    def get(self,path):
        try:
            with urlopen(Request(self.url+path),timeout=5) as r:return r.status,json.loads(r.read())
        except HTTPError as e:return e.code,json.loads(e.read())
    def test_public_supply_is_forwarded(self):
        status,body=self.get('/api/v1/foods/FOOD_A/public-supply')
        self.assertEqual((status,body['data']['state']),(200,'NOT_COLLECTED'))
        self.assertIn(('/api/v1/foods/FOOD_A/public-supply',f'127.0.0.1:{self.upstream.server_port}'),self.upstream.seen)
    def test_b8_error_envelope_keeps_its_code(self):
        status,body=self.get('/api/v1/foods/FOOD_GONE')
        self.assertEqual((status,body['error']['code']),(404,'FOOD_NOT_FOUND'))
        status,body=self.get('/api/v1/foods/FOOD_BROKEN/public-supply')
        self.assertEqual((status,body['error']['code'],body['error']['details'][0]['reason']),(503,'DATA_UNAVAILABLE','public_supply_record_unreadable'))
    def test_non_json_error_body_is_not_forwarded(self):
        status,body=self.get('/api/v1/health')
        self.assertEqual(status,500)
        self.assertNotIn('secrets',json.dumps(body))
        self.assertIn('B8 응답 오류',body['error']['message'])

if __name__=='__main__':unittest.main()
