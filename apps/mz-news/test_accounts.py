import http.cookiejar
import http.client
from pathlib import Path
import json
import sqlite3
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
import urllib.request
import urllib.error

from account_server import create_server, product_names

FOOD = 'FOOD_713c8ca555e84a759e240c6866869064'
PAIR = ['202602564578','20210371087398']
PASSWORD = 'local-test-passphrase-987'

class AccountsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)/'test.sqlite3'
        mock = patch('account_server.fetch_supply',return_value={'food':{'food_id':FOOD},'recent_products':[{'report_no':i,'name':name} for i,name in zip(PAIR,['상하이버터떡','쵸코버터떡'])]})
        mock.start()
        self.addCleanup(mock.stop)
        self.start()

    def start(self):
        self.server = create_server(0,self.path,product_names)
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        self.worker = Thread(target=self.server.serve_forever,daemon=True)
        self.worker.start()

    def stop(self):
        self.server.shutdown()
        self.worker.join()
        self.server.server_close()

    def tearDown(self):
        self.stop()
        self.tmp.cleanup()

    def client(self):
        return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def req(self, client, path, payload=None, headers=None):
        headers = headers if headers is not None else {'X-MZ-Studio':'1','Content-Type':'application/json'}
        data = json.dumps(payload).encode() if payload is not None else None
        request = urllib.request.Request(self.url+'/studio-api/'+path,data=data,headers=headers)
        try:
            response = client.open(request,timeout=12)
        except urllib.error.HTTPError as err:
            response = err
        with response:
            return response.code,json.load(response),response.headers.get('Set-Cookie','')

    def test_password_change_rotates_sessions_and_preserves_saved_articles(self):
        email='change-qa@example.invalid'
        new='replacement-test-password-2026'
        current,other,anonymous=self.client(),self.client(),self.client()
        self.assertEqual(self.req(current,'signup',{'email':email,'password':PASSWORD})[0],200)
        self.assertEqual(self.req(other,'login',{'email':email,'password':PASSWORD})[0],200)
        self.assertEqual(self.req(current,'bookmarks',{'id':FOOD,'enabled':True})[0],200)
        payload={'current':PASSWORD,'password':new}
        self.assertEqual(self.req(anonymous,'change-password',payload)[0],401)
        self.assertEqual(self.req(current,'change-password',{**payload,'current':'incorrect'})[0],403)
        self.assertEqual(self.req(current,'change-password',payload)[0],200)
        self.assertEqual(self.req(current,'session')[1]['data']['email'],email)
        self.assertIsNone(self.req(other,'session')[1]['data']['email'])
        self.assertEqual(self.req(current,'bookmarks')[1]['data'],[FOOD])
        self.assertEqual(self.req(other,'login',{'email':email,'password':PASSWORD})[0],401)
        self.assertEqual(self.req(other,'login',{'email':email,'password':new})[0],200)

    def test_accounts(self):
        a,b=self.client(),self.client()
        data={'id':FOOD,'ids':PAIR,'reason':'냉동 생지 도입 검토'}
        user={'email':'first@example.invalid','password':PASSWORD}
        other={'email':'second@example.invalid','password':PASSWORD}
        self.assertEqual(self.req(a,'reviews',data)[0],401)
        self.assertEqual(self.req(a,'signup',user,{'Content-Type':'application/json','Origin':'https://example.invalid'})[0],403)
        status,_,cookie=self.req(a,'signup',user)
        self.assertEqual(status,200)
        self.assertIn('HttpOnly',cookie)
        self.assertIn('SameSite=Strict',cookie)
        self.assertEqual(self.req(a,'reviews',{**data,'ids':[PAIR[0],PAIR[0]]})[0],400)
        self.assertEqual(self.req(a,'reviews',data)[0],200)
        self.assertEqual(self.req(b,'signup',other)[0],200)
        self.assertEqual(self.req(b,'reviews')[1]['data'],[])
        self.assertEqual(self.req(a,'bookmarks',{'id':FOOD,'enabled':True})[0],200)
        self.assertEqual(self.req(b,'bookmarks')[1]['data'],[])
        self.assertEqual(self.req(a,'bookmarks')[1]['data'],[FOOD])
        record=self.req(a,'reviews')[1]['data'][0]
        self.assertEqual(record['reason'],data['reason'])
        self.assertCountEqual(record['names'],['상하이버터떡','쵸코버터떡'])
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute('SELECT length(salt),length(password_hash) FROM accounts').fetchone(),(16,32))
        self.assertEqual(self.req(a,'logout',{})[0],200)
        self.assertEqual(self.req(a,'reviews')[0],401)
        self.stop()
        self.start()
        self.assertEqual(self.req(a,'login',{**user,'password':'incorrect-password'})[0],401)
        self.assertEqual(self.req(a,'login',user)[0],200)
        self.assertEqual(self.req(a,'reviews')[1]['data'][0]['reason'],data['reason'])
        self.assertEqual(self.req(a,'bookmarks')[1]['data'],[FOOD])
        self.assertEqual(self.req(a,'bookmarks',{'id':FOOD,'enabled':False})[0],200)
        self.assertEqual(self.req(a,'bookmarks')[1]['data'],[])

        self.assertEqual(self.req(b,'login',other)[0],200)
        self.assertEqual(self.req(b,'delete-review',data)[0],200)
        self.assertEqual(len(self.req(a,'reviews')[1]['data']),1)
        self.assertEqual(self.req(a,'delete-review',data)[0],200)
        self.assertEqual(self.req(a,'reviews')[1]['data'],[])
        self.assertEqual(self.req(a,'reviews',data)[0],200)
        self.assertEqual(self.req(a,'bookmarks',{'id':FOOD,'enabled':True})[0],200)
        self.assertEqual(self.req(a,'delete-account',{'password':'wrong'})[0],403)
        self.assertEqual(self.req(a,'delete-account',user)[0],200)
        self.assertEqual(self.req(a,'reviews')[0],401)
        self.assertEqual(self.req(b,'session')[1]['data']['email'],other['email'])
        with sqlite3.connect(self.path) as db:
            for table in ('reviews','article_saves'):
                self.assertEqual(db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)

class HostedTests(unittest.TestCase):
    def test_host_and_origin_and_secure_cookie(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'accounts.sqlite3'
            with self.assertRaises(ValueError):
                create_server(0,path,bind='0.0.0.0')
            sent=[]
            with patch.dict('os.environ',{},clear=True),self.assertRaises(ValueError):
                create_server(0,path,public_origin='https://mz.example.invalid')
            with create_server(0,path,public_origin='https://mz.example.invalid',mailer=lambda *args:sent.append(args)) as server:
                worker=Thread(target=server.serve_forever,daemon=True)
                worker.start()
                def request(method,path,host,origin=None,body=None,session=None):
                    conn=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=10)
                    headers={'Host':host,'X-MZ-Studio':'1','Content-Type':'application/json'}
                    if session: headers['Cookie']=session.split(';')[0]
                    if origin: headers['Origin']=origin
                    try:
                        conn.request(method,path,json.dumps(body) if body else None,headers)
                        resp=conn.getresponse()
                        return resp.status,resp.read(),resp.getheader('Set-Cookie')
                    finally:
                        conn.close()
                try:
                    origin='https://mz.example.invalid'
                    self.assertEqual(request('GET','/studio-api/session','other.example.invalid')[0],403)
                    user={'email':'hosted-test@example.invalid','password':PASSWORD}
                    self.assertEqual(request('POST','/studio-api/signup','mz.example.invalid','https://other.example.invalid',user)[0],403)
                    def post(action,data):
                        return request('POST','/studio-api/'+action,'mz.example.invalid',origin,data)
                    status,reply,cookie=post('signup',user)
                    self.assertIsNone(cookie)
                    self.assertEqual(json.loads(reply)['data'],{'email':None,'verification_required':True})
                    self.assertEqual(post('login',user)[0],401)
                    self.assertTrue(sent[-1][2].startswith(origin+'/#verify/'))
                    token=sent[-1][2].split('/')[-1]
                    self.assertEqual(len(token),43)
                    self.assertEqual(post('reset',{'token':token,'password':PASSWORD})[0],400)
                    self.assertEqual(post('verify',{'token':token,'password':'bad password here'})[0],403)
                    status,_,cookie=post('verify',{'token':token,'password':PASSWORD})
                    self.assertEqual(post('verify',{'token':token,'password':PASSWORD})[0],400)
                    self.assertEqual(status,200)
                    self.assertTrue(cookie.startswith('__Host-mz_studio_session='))
                    self.assertIn('; Secure',cookie)
                    self.assertIn('; HttpOnly',cookie)
                    self.assertIn('; SameSite=Strict',cookie)
                    def session():
                        return json.loads(request('GET','/studio-api/session','mz.example.invalid',origin,session=cookie)[1])['data']
                    self.assertEqual(session(),{'email':user['email'],'mail_enabled':True})
                    self.assertEqual(post('request-reset',{'email':'nobody@example.invalid'}),post('request-reset',user))
                    self.assertEqual(len(sent),2)
                    self.assertTrue(sent[-1][2].startswith(origin+'/#reset/'))
                    token=sent[-1][2].split('/')[-1]
                    with sqlite3.connect(path) as db:
                        self.assertEqual(db.execute('SELECT length(token_hash) FROM mail_actions').fetchone(),(32,))
                        db.execute('UPDATE mail_actions SET expires=1')
                    self.assertEqual(post('reset',{'token':token,'password':PASSWORD})[0],400)
                    post('request-reset',user)
                    change={'password':PASSWORD+'2','token':sent[-1][2].split('/')[-1]}
                    self.assertEqual(post('reset',change)[0],200)
                    self.assertEqual(post('reset',change)[0],400)
                    self.assertIsNone(session()['email'])
                    self.assertEqual(post('login',user)[0],401)
                    self.assertEqual(post('login',{**user,**change})[0],200)
                finally:
                    server.shutdown()
                    worker.join()

if __name__=='__main__':
    unittest.main()
