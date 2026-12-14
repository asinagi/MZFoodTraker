"""MZ web app with persistent accounts and reviews."""
import argparse
from email.message import EmailMessage
import smtplib
import ssl
import sys
from threading import Thread
from collections import deque
from contextlib import contextmanager
import hashlib
from http.cookies import SimpleCookie, CookieError
import json
import os
from pathlib import Path
import re
from ipaddress import ip_address
import secrets
import sqlite3
from threading import Lock, BoundedSemaphore
import time
from urllib.parse import urlsplit
from urllib.request import build_opener, ProxyHandler, Request

from serve import Handler, Server, NoRedirect

COOKIE = 'mz_studio_session'
TTL = 7 * 24 * 60 * 60
FOOD = re.compile(r'^FOOD_[A-Za-z0-9_-]{1,115}$')
NO = re.compile(r'^[0-9]{1,20}$')
EMAIL = re.compile(r'^[^\s@]+@[^\s@]+\.[^\s@]+$')
ORIGIN = 'https://34-64-236-178.sslip.io'
AUTH_LIMIT = BoundedSemaphore(3)
SCHEMA = '''
CREATE TABLE IF NOT EXISTS accounts (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 email TEXT NOT NULL UNIQUE,
 salt BLOB NOT NULL,
 password_hash BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS account_mode(mode TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS mail_actions (
 token_hash BLOB PRIMARY KEY,
 email TEXT NOT NULL,
 action TEXT NOT NULL CHECK(action IN ('verify','reset')),
 salt BLOB, password_hash BLOB,
 expires INTEGER NOT NULL,
 UNIQUE(email,action)
);
CREATE TABLE IF NOT EXISTS sessions (
 token_hash BLOB PRIMARY KEY,
 account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
 expires INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_expires ON sessions(expires);
CREATE TABLE IF NOT EXISTS article_saves (
 account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
 food_id TEXT NOT NULL,
 created_at INTEGER NOT NULL,
 PRIMARY KEY (account_id, food_id)
);
CREATE INDEX IF NOT EXISTS article_saves_account_date ON article_saves(account_id,created_at DESC);
CREATE TABLE IF NOT EXISTS reviews (
 account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
 food_id TEXT NOT NULL, product_a TEXT NOT NULL, product_b TEXT NOT NULL,
 name_a TEXT NOT NULL, name_b TEXT NOT NULL,
 reason TEXT NOT NULL CHECK (length(reason) BETWEEN 1 AND 300),
 updated_at INTEGER NOT NULL,
 CHECK (product_a < product_b),
 PRIMARY KEY (account_id, food_id, product_a, product_b)
);
CREATE INDEX IF NOT EXISTS reviews_account_date ON reviews(account_id,updated_at DESC);
'''

@contextmanager
def database(path):
    connection = sqlite3.connect(path, timeout=5)
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA foreign_keys=ON')
    try:
        with connection:
            yield connection
    finally:
        connection.close()

def digest(token):
    return hashlib.sha256(token.encode('ascii')).digest()

def password_hash(password, salt):
    return hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, 600_000)

class Problem(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message

def fetch_supply(food):
    request = Request(f'{ORIGIN}/api/v1/foods/{food}/public-supply', headers={'Accept':'application/json'})
    opener = build_opener(ProxyHandler({}), NoRedirect())
    with opener.open(request, timeout=8) as response:
        return json.loads(response.read(1024*1024 + 1))['data']

def product_names(food, pair):
    rows = fetch_supply(food)['recent_products']
    by_no = {str(row['report_no']): row['name'] for row in rows}
    if any(p not in by_no for p in pair):
        raise Problem(409, '최근 신고 제품 목록이 바뀌었어요. 제품을 다시 골라 주세요.')
    return [by_no[p] for p in pair]

def smtp_sender():
    host,port,user,password,sender = [os.getenv('MZ_SMTP_'+key) for key in ('HOST','PORT','USER','PASSWORD','FROM')]
    if not all((host,user,password,sender)) or port not in ('465','587'):
        raise ValueError('Hosted mode requires MZ_SMTP_HOST, MZ_SMTP_PORT (465 or 587), MZ_SMTP_USER, MZ_SMTP_PASSWORD and MZ_SMTP_FROM')
    def send(email,action,url):
        message = EmailMessage()
        title = '회원가입 인증' if action=='verify' else '비밀번호 재설정'
        message['Subject'] = '[MZ제조기] '+title
        message['From'],message['To'] = sender,email
        message.set_content(f'{title} 링크입니다. 15분 이내에 열어 주세요. 직접 요청하지 않았다면 링크를 열지 마세요.\n\n{url}')
        try:
            ctx=ssl.create_default_context()
            client = smtplib.SMTP_SSL(host,465,timeout=10,context=ctx) if port=='465' else smtplib.SMTP(host,587,timeout=10)
            with client:
                if port=='587':
                    client.starttls(context=ctx)
                client.login(user,password)
                client.send_message(message)
        except Exception:
            print('Account email delivery failed',file=sys.stderr)
    return lambda *args: Thread(target=send,args=args,daemon=True).start()

def validate_email(value):
    if not isinstance(value,str) or not value.isascii() or len(value)>254 or not EMAIL.fullmatch(value.strip()) or not re.fullmatch(r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+',value.strip()):
        raise Problem(400,'이메일 주소를 확인해 주세요.')
    return value.strip().lower()

def checked_hash(password,salt,new=False):
    if not isinstance(password,str) or not (15 if new else 1) <= len(password) <= 128 or re.search(r'[\ud800-\udfff]', password):
        raise Problem(400,'비밀번호를 15~128자로 입력해 주세요.' if new else '비밀번호를 확인해 주세요.')
    if not AUTH_LIMIT.acquire(blocking=False):
        raise Problem(429,'요청이 많아요. 잠시 뒤 다시 해 주세요.')
    try:
        return password_hash(password,salt)
    finally:
        AUTH_LIMIT.release()

class AccountHandler(Handler):
    def log_message(self,fmt,*args):
        # Never log paths, query strings, tokens or account identifiers.
        pass

    def queue_mail(self,db,email,action,salt=None,encoded=None):
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        db.execute('DELETE FROM mail_actions WHERE expires<=?',(now,))
        exists = db.execute('SELECT 1 FROM accounts WHERE email=?',(email,)).fetchone()
        if bool(exists)==(action=='reset'):
            db.execute('INSERT OR REPLACE INTO mail_actions VALUES(?,?,?,?,?,?)',
                       (digest(token),email,action,salt,encoded,now+900))
            db.commit()
            self.server.mailer(email,action,self.server.public_origin+'/#'+action+'/'+token)

    def redeem(self,db,body,action):
        self.rate_auth()
        token = body.get('token')
        invalid = Problem(400,'링크가 만료되었거나 올바르지 않아요. 다시 요청해 주세요.')
        if not self.server.mailer or not isinstance(token,str) or not re.fullmatch('[A-Za-z0-9_-]{43}',token):
            raise invalid
        db.execute('BEGIN IMMEDIATE')
        item=db.execute('SELECT * FROM mail_actions WHERE token_hash=? AND action=? AND expires>?',
                        (digest(token),action,int(time.time()))).fetchone()
        if not item:
            raise invalid
        email=item['email']
        self.rate_auth(email)
        if action=='verify' and not secrets.compare_digest(checked_hash(body.get('password'),item['salt']),item['password_hash']):
            raise Problem(403,'가입할 때 사용한 비밀번호를 확인해 주세요.')
        db.execute('DELETE FROM mail_actions WHERE email=?',(email,))
        if action=='verify':
            uid=db.execute('INSERT INTO accounts(email,salt,password_hash) VALUES(?,?,?)',
                           (email,item['salt'],item['password_hash'])).lastrowid
            return self.issue_session(db,email,uid)
        salt=secrets.token_bytes(16)
        encoded=checked_hash(body.get('password'),salt,True)
        db.execute('UPDATE accounts SET salt=?,password_hash=? WHERE email=?',(salt,encoded,email))
        db.execute('DELETE FROM sessions WHERE account_id=(SELECT id FROM accounts WHERE email=?)',(email,))

    def setup(self):
        self.request.settimeout(15)
        super().setup()

    def allowed_host(self):
        if self.server.public_origin:
            return self.headers.get('Host','').lower() == self.server.public_host
        return super().allowed_host()

    def end_headers(self):
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Referrer-Policy','strict-origin-when-cross-origin')
        self.send_header('X-Content-Type-Options','nosniff')
        super().end_headers()

    def cookie_name(self):
        return '__Host-'+COOKIE if self.server.public_origin else COOKIE

    def send_json(self, status, data=None, *, error=None, cookie=None):
        body = json.dumps({'error': {'message': error}} if error else {'data': data}, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        if cookie is not None:
            token, age = cookie
            self.send_header('Set-Cookie', f'{self.cookie_name()}={token}; Path=/; Max-Age={age}; HttpOnly; SameSite=Strict'+('; Secure' if self.server.public_origin else ''))
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        if self.headers.get_content_type() != 'application/json':
            raise Problem(415, 'JSON 요청만 받을 수 있어요.')
        try:
            length = int(self.headers.get('Content-Length','0'))
            if not 0 < length <= 4096:
                raise ValueError()
            obj = json.loads(self.rfile.read(length))
            if not isinstance(obj, dict):
                raise ValueError()
            return obj
        except (TypeError, ValueError):
            raise Problem(400, '입력 내용을 확인해 주세요.')

    def token(self):
        try:
            morsel = SimpleCookie(self.headers.get('Cookie', '')).get(self.cookie_name())
            if morsel and re.fullmatch(r'[A-Za-z0-9_-]{43}', morsel.value):
                return digest(morsel.value)
        except CookieError:
            pass
        return None

    def member(self, db):
        return db.execute('SELECT a.id, a.email FROM accounts a JOIN sessions s ON a.id=s.account_id WHERE s.token_hash=? AND s.expires>?',
                          (self.token(),int(time.time()))).fetchone()

    def rate_auth(self, email=None):
        now = time.monotonic()
        address=self.client_address[0]
        if self.server.public_origin:
            try:
                address=str(ip_address(self.headers.get('X-MZ-Client-IP','')))
            except ValueError:
                pass
        keys=[('client:'+address, 180)]
        if email:
            keys.append(('account:'+hashlib.sha256(email.encode()).hexdigest(),12))
        with self.server.auth_lock:
            buckets=self.server.auth_events
            if now-self.server.last_rate_cleanup>60:
                self.server.last_rate_cleanup=now
                for key in list(buckets):
                    if buckets[key][-1]<now-600:
                        del buckets[key]
            for key,limit in keys:
                events=buckets.get(key)
                if events:
                    while events and events[0]<now-600:
                        events.popleft()
                    if len(events)>=limit:
                        raise Problem(429,'시도가 너무 많아요. 잠시 뒤 다시 해 주세요.')
            if len(buckets)>4096:
                raise Problem(429,'요청이 많아요. 잠시 뒤 다시 해 주세요.')
            for key,_ in keys:
                buckets.setdefault(key,deque()).append(now)

    def auth(self, db, path, body):
        email, password = body.get('email'), body.get('password')
        signup = path.endswith('/signup')
        email=validate_email(email)
        self.rate_auth(email)
        record = db.execute('SELECT * FROM accounts WHERE email=?',(email,)).fetchone()
        salt = secrets.token_bytes(16) if signup or not record else record['salt']
        encoded = checked_hash(password,salt,signup)
        if signup and self.server.mailer:
            self.queue_mail(db,email,'verify',salt,encoded)
            return None,None
        if signup:
            try:
                user_id = db.execute('INSERT INTO accounts(email,salt,password_hash) VALUES(?,?,?)',(email,salt,encoded)).lastrowid
            except sqlite3.IntegrityError:
                raise Problem(409, '이미 사용하는 이메일이에요. 로그인해 주세요.')
        else:
            if not record or not secrets.compare_digest(encoded,record['password_hash']):
                raise Problem(401,'이메일 또는 비밀번호가 맞지 않아요.')
            db.execute('BEGIN IMMEDIATE')
            user_id = record['id']
            if not db.execute('SELECT 1 FROM accounts WHERE id=? AND password_hash=?',(user_id,encoded)).fetchone():
                raise Problem(401,'다시 로그인해 주세요.')
        return self.issue_session(db,email,user_id)

    def issue_session(self,db,email,user_id):
        now, token = int(time.time()), secrets.token_urlsafe(32)
        db.execute('DELETE FROM sessions WHERE expires<=? OR token_hash=?',(now,self.token()))
        db.execute('INSERT INTO sessions VALUES(?,?,?)',(digest(token),user_id,now+TTL))
        return email,token

    def account_route(self, method, path):
        expected = self.server.public_origin or f'http://{self.headers.get("Host")}'
        if not self.allowed_host() or self.headers.get('Origin', expected) != expected:
            return self.send_json(403,error='이 주소에서 열어 주세요.')
        if method == 'POST' and self.headers.get('X-MZ-Studio') != '1':
            return self.send_json(403,error='이 화면에서 다시 시도해 주세요.')
        try:
            cookie = None
            with database(self.server.db_path) as db:
                if method=='POST' and path in {'/studio-api/signup','/studio-api/login'}:
                    email, token = self.auth(db,path,self.body())
                    if token:
                        result, cookie = {'email':email}, (token,TTL)
                    else:
                        result={'email':None,'verification_required':True}
                elif method=='POST' and path=='/studio-api/verify':
                    email,token=self.redeem(db,self.body(),'verify')
                    result,cookie={'email':email},(token,TTL)
                elif method=='POST' and path=='/studio-api/request-reset':
                    self.rate_auth()
                    if not self.server.mailer:
                        raise Problem(503,'이메일 발송을 사용할 수 없어요.')
                    email=validate_email(self.body().get('email'))
                    self.rate_auth(email)
                    self.queue_mail(db,email,'reset')
                    result={'accepted':True}
                elif method=='POST' and path=='/studio-api/reset':
                    self.redeem(db,self.body(),'reset')
                    result,cookie={'reset':True},('',0)
                elif method=='POST' and path=='/studio-api/change-password':
                    body=self.body()
                    user=self.member(db)
                    if not user:
                        raise Problem(401,'로그인이 필요해요.')
                    uid,email=user['id'],user['email']
                    self.rate_auth(email)
                    record=db.execute('SELECT salt,password_hash FROM accounts WHERE id=?',(uid,)).fetchone()
                    if not record or not secrets.compare_digest(checked_hash(body.get('current'),record['salt']),record['password_hash']):
                        raise Problem(403,'현재 비밀번호가 맞지 않아요.')
                    if body.get('current')==body.get('password'):
                        raise Problem(400,'현재 비밀번호와 다른 비밀번호를 입력해 주세요.')
                    salt=secrets.token_bytes(16)
                    encoded=checked_hash(body.get('password'),salt,True)
                    db.execute('BEGIN IMMEDIATE')
                    if not self.member(db) or db.execute(
                        'UPDATE accounts SET salt=?,password_hash=? WHERE id=? AND password_hash=?',
                        (salt,encoded,uid,record['password_hash'])).rowcount!=1:
                        raise Problem(401,'다시 로그인해 주세요.')
                    db.execute('DELETE FROM sessions WHERE account_id=?',(uid,))
                    db.execute('DELETE FROM mail_actions WHERE email=?',(email,))
                    _, token=self.issue_session(db,email,uid)
                    result,cookie={'changed':True},(token,TTL)
                elif method=='POST' and path in ('/studio-api/delete-account','/studio-api/delete-review'):
                    body=self.body()
                    db.execute('BEGIN IMMEDIATE')
                    user=self.member(db)
                    if not user:
                        raise Problem(401,'로그인이 필요해요.')
                    uid=user['id']
                    if path.endswith('/delete-account'):
                        self.rate_auth(user['email'])
                        record=db.execute('SELECT * FROM accounts WHERE id=?',(uid,)).fetchone()
                        if not secrets.compare_digest(checked_hash(body.get('password'),record['salt']),record['password_hash']):
                            raise Problem(403,'비밀번호가 맞지 않아요.')
                        db.execute('DELETE FROM mail_actions WHERE email=?',(user['email'],))
                        db.execute('DELETE FROM accounts WHERE id=?',(uid,))
                        cookie=('',0)
                    else:
                        food,ids=body.get('id'),body.get('ids')
                        if not isinstance(food,str) or not FOOD.fullmatch(food) or not isinstance(ids,list) or len(ids)!=2 or not all(isinstance(i,str) and NO.fullmatch(i) for i in ids) or ids[0]==ids[1]:
                            raise Problem(400,'제품 두 개를 확인해 주세요.')
                        db.execute('DELETE FROM reviews WHERE account_id=? AND food_id=? AND product_a=? AND product_b=?',(uid,food,*sorted(ids)))
                    result={'deleted':True}
                elif method=='POST' and path=='/studio-api/logout':
                    db.execute('DELETE FROM sessions WHERE token_hash=?',(self.token(),))
                    result, cookie = {'email':None}, ('',0)
                elif method=='GET' and path=='/studio-api/session':
                    user = self.member(db)
                    result = {'email':user['email'] if user else None,'mail_enabled':bool(self.server.mailer)}
                elif path=='/studio-api/bookmarks':
                    user = self.member(db)
                    if not user:
                        raise Problem(401,'로그인이 필요해요.')
                    if method=='GET':
                        result = [r['food_id'] for r in db.execute(
                            'SELECT food_id FROM article_saves WHERE account_id=? ORDER BY created_at DESC LIMIT 100',(user['id'],))]
                    else:
                        body = self.body()
                        food, enabled = body.get('id'), body.get('enabled')
                        if not isinstance(food,str) or not FOOD.fullmatch(food) or type(enabled) is not bool:
                            raise Problem(400,'기사 정보가 올바르지 않아요.')
                        if enabled:
                            if not db.execute('SELECT 1 FROM article_saves WHERE account_id=? AND food_id=?',(user['id'],food)).fetchone():
                                try:
                                    canonical = fetch_supply(food)['food']['food_id']
                                    if canonical != food:
                                        raise ValueError()
                                except (OSError, ValueError, KeyError, TypeError):
                                    raise Problem(409,'실제 공개 메뉴를 확인하지 못했어요. 잠시 뒤 다시 시도해 주세요.')
                            db.execute('INSERT OR IGNORE INTO article_saves VALUES (?,?,?)',(user['id'],food,time.time_ns()))
                        else:
                            db.execute('DELETE FROM article_saves WHERE account_id=? AND food_id=?',(user['id'],food))
                        result = {'saved':enabled}
                elif path=='/studio-api/reviews':
                    user = self.member(db)
                    if not user:
                        raise Problem(401,'로그인이 필요해요.')
                    if method=='POST':
                        data = self.body()
                        food, ids, reason = (data.get(k) for k in ('id','ids','reason'))
                        if (not isinstance(food,str) or not FOOD.fullmatch(food) or not isinstance(ids,list) or
                            len(ids)!=2 or not all(isinstance(i,str) and NO.fullmatch(i) for i in ids) or ids[0]==ids[1] or
                            not isinstance(reason,str) or not 1 <= len(reason.strip()) <= 300):
                            raise Problem(400,'제품 두 개와 검토 이유를 확인해 주세요.')
                        pair = sorted(ids)
                        try:
                            names = self.server.lookup_products(food,pair)
                        except (OSError, ValueError, KeyError, TypeError):
                            raise Problem(502,'신고 제품을 확인하지 못했어요. 잠시 뒤 다시 시도해 주세요.')
                        db.execute('''INSERT INTO reviews VALUES(?,?,?,?,?,?,?,?)
                          ON CONFLICT(account_id,food_id,product_a,product_b) DO UPDATE SET
                          reason=excluded.reason,name_a=excluded.name_a,name_b=excluded.name_b,updated_at=excluded.updated_at''',
                          (user['id'],food,*pair,*names,reason.strip(),time.time_ns()))
                        result = {'saved':True}
                    else:
                        rows=db.execute('SELECT * FROM reviews WHERE account_id=? ORDER BY updated_at DESC LIMIT 50',(user['id'],))
                        result = [{'id':r['food_id'],'ids':[r['product_a'],r['product_b']],
                                   'names':[r['name_a'],r['name_b']],'reason':r['reason']} for r in rows]
                else:
                    raise Problem(404,'요청한 주소가 없어요.')
            return self.send_json(200,data=result,cookie=cookie)
        except Problem as error:
            return self.send_json(error.status,error=error.message)
        except sqlite3.Error:
            return self.send_json(503,error='저장소에 연결하지 못했어요. 잠시 뒤 다시 시도해 주세요.')

    def do_GET(self):
        path = urlsplit(self.path).path
        if path.startswith('/studio-api/'):
            return self.account_route('GET',path)
        if path=='/':
            self.path='/studio.html'
        super().do_GET()

    def do_POST(self):
        self.close_connection=True
        return self.account_route('POST',urlsplit(self.path).path)

def create_server(port, path, lookup=product_names, *, bind='127.0.0.1', public_origin=None, mailer=None):
    if public_origin:
        url = urlsplit(public_origin)
        if url.scheme!='https' or not url.hostname or url.username or url.password or url.path or url.query or url.fragment:
            raise ValueError('--public-origin requires an HTTPS origin without a path')
    elif mailer or not ip_address(bind).is_loopback:
        raise ValueError('Non-loopback binding requires --public-origin and a trusted HTTPS reverse proxy')

    if public_origin and mailer is None:
        mailer=smtp_sender()
    os.umask(0o077)
    path = Path(path).expanduser().resolve()
    path.parent.mkdir(parents=True,exist_ok=True)
    with database(path) as db:
        db.execute('PRAGMA journal_mode=WAL')
        db.executescript(SCHEMA)
        db.execute('BEGIN IMMEDIATE')
        mode=public_origin or 'local'
        prior=db.execute('SELECT mode FROM account_mode').fetchone()
        if prior and prior[0]!=mode or not prior and public_origin and db.execute('SELECT 1 FROM accounts').fetchone():
            raise ValueError('Use a separate database for each hosted origin and local development')
        db.execute('INSERT OR IGNORE INTO account_mode VALUES(?)',(mode,))
    server = Server((bind,port),AccountHandler)
    server.mailer = mailer
    server.public_origin = public_origin
    server.public_host = urlsplit(public_origin).netloc.lower() if public_origin else None
    server.db_path, server.api_port, server.lookup_products = path, 8030, lookup
    server.auth_lock, server.auth_events, server.last_rate_cleanup = Lock(), {}, 0
    return server

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--port',type=int,default=8110)
    cli.add_argument('--bind',default='127.0.0.1')
    cli.add_argument('--public-origin',help='Exact HTTPS origin behind your reverse proxy')
    cli.add_argument('--db',default=str(Path.home()/'.mz-studio'/'reviews.sqlite3'))
    arguments=cli.parse_args()
    with create_server(arguments.port,arguments.db,bind=arguments.bind,public_origin=arguments.public_origin) as server:
        print(f'MZ제조기: {arguments.public_origin or f"http://127.0.0.1:{server.server_port}"}/',flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
