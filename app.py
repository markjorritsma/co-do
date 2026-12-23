import os,json,sqlite3,time,secrets,hashlib,hmac,re,tempfile
from pathlib import Path
from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from http import cookies
from urllib.parse import urlparse,parse_qs
DB=os.getenv('CODO_DB',str(Path(__file__).parent/'data'/'codo.db'));PORT=int(os.getenv('CODO_PORT','8080'));STATIC=Path(__file__).parent/'static'
ADMIN=os.getenv('CODO_ADMIN_USER','admin');ADMINPW=os.getenv('CODO_ADMIN_PASSWORD','ChangeThisImmediately!');SECRET=os.getenv('CODO_SECRET','development-secret-change-me').encode();Path(DB).parent.mkdir(parents=True,exist_ok=True)
# Open a SQLite connection with row access, foreign keys and WAL journaling.
def con():
 c=sqlite3.connect(DB);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');c.execute('PRAGMA journal_mode=WAL');return c
# Salt and hash a password using PBKDF2-HMAC-SHA256.
def phash(p,s=None):
 s=s or secrets.token_hex(16);return s+'$'+hashlib.pbkdf2_hmac('sha256',p.encode(),s.encode(),240000).hex()
# Compare a supplied password with its stored salted hash.
def pcheck(p,h):
 try:s,x=h.split('$');return hmac.compare_digest(x,hashlib.pbkdf2_hmac('sha256',p.encode(),s.encode(),240000).hex())
 except:return False
# Create database tables, triggers, indexes, and apply compatible schema migrations.
def init():
 with con() as c:
  c.executescript('''CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,username TEXT UNIQUE NOT NULL,display_name TEXT NOT NULL,password_hash TEXT NOT NULL,is_admin INTEGER DEFAULT 0,active INTEGER DEFAULT 1,created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS lists(id INTEGER PRIMARY KEY,name TEXT NOT NULL,color TEXT DEFAULT '#2563eb',owner_id INTEGER NOT NULL REFERENCES users(id),archived INTEGER DEFAULT 0,created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS list_members(list_id INTEGER REFERENCES lists(id) ON DELETE CASCADE,user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,role TEXT NOT NULL CHECK(role IN('reader','member','owner')),PRIMARY KEY(list_id,user_id));
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY,list_id INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,title TEXT NOT NULL,note TEXT DEFAULT '',due TEXT,important INTEGER DEFAULT 0,completed INTEGER DEFAULT 0,completed_at INTEGER,assigned_to INTEGER REFERENCES users(id),created_by INTEGER REFERENCES users(id),completed_by INTEGER REFERENCES users(id),created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS task_user_settings(task_id INTEGER REFERENCES tasks(id) ON DELETE CASCADE,user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,my_day INTEGER DEFAULT 0,PRIMARY KEY(task_id,user_id));
CREATE TABLE IF NOT EXISTS subtasks(id INTEGER PRIMARY KEY,task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,title TEXT NOT NULL,note TEXT DEFAULT '',completed INTEGER DEFAULT 0,position INTEGER DEFAULT 0,created_by INTEGER REFERENCES users(id),created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS activity(id INTEGER PRIMARY KEY,list_id INTEGER REFERENCES lists(id) ON DELETE CASCADE,task_id INTEGER REFERENCES tasks(id) ON DELETE CASCADE,user_id INTEGER REFERENCES users(id),action TEXT NOT NULL,details TEXT DEFAULT '',created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY,user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,csrf TEXT NOT NULL,expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS user_list_order(user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,list_id INTEGER REFERENCES lists(id) ON DELETE CASCADE,position INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(user_id,list_id));
CREATE TABLE IF NOT EXISTS user_sort_preferences(user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,view_key TEXT NOT NULL,sort_mode TEXT NOT NULL,PRIMARY KEY(user_id,view_key));
CREATE TABLE IF NOT EXISTS password_recovery(user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,code_hash TEXT NOT NULL,created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS language_packs(code TEXT PRIMARY KEY,name TEXT NOT NULL,translations TEXT NOT NULL,updated_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS user_language(user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,code TEXT NOT NULL DEFAULT 'nl');
CREATE TABLE IF NOT EXISTS user_preferences(user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,autocorrect INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS change_revision(id INTEGER PRIMARY KEY CHECK(id=1),revision INTEGER NOT NULL DEFAULT 0);
INSERT OR IGNORE INTO change_revision(id,revision) VALUES(1,0);
CREATE INDEX IF NOT EXISTS idx_tasks_list ON tasks(list_id);CREATE INDEX IF NOT EXISTS idx_subtasks_task ON subtasks(task_id);''')
  # Increment a monotonic revision on every shared-data mutation, including subtasks and permissions.
  for table in ('tasks','subtasks','lists','list_members','task_user_settings'):
   for operation in ('INSERT','UPDATE','DELETE'):
    c.execute(f"CREATE TRIGGER IF NOT EXISTS rev_{table}_{operation.lower()} AFTER {operation} ON {table} BEGIN UPDATE change_revision SET revision=revision+1 WHERE id=1; END")
  cols=[r['name'] for r in c.execute('PRAGMA table_info(tasks)')]
  if 'completed_at' not in cols:c.execute('ALTER TABLE tasks ADD COLUMN completed_at INTEGER')
  if 'position' not in cols:c.execute('ALTER TABLE tasks ADD COLUMN position INTEGER NOT NULL DEFAULT 0')
  if 'deleted_at' not in cols:c.execute('ALTER TABLE tasks ADD COLUMN deleted_at INTEGER')
  lcols=[r['name'] for r in c.execute('PRAGMA table_info(lists)')]
  if 'deleted_at' not in lcols:c.execute('ALTER TABLE lists ADD COLUMN deleted_at INTEGER')
  if not c.execute('SELECT 1 FROM users').fetchone():
   n=int(time.time());u=c.execute('INSERT INTO users(username,display_name,password_hash,is_admin,created_at) VALUES(?,?,?,?,?)',(ADMIN,ADMIN,phash(ADMINPW),1,n)).lastrowid;l=c.execute('INSERT INTO lists(name,owner_id,created_at) VALUES(?,?,?)',('Taken',u,n)).lastrowid;c.execute('INSERT INTO list_members VALUES(?,?,?)',(l,u,'owner'))
# Decode a JSON request body; return an empty object for invalid input.
def data(h):
 try:return json.loads(h.rfile.read(int(h.headers.get('Content-Length','0'))) or b'{}')
 except:return {}
# Resolve the authenticated user from the session cookie and database.
def session(h):
 j=cookies.SimpleCookie(h.headers.get('Cookie'));sid=j['codo_session'].value if 'codo_session' in j else ''
 with con() as c:r=c.execute('SELECT s.*,u.username,u.display_name,u.is_admin,u.active FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.id=? AND s.expires>?',(sid,int(time.time()))).fetchone()
 return dict(r) if r and r['active'] else None
# Look up a user’s membership role for a particular list.
def access(c,uid,lid):return c.execute('SELECT role FROM list_members WHERE list_id=? AND user_id=?',(lid,uid)).fetchone()
# Return whether a list role permits editing.
def canwrite(role):return role in ('member','owner')
# Append a timestamped list/task activity record.
def activity(c,lid,tid,uid,action,details=''):c.execute('INSERT INTO activity(list_id,task_id,user_id,action,details,created_at) VALUES(?,?,?,?,?,?)',(lid,tid,uid,action,details,int(time.time())))
# HTTP request handler and its route implementations.
class H(SimpleHTTPRequestHandler):
 attempts={}
 # Write an HTTP access-log entry.
 def log_message(self,f,*a):print(self.address_string(),f%a)
 # Send a JSON HTTP response with status and optional headers.
 def out(self,x,status=200,extra=None):
  b=json.dumps(x,ensure_ascii=False).encode();self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(b)));[self.send_header(k,v) for k,v in (extra or {}).items()];self.end_headers();self.wfile.write(b)
 # Require a valid session and optionally verify the CSRF token.
 def ctx(self,csrf=False):
  s=session(self)
  if not s:self.out({'error':'Niet aangemeld'},401);return None
  if csrf and not hmac.compare_digest(self.headers.get('X-CSRF-Token',''),s['csrf']):self.out({'error':'Ongeldig CSRF-token'},403);return None
  return s
 # Route GET requests: sessions, tasks, lists, languages, exports, SSE, and static assets.
 def do_GET(self):
  p=urlparse(self.path);path=p.path
  if path=='/api/session':
   s=session(self);return self.out({'authenticated':bool(s),'user':{k:s[k] for k in ('user_id','username','display_name','is_admin')} if s else None,'csrf':s['csrf'] if s else None})
  if path.startswith('/api/'):
   s=self.ctx()
   if not s:return
   uid=s['user_id']
   if path=='/api/events':
    self.send_response(200)
    self.send_header('Content-Type','text/event-stream; charset=utf-8')
    self.send_header('Cache-Control','no-cache, no-transform')
    self.send_header('X-Accel-Buffering','no')
    self.end_headers()
    try:
     with con() as db: last=db.execute('SELECT revision FROM change_revision WHERE id=1').fetchone()['revision']
     self.wfile.write(f'event: ready\ndata: {last}\n\n'.encode());self.wfile.flush()
     for tick in range(120):
      time.sleep(1)
      # Recheck session and membership on every iteration; never send task contents.
      if not session(self):break
      with con() as db: current=db.execute('SELECT revision FROM change_revision WHERE id=1').fetchone()['revision']
      if current!=last:
       last=current;self.wfile.write(f'event: changed\ndata: {current}\n\n'.encode());self.wfile.flush()
      elif tick%15==0:
       self.wfile.write(b': keepalive\n\n');self.wfile.flush()
    except (BrokenPipeError,ConnectionResetError,OSError):pass
    return
   with con() as c:
    if path=='/api/data':
     lists=[dict(x) for x in c.execute('SELECT l.*,m.role,o.position,CASE WHEN (SELECT COUNT(*) FROM list_members sm WHERE sm.list_id=l.id)>1 THEN 1 ELSE 0 END AS is_shared,(SELECT COUNT(*) FROM tasks tc WHERE tc.list_id=l.id AND tc.completed=0 AND tc.deleted_at IS NULL) AS open_count FROM lists l JOIN list_members m ON m.list_id=l.id LEFT JOIN user_list_order o ON o.list_id=l.id AND o.user_id=m.user_id WHERE m.user_id=? AND l.archived=0 AND l.deleted_at IS NULL ORDER BY CASE WHEN o.position IS NULL THEN 1 ELSE 0 END,o.position,l.name',(uid,))]
     tasks=[]
     for r in c.execute('''SELECT t.*,l.name list_name,u.display_name assignee,COALESCE(us.my_day,0) my_day FROM tasks t JOIN lists l ON l.id=t.list_id JOIN list_members m ON m.list_id=t.list_id LEFT JOIN users u ON u.id=t.assigned_to LEFT JOIN task_user_settings us ON us.task_id=t.id AND us.user_id=? WHERE m.user_id=? AND t.deleted_at IS NULL AND l.deleted_at IS NULL ORDER BY t.completed,t.due IS NULL,t.due,t.updated_at DESC''',(uid,uid)):
      q=dict(r);q['subtasks']=[dict(x) for x in c.execute('SELECT * FROM subtasks WHERE task_id=? ORDER BY position,id',(q['id'],))];tasks.append(q)
     return self.out({'lists':lists,'tasks':tasks})
    if path=='/api/preferences':
     row=c.execute('SELECT autocorrect FROM user_preferences WHERE user_id=?',(uid,)).fetchone()
     return self.out({'autocorrect':bool(row['autocorrect']) if row else False})
    if path=='/api/trash':
     tasks=[dict(x) for x in c.execute('SELECT t.id,t.title,t.deleted_at,t.list_id,l.name list_name FROM tasks t JOIN lists l ON l.id=t.list_id JOIN list_members m ON m.list_id=l.id WHERE m.user_id=? AND t.deleted_at IS NOT NULL ORDER BY t.deleted_at DESC',(uid,))]
     lists=[dict(x) for x in c.execute('SELECT l.id,l.name,l.deleted_at FROM lists l JOIN list_members m ON m.list_id=l.id WHERE m.user_id=? AND l.deleted_at IS NOT NULL ORDER BY l.deleted_at DESC',(uid,))]
     return self.out({'tasks':tasks,'lists':lists})
    if path=='/api/backup.db':
     fd,tmp=tempfile.mkstemp(prefix='codo-',suffix='.db');os.close(fd)
     try:
      dst=sqlite3.connect(tmp);c.backup(dst);dst.close();b=Path(tmp).read_bytes()
      self.send_response(200);self.send_header('Content-Type','application/x-sqlite3');self.send_header('Content-Disposition','attachment; filename="codo-v2.7.5-backup.db"');self.send_header('Content-Length',str(len(b)));self.end_headers();return self.wfile.write(b)
     finally:
      try:os.unlink(tmp)
      except OSError:pass
    if path=='/api/sort-preferences':
     return self.out({r['view_key']:r['sort_mode'] for r in c.execute('SELECT view_key,sort_mode FROM user_sort_preferences WHERE user_id=?',(uid,))})
    if path=='/api/languages':
     packs=[{'code':r['code'],'name':r['name'],'custom':True} for r in c.execute('SELECT code,name FROM language_packs ORDER BY name')]
     return self.out({'languages':[{'code':'nl','name':'Nederlands','custom':False},{'code':'en','name':'English','custom':False},{'code':'de','name':'Deutsch','custom':False}]+packs,'selected':(c.execute('SELECT code FROM user_language WHERE user_id=?',(uid,)).fetchone() or {'code':'nl'})['code']})
    if path=='/api/languages/installed':
     return self.out([{'code':r['code'],'name':r['name'],'translations':json.loads(r['translations'])} for r in c.execute('SELECT code,name,translations FROM language_packs ORDER BY name')])
    if path=='/api/languages/template':
     return self.out({'language':'fr','name':'Français','translations':{}})
    if path=='/api/users':
     if not s['is_admin']:return self.out({'error':'Alleen voor beheerders'},403)
     return self.out([dict(x) for x in c.execute('SELECT id,username,display_name,is_admin,active,created_at FROM users ORDER BY display_name')])
    m=re.match(r'/api/lists/(\d+)/share-candidates$',path)
    if m:
     lid=int(m.group(1));a=access(c,uid,lid)
     if not a or a['role']!='owner':return self.out({'error':'Alleen de eigenaar kan delen'},403)
     return self.out([dict(x) for x in c.execute('SELECT id,username,display_name FROM users WHERE active=1 AND id NOT IN (SELECT user_id FROM list_members WHERE list_id=?) ORDER BY display_name',(lid,))])
    m=re.match(r'/api/lists/(\d+)/members$',path)
    if m:
     lid=int(m.group(1));a=access(c,uid,lid)
     if not a:return self.out({'error':'Geen toegang'},403)
     return self.out([dict(x) for x in c.execute('SELECT u.id,u.username,u.display_name,m.role FROM list_members m JOIN users u ON u.id=m.user_id WHERE m.list_id=?',(lid,))])
    m=re.match(r'/api/lists/(\d+)/activity$',path)
    if m:
     lid=int(m.group(1));
     if not access(c,uid,lid):return self.out({'error':'Geen toegang'},403)
     return self.out([dict(x) for x in c.execute('SELECT a.*,u.display_name FROM activity a LEFT JOIN users u ON u.id=a.user_id WHERE a.list_id=? ORDER BY a.created_at DESC LIMIT 100',(lid,))])
    m=re.match(r'/api/lists/(\d+)/export.txt$',path)
    if m:
     lid=int(m.group(1));a=access(c,uid,lid)
     if not a:return self.out({'error':'Geen toegang'},403)
     lst=c.execute('SELECT name FROM lists WHERE id=?',(lid,)).fetchone()
     if not lst:return self.out({'error':'Lijst niet gevonden'},404)
     rows=c.execute('SELECT title FROM tasks WHERE list_id=? AND completed=0 ORDER BY created_at,id',(lid,)).fetchall()
     text='\n'.join(r['title'].replace('\r',' ').replace('\n',' ') for r in rows)+'\n'
     b=text.encode('utf-8');safe=re.sub(r'[^A-Za-z0-9._-]+','_',lst['name']).strip('_') or 'codo-list'
     self.send_response(200);self.send_header('Content-Type','text/plain; charset=utf-8');self.send_header('Content-Disposition',f'attachment; filename="{safe}.txt"');self.send_header('Content-Length',str(len(b)));self.end_headers();return self.wfile.write(b)
    if path=='/api/export':
     lists=[dict(x) for x in c.execute('SELECT l.*,m.role FROM lists l JOIN list_members m ON m.list_id=l.id WHERE m.user_id=?',(uid,))];ids=[x['id'] for x in lists];out={'version':2,'lists':lists,'tasks':[]}
     for lid in ids:
      for t in c.execute('SELECT * FROM tasks WHERE list_id=?',(lid,)):
       z=dict(t);z['subtasks']=[dict(x) for x in c.execute('SELECT * FROM subtasks WHERE task_id=?',(z['id'],))];out['tasks'].append(z)
     b=json.dumps(out,ensure_ascii=False,indent=2).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Disposition','attachment; filename="co-do-v2-export.json"');self.send_header('Content-Length',str(len(b)));self.end_headers();return self.wfile.write(b)
   return self.out({'error':'Niet gevonden'},404)
  if path=='/':path='/index.html'
  f=(STATIC/path.lstrip('/')).resolve()
  if STATIC.resolve() not in f.parents:return self.send_error(403)
  if not f.exists():return self.send_error(404)
  b=f.read_bytes();typ={'.html':'text/html; charset=utf-8','.css':'text/css','.js':'text/javascript','.json':'application/json','.png':'image/png','.ico':'image/x-icon'}.get(f.suffix,'application/octet-stream');self.send_response(200);self.send_header('Content-Type',typ);self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
 # Route POST requests: authentication, settings, creation, bulk actions, and ordering.
 def do_POST(self):
  path=urlparse(self.path).path;x=data(self)
  if path=='/api/login':
   ip=self.client_address[0];now=time.time();arr=[t for t in self.attempts.get(ip,[]) if now-t<300]
   if len(arr)>=10:return self.out({'error':'Te veel pogingen; probeer later opnieuw'},429)
   with con() as c:u=c.execute('SELECT * FROM users WHERE username=? AND active=1',(str(x.get('username','')),)).fetchone()
   if not u or not pcheck(str(x.get('password','')),u['password_hash']):arr.append(now);self.attempts[ip]=arr;return self.out({'error':'Onjuiste gebruikersnaam of wachtwoord'},401)
   sid=secrets.token_urlsafe(32);csrf=secrets.token_urlsafe(24)
   with con() as c:c.execute('INSERT INTO sessions VALUES(?,?,?,?)',(sid,u['id'],csrf,int(now)+2592000))
   return self.out({'ok':1},extra={'Set-Cookie':f'codo_session={sid}; Path=/; HttpOnly; SameSite=Strict; Max-Age=2592000'})
  if path=='/api/recover-password':
   username=str(x.get('username','')).strip();code=str(x.get('recovery_code','')).strip();newpw=str(x.get('new_password',''))
   if len(newpw)<8:return self.out({'error':'Nieuw wachtwoord moet minimaal 8 tekens zijn'},400)
   with con() as c:
    row=c.execute('SELECT u.id,r.code_hash FROM users u JOIN password_recovery r ON r.user_id=u.id WHERE lower(u.username)=lower(?) AND u.active=1',(username,)).fetchone()
    if not row or not pcheck(code,row['code_hash']):return self.out({'error':'Gebruikersnaam of herstelcode is ongeldig'},400)
    c.execute('UPDATE users SET password_hash=? WHERE id=?',(phash(newpw),row['id']));c.execute('DELETE FROM password_recovery WHERE user_id=?',(row['id'],));c.execute('DELETE FROM sessions WHERE user_id=?',(row['id'],))
   return self.out({'ok':1})
  s=self.ctx(csrf=True)
  if not s:return
  uid=s['user_id'];now=int(time.time())
  with con() as c:
   if path=='/api/logout':
    j=cookies.SimpleCookie(self.headers.get('Cookie'));c.execute('DELETE FROM sessions WHERE id=?',(j['codo_session'].value if 'codo_session'in j else '',));return self.out({'ok':1},extra={'Set-Cookie':'codo_session=; Path=/; Max-Age=0'})
   if path=='/api/recovery-code':
    alphabet='ABCDEFGHJKLMNPQRSTUVWXYZ23456789';code='-'.join(''.join(secrets.choice(alphabet) for _ in range(4)) for _ in range(3))
    c.execute('INSERT INTO password_recovery(user_id,code_hash,created_at) VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET code_hash=excluded.code_hash,created_at=excluded.created_at',(uid,phash(code),now))
    return self.out({'ok':1,'recovery_code':code})
   if path=='/api/change-password':
    current=str(x.get('current_password',''));newpw=str(x.get('new_password',''))
    u=c.execute('SELECT password_hash FROM users WHERE id=?',(uid,)).fetchone()
    if not u or not pcheck(current,u['password_hash']):return self.out({'error':'Huidig wachtwoord is onjuist'},400)
    if len(newpw)<8:return self.out({'error':'Nieuw wachtwoord moet minimaal 8 tekens zijn'},400)
    if current==newpw:return self.out({'error':'Kies een ander nieuw wachtwoord'},400)
    c.execute('UPDATE users SET password_hash=? WHERE id=?',(phash(newpw),uid))
    # Other sessions are invalidated; current session stays active.
    j=cookies.SimpleCookie(self.headers.get('Cookie'));sid=j['codo_session'].value if 'codo_session' in j else ''
    c.execute('DELETE FROM sessions WHERE user_id=? AND id<>?',(uid,sid))
    return self.out({'ok':1})
   if path=='/api/preferences':
    if not isinstance(x.get('autocorrect'),bool):return self.out({'error':'Ongeldige autocorrect-instelling'},400)
    c.execute('INSERT INTO user_preferences(user_id,autocorrect) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET autocorrect=excluded.autocorrect',(uid,int(x['autocorrect'])))
    return self.out({'ok':1,'autocorrect':x['autocorrect']})
   if path=='/api/languages/select':
    code=str(x.get('language','')).lower().strip()
    allowed={'nl','en','de'}|{r['code'] for r in c.execute('SELECT code FROM language_packs')}
    if code not in allowed:return self.out({'error':'Onbekende taal'},400)
    c.execute('INSERT INTO user_language(user_id,code) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET code=excluded.code',(uid,code));c.commit()
    return self.out({'ok':1,'language':code})
   if path=='/api/languages/import':
    if not s['is_admin']:return self.out({'error':'Alleen voor beheerders'},403)
    code=str(x.get('language','')).lower().strip();name=str(x.get('name','')).strip();translations=x.get('translations')
    if not re.fullmatch(r'[a-z]{2,3}(?:-[a-z0-9]{2,8})?',code) or code in ('nl','en','de'):return self.out({'error':'Ongeldige of ingebouwde taalcode'},400)
    if not 1<=len(name)<=80 or not isinstance(translations,dict) or len(translations)>600:return self.out({'error':'Ongeldig taalbestand'},400)
    if any(not isinstance(k,str) or len(k)>160 or not isinstance(v,str) or len(v)>600 for k,v in translations.items()):return self.out({'error':'Ongeldige vertaalwaarde'},400)
    if len(json.dumps(translations,ensure_ascii=False))>150000:return self.out({'error':'Taalbestand te groot'},400)
    c.execute('INSERT INTO language_packs(code,name,translations,updated_at) VALUES(?,?,?,?) ON CONFLICT(code) DO UPDATE SET name=excluded.name,translations=excluded.translations,updated_at=excluded.updated_at',(code,name,json.dumps(translations,ensure_ascii=False),now));c.commit()
    return self.out({'ok':1,'language':code,'translated':len(translations)})
   if path=='/api/users':
    if not s['is_admin']:return self.out({'error':'Alleen voor beheerders'},403)
    if len(str(x.get('password','')))<8:return self.out({'error':'Wachtwoord moet minimaal 8 tekens zijn'},400)
    try:q=c.execute('INSERT INTO users(username,display_name,password_hash,is_admin,created_at) VALUES(?,?,?,?,?)',(x['username'].strip(),x.get('display_name',x['username']).strip(),phash(x['password']),int(bool(x.get('is_admin'))),now));return self.out({'id':q.lastrowid},201)
    except sqlite3.IntegrityError:return self.out({'error':'Gebruikersnaam bestaat al'},409)
   if path=='/api/sort-preferences':
    key=str(x.get('view_key',''));mode=str(x.get('sort_mode',''))
    allowed_modes={'created-desc','created-asc','alpha-asc','alpha-desc','completed-desc','completed-asc','manual'}
    smart={'day','assigned','important','planned','all','completed'}
    valid=False
    if key.startswith('list:'):
     try:lid=int(key.split(':',1)[1]);valid=bool(access(c,uid,lid))
     except:valid=False
    elif key.startswith('smart:') and key.split(':',1)[1] in smart:valid=True
    if not valid:return self.out({'error':'Ongeldige weergave'},400)
    if mode not in allowed_modes:return self.out({'error':'Ongeldige sortering'},400)
    c.execute('INSERT INTO user_sort_preferences(user_id,view_key,sort_mode) VALUES(?,?,?) ON CONFLICT(user_id,view_key) DO UPDATE SET sort_mode=excluded.sort_mode',(uid,key,mode))
    return self.out({'ok':1})
   if path=='/api/tasks/bulk':
    ids=x.get('task_ids',[]);action=str(x.get('action',''))
    if not isinstance(ids,list) or not ids:return self.out({'error':'Selecteer minimaal één taak'},400)
    try:ids=list(dict.fromkeys(int(i) for i in ids))
    except:return self.out({'error':'Ongeldige taak-ID'},400)
    marks=','.join('?'*len(ids));rows=[dict(r) for r in c.execute(f'SELECT * FROM tasks WHERE id IN ({marks}) AND deleted_at IS NULL',ids)]
    if len(rows)!=len(ids):return self.out({'error':'Eén of meer taken zijn niet beschikbaar'},404)
    for t in rows:
     a=access(c,uid,t['list_id'])
     if not a or not canwrite(a['role']):return self.out({'error':'Geen schrijfrechten voor één of meer taken'},403)
    if action in ('complete','reopen'):
     done=1 if action=='complete' else 0;c.executemany('UPDATE tasks SET completed=?,completed_by=?,completed_at=?,updated_at=? WHERE id=?',[(done,uid if done else None,now if done else None,now,t['id']) for t in rows])
    elif action=='delete':c.executemany('UPDATE tasks SET deleted_at=?,updated_at=? WHERE id=?',[(now,now,t['id']) for t in rows])
    elif action in ('copy','move'):
     target=int(x.get('target_list_id',0));ta=access(c,uid,target)
     if not ta or not canwrite(ta['role']):return self.out({'error':'Geen schrijfrechten voor de doellijst'},403)
     if action=='move':
      for t in rows:
       assigned=t['assigned_to'] if (not t['assigned_to'] or access(c,t['assigned_to'],target)) else None;c.execute('UPDATE tasks SET list_id=?,assigned_to=?,position=(SELECT COALESCE(MAX(position),-1)+1 FROM tasks WHERE list_id=?),updated_at=? WHERE id=?',(target,assigned,target,now,t['id']))
     else:
      for t in rows:
       assigned=t['assigned_to'] if (not t['assigned_to'] or access(c,t['assigned_to'],target)) else None
       nid=c.execute('INSERT INTO tasks(list_id,title,note,due,important,completed,completed_at,assigned_to,created_by,completed_by,created_at,updated_at,position,deleted_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,(SELECT COALESCE(MAX(position),-1)+1 FROM tasks WHERE list_id=?),NULL)',(target,t['title'],t['note'],t['due'],t['important'],t['completed'],t['completed_at'],assigned,uid,t['completed_by'],now,now,target)).lastrowid
       for q in c.execute('SELECT title,note,completed,position FROM subtasks WHERE task_id=? ORDER BY position,id',(t['id'],)).fetchall():c.execute('INSERT INTO subtasks(task_id,title,note,completed,position,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)',(nid,q['title'],q['note'],q['completed'],q['position'],uid,now,now))
    else:return self.out({'error':'Onbekende bulkactie'},400)
    for t in rows:activity(c,t['list_id'],t['id'],uid,'task_bulk_'+action,str(len(rows)))
    return self.out({'ok':1,'affected':len(rows)})
   if path=='/api/tasks/reorder':
    lid=int(x.get('list_id',0));a=access(c,uid,lid)
    if not a or not canwrite(a['role']):return self.out({'error':'Geen schrijfrechten'},403)
    ids=x.get('task_ids',[])
    if not isinstance(ids,list):return self.out({'error':'Ongeldige taakvolgorde'},400)
    try:ordered=[int(tid) for tid in ids]
    except:return self.out({'error':'Ongeldige taak-ID'},400)
    if len(ordered)!=len(set(ordered)):return self.out({'error':'Dubbele taak-ID in volgorde'},400)
    valid={r['id'] for r in c.execute('SELECT id FROM tasks WHERE list_id=? AND completed=0 AND deleted_at IS NULL',(lid,))}
    if not set(ordered).issubset(valid):return self.out({'error':'Een taak hoort niet bij deze lijst'},409)
    remaining=[r['id'] for r in c.execute('SELECT id FROM tasks WHERE list_id=? AND completed=0 AND deleted_at IS NULL AND id NOT IN ('+(','.join('?'*len(ordered)) if ordered else 'NULL')+') ORDER BY position,id',(lid,*ordered))]
    final=ordered+remaining
    c.executemany('UPDATE tasks SET position=?,updated_at=? WHERE id=?',[(pos,now,tid) for pos,tid in enumerate(final)])
    return self.out({'ok':1,'task_ids':final})
   if path=='/api/trash/restore':
    typ=str(x.get('type',''));oid=int(x.get('id',0))
    if typ=='task':
     row=c.execute('SELECT list_id FROM tasks WHERE id=? AND deleted_at IS NOT NULL',(oid,)).fetchone();a=access(c,uid,row['list_id']) if row else None
     if not a or not canwrite(a['role']):return self.out({'error':'Geen toegang'},403)
     c.execute('UPDATE tasks SET deleted_at=NULL,updated_at=? WHERE id=?',(now,oid));activity(c,row['list_id'],oid,uid,'task_restored','');return self.out({'ok':1})
    if typ=='list':
     row=c.execute('SELECT owner_id FROM lists WHERE id=? AND deleted_at IS NOT NULL',(oid,)).fetchone()
     if not row or not access(c,uid,oid):return self.out({'error':'Geen toegang'},403)
     c.execute('UPDATE lists SET deleted_at=NULL,archived=0 WHERE id=?',(oid,));return self.out({'ok':1})
    return self.out({'error':'Ongeldig prullenbakitem'},400)
   if path=='/api/lists/reorder':
    ids=x.get('list_ids',[])
    if not isinstance(ids,list):return self.out({'error':'Ongeldige lijstvolgorde'},400)
    unique=[]
    for raw in ids:
     try:lid=int(raw)
     except:return self.out({'error':'Ongeldige lijst-ID'},400)
     if lid in unique:continue
     if not access(c,uid,lid):return self.out({'error':'Geen toegang tot een lijst in de volgorde'},403)
     unique.append(lid)
    visible=[r['list_id'] for r in c.execute('SELECT m.list_id FROM list_members m JOIN lists l ON l.id=m.list_id WHERE m.user_id=? AND l.archived=0 AND l.deleted_at IS NULL',(uid,))]
    # Require all currently visible memberships so no list accidentally disappears from ordering.
    if set(unique)!=set(visible):return self.out({'error':'Lijstvolgorde is niet compleet; vernieuw de pagina en probeer opnieuw'},409)
    c.execute('DELETE FROM user_list_order WHERE user_id=?',(uid,))
    c.executemany('INSERT INTO user_list_order(user_id,list_id,position) VALUES(?,?,?)',[(uid,lid,pos) for pos,lid in enumerate(unique)])
    return self.out({'ok':1})
   if path=='/api/lists':
    name=str(x.get('name','')).strip()
    if not name:return self.out({'error':'Naam is verplicht'},400)
    lid=c.execute('INSERT INTO lists(name,color,owner_id,created_at) VALUES(?,?,?,?)',(name[:100],x.get('color','#2563eb'),uid,now)).lastrowid;c.execute('INSERT INTO list_members VALUES(?,?,?)',(lid,uid,'owner'));activity(c,lid,None,uid,'list_created',name);return self.out({'id':lid},201)
   if path=='/api/import-text':
    lid=int(x.get('list_id',0));a=access(c,uid,lid)
    if not a or not canwrite(a['role']):return self.out({'error':'Geen schrijfrechten'},403)
    lines=x.get('tasks',[])
    if not isinstance(lines,list) or len(lines)>5000:return self.out({'error':'Import bevat te veel taken'},400)
    count=0
    for raw in lines:
     title=str(raw).strip()[:300]
     if not title:continue
     tid=c.execute('INSERT INTO tasks(list_id,title,note,due,important,assigned_to,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)',(lid,title,'',None,0,None,uid,now,now)).lastrowid
     activity(c,lid,tid,uid,'task_imported',title);count+=1
    return self.out({'ok':1,'imported':count},201)
   if path=='/api/tasks':
    lid=int(x['list_id']);a=access(c,uid,lid)
    if not a or not canwrite(a['role']):return self.out({'error':'Geen schrijfrechten'},403)
    title=str(x.get('title','')).strip()
    if not title:return self.out({'error':'Titel is verplicht'},400)
    ass=x.get('assigned_to') or None
    if ass and not access(c,int(ass),lid):return self.out({'error':'Toegewezen gebruiker is geen lid'},400)
    tid=c.execute('INSERT INTO tasks(list_id,title,note,due,important,assigned_to,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)',(lid,title[:300],str(x.get('note',''))[:20000],x.get('due') or None,int(bool(x.get('important'))),ass,uid,now,now)).lastrowid
    if x.get('my_day'):c.execute('INSERT INTO task_user_settings VALUES(?,?,1)',(tid,uid))
    c.execute('UPDATE tasks SET position=(SELECT COALESCE(MAX(position),-1)+1 FROM tasks WHERE list_id=? AND id<>?) WHERE id=?',(lid,tid,tid));activity(c,lid,tid,uid,'task_created',title);return self.out({'id':tid},201)
   m=re.match(r'/api/tasks/(\d+)/subtasks$',path)
   if m:
    tid=int(m.group(1));t=c.execute('SELECT * FROM tasks WHERE id=?',(tid,)).fetchone();a=access(c,uid,t['list_id']) if t else None
    if not a or not canwrite(a['role']):return self.out({'error':'Geen schrijfrechten'},403)
    title=str(x.get('title','')).strip()
    if not title:return self.out({'error':'Titel is verplicht'},400)
    q=c.execute('INSERT INTO subtasks(task_id,title,note,position,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?)',(tid,title[:300],str(x.get('note',''))[:20000],int(x.get('position',0)),uid,now,now));activity(c,t['list_id'],tid,uid,'subtask_created',title);return self.out({'id':q.lastrowid},201)
   m=re.match(r'/api/lists/(\d+)/members$',path)
   if m:
    lid=int(m.group(1));a=access(c,uid,lid)
    if not a or a['role']!='owner':return self.out({'error':'Alleen de eigenaar kan delen'},403)
    target=c.execute('SELECT id FROM users WHERE username=? AND active=1',(x.get('username',''),)).fetchone()
    if not target:return self.out({'error':'Gebruiker niet gevonden'},404)
    role=x.get('role','member');role=role if role in ('reader','member') else 'member';c.execute('INSERT OR REPLACE INTO list_members VALUES(?,?,?)',(lid,target['id'],role));activity(c,lid,None,uid,'member_added',x.get('username',''));return self.out({'ok':1})
  return self.out({'error':'Niet gevonden'},404)
 # Route PATCH requests for list, task, subtask, member, and user updates.
 def do_PATCH(self):
  s=self.ctx(csrf=True)
  if not s:return
  uid=s['user_id'];path=urlparse(self.path).path;x=data(self);now=int(time.time())
  with con() as c:
   m=re.match(r'/api/lists/(\d+)/members/(\d+)$',path)
   if m:
    lid,target=int(m.group(1)),int(m.group(2));a=access(c,uid,lid)
    if not a or a['role']!='owner':return self.out({'error':'Alleen de eigenaar kan toegangsrechten wijzigen'},403)
    lst=c.execute('SELECT owner_id FROM lists WHERE id=?',(lid,)).fetchone()
    if not lst:return self.out({'error':'Lijst niet gevonden'},404)
    if target==lst['owner_id']:return self.out({'error':'De eigenaar kan hier niet worden gewijzigd'},400)
    if not access(c,target,lid):return self.out({'error':'Gebruiker heeft geen toegang tot deze lijst'},404)
    role=str(x.get('role',''))
    if role not in ('member','reader'):return self.out({'error':'Ongeldige rol'},400)
    c.execute('UPDATE list_members SET role=? WHERE list_id=? AND user_id=?',(role,lid,target));activity(c,lid,None,uid,'member_role_changed',f'{target}:{role}');return self.out({'ok':1,'role':role})
   m=re.match(r'/api/lists/(\d+)$',path)
   if m:
    lid=int(m.group(1));a=access(c,uid,lid)
    if not a or a['role']!='owner':return self.out({'error':'Alleen de eigenaar kan de lijst hernoemen'},403)
    name=str(x.get('name','')).strip()
    if not name:return self.out({'error':'Naam is verplicht'},400)
    name=name[:100];c.execute('UPDATE lists SET name=? WHERE id=?',(name,lid));activity(c,lid,None,uid,'list_renamed',name);return self.out({'ok':1,'name':name})
   m=re.match(r'/api/tasks/(\d+)$',path)
   if m:
    tid=int(m.group(1));t=c.execute('SELECT * FROM tasks WHERE id=?',(tid,)).fetchone();a=access(c,uid,t['list_id']) if t else None
    if not a or not canwrite(a['role']):return self.out({'error':'Geen schrijfrechten'},403)
    if 'my_day' in x:c.execute('INSERT INTO task_user_settings(task_id,user_id,my_day) VALUES(?,?,?) ON CONFLICT(task_id,user_id) DO UPDATE SET my_day=excluded.my_day',(tid,uid,int(bool(x.pop('my_day')))))
    allowed={'title','note','due','important','completed','assigned_to'};ks=[k for k in x if k in allowed]
    if 'assigned_to' in ks and x.get('assigned_to') and not access(c,int(x['assigned_to']),t['list_id']):return self.out({'error':'Toegewezen gebruiker is geen lid'},400)
    if ks:
     vals=[int(bool(x[k])) if k in ('important','completed') else (x[k] or None if k in ('due','assigned_to') else x[k]) for k in ks];extra=''
     if 'completed' in ks:extra=',completed_by=?,completed_at=?';vals.extend([uid if x['completed'] else None,now if x['completed'] else None])
     c.execute('UPDATE tasks SET '+','.join(k+'=?' for k in ks)+extra+',updated_at=? WHERE id=?',vals+[now,tid]);activity(c,t['list_id'],tid,uid,'task_updated',','.join(ks))
    return self.out({'ok':1})
   m=re.match(r'/api/subtasks/(\d+)$',path)
   if m:
    sid=int(m.group(1));z=c.execute('SELECT s.*,t.list_id FROM subtasks s JOIN tasks t ON t.id=s.task_id WHERE s.id=?',(sid,)).fetchone();a=access(c,uid,z['list_id']) if z else None
    if not a or not canwrite(a['role']):return self.out({'error':'Geen schrijfrechten'},403)
    allowed={'title','note','completed','position'};ks=[k for k in x if k in allowed];vals=[int(bool(x[k])) if k=='completed' else x[k] for k in ks]
    if ks:c.execute('UPDATE subtasks SET '+','.join(k+'=?' for k in ks)+',updated_at=? WHERE id=?',vals+[now,sid]);activity(c,z['list_id'],z['task_id'],uid,'subtask_updated',','.join(ks))
    return self.out({'ok':1})
   m=re.match(r'/api/users/(\d+)$',path)
   if m:
    if not s['is_admin']:return self.out({'error':'Alleen voor beheerders'},403)
    target=int(m.group(1));allowed={'display_name','active','is_admin'};ks=[k for k in x if k in allowed];vals=[int(bool(x[k])) if k in ('active','is_admin') else x[k] for k in ks]
    if 'password' in x:
     if len(x['password'])<8:return self.out({'error':'Wachtwoord moet minimaal 8 tekens zijn'},400)
     ks.append('password_hash');vals.append(phash(x['password']))
    if ks:c.execute('UPDATE users SET '+','.join(k+'=?' for k in ks)+' WHERE id=?',vals+[target])
    return self.out({'ok':1})
  return self.out({'error':'Niet gevonden'},404)
 # Route DELETE requests for users, list memberships, lists, tasks, and trash.
 def do_DELETE(self):
  s=self.ctx(csrf=True)
  if not s:return
  uid=s['user_id'];path=urlparse(self.path).path
  with con() as c:
   m=re.fullmatch(r'/api/languages/([a-z]{2,3}(?:-[a-z0-9]{2,8})?)',path)
   if m:
    if not s['is_admin']:return self.out({'error':'Alleen voor beheerders'},403)
    code=m.group(1)
    if not c.execute('SELECT 1 FROM language_packs WHERE code=?',(code,)).fetchone():return self.out({'error':'Taal niet gevonden'},404)
    c.execute('DELETE FROM language_packs WHERE code=?',(code,));c.execute("UPDATE user_language SET code='nl' WHERE code=?",(code,));c.commit()
    return self.out({'ok':1})
   m=re.match(r'/api/users/(\d+)$',path)
   if m:
    if not s['is_admin']:return self.out({'error':'Alleen voor beheerders'},403)
    target=int(m.group(1))
    if target==uid:return self.out({'error':'Je kunt je eigen account niet verwijderen'},400)
    u=c.execute('SELECT id,username,is_admin FROM users WHERE id=?',(target,)).fetchone()
    if not u:return self.out({'error':'Gebruiker niet gevonden'},404)
    # Never remove the last active administrator.
    if u['is_admin'] and c.execute('SELECT COUNT(*) n FROM users WHERE is_admin=1 AND active=1').fetchone()['n']<=1:
     return self.out({'error':'De laatste actieve administrator kan niet worden verwijderd'},400)
    # Preserve lists and work: ownership transfers to the administrator performing deletion.
    owned=[r['id'] for r in c.execute('SELECT id FROM lists WHERE owner_id=?',(target,))]
    for lid in owned:
     c.execute('UPDATE lists SET owner_id=? WHERE id=?',(uid,lid))
     c.execute("INSERT INTO list_members(list_id,user_id,role) VALUES(?,?,'owner') ON CONFLICT(list_id,user_id) DO UPDATE SET role='owner'",(lid,uid))
    # Remove/neutralize references before deleting the account.
    c.execute('UPDATE tasks SET assigned_to=NULL WHERE assigned_to=?',(target,))
    c.execute('UPDATE tasks SET created_by=NULL WHERE created_by=?',(target,))
    c.execute('UPDATE tasks SET completed_by=NULL WHERE completed_by=?',(target,))
    c.execute('UPDATE subtasks SET created_by=NULL WHERE created_by=?',(target,))
    c.execute('UPDATE activity SET user_id=NULL WHERE user_id=?',(target,))
    # Explicit cleanup also works if an older database lacks cascading constraints.
    for table in ('sessions','task_user_settings','list_members','user_preferences'):
     c.execute(f'DELETE FROM {table} WHERE user_id=?',(target,))
    for table in ('user_list_order','user_sort_preferences'):
     try:c.execute(f'DELETE FROM {table} WHERE user_id=?',(target,))
     except sqlite3.OperationalError:pass
    c.execute('DELETE FROM users WHERE id=?',(target,))
    if c.execute('SELECT 1 FROM users WHERE id=?',(target,)).fetchone():
     return self.out({'error':'Gebruiker kon niet worden verwijderd'},500)
    return self.out({'ok':1,'deleted_user_id':target,'transferred_lists':len(owned)})
   m=re.match(r'/api/lists/(\d+)/members/(\d+)$',path)
   if m:
    lid,target=int(m.group(1)),int(m.group(2));a=access(c,uid,lid)
    if not a or a['role']!='owner':return self.out({'error':'Alleen de eigenaar kan stoppen met delen'},403)
    lst=c.execute('SELECT owner_id FROM lists WHERE id=?',(lid,)).fetchone()
    if not lst:return self.out({'error':'Lijst niet gevonden'},404)
    if target==uid or target==lst['owner_id']:return self.out({'error':'Gebruik Lijst verwijderen om zelf een gedeelde lijst te verlaten'},400)
    if not access(c,target,lid):return self.out({'error':'Gebruiker heeft geen toegang tot deze lijst'},404)
    c.execute('UPDATE tasks SET assigned_to=NULL WHERE list_id=? AND assigned_to=?',(lid,target))
    c.execute('DELETE FROM list_members WHERE list_id=? AND user_id=?',(lid,target))
    try:c.execute('DELETE FROM user_list_order WHERE user_id=? AND list_id=?',(target,lid))
    except sqlite3.OperationalError:pass
    try:c.execute('DELETE FROM user_sort_preferences WHERE user_id=? AND view_key=?',(target,f'list:{lid}'))
    except sqlite3.OperationalError:pass
    activity(c,lid,None,uid,'member_removed',str(target))
    return self.out({'ok':1})
   m=re.match(r'/api/lists/(\d+)$',path)
   if m:
    lid=int(m.group(1));membership=access(c,uid,lid)
    if not membership:return self.out({'error':'Geen toegang tot deze lijst'},403)
    lst=c.execute('SELECT id,name,owner_id FROM lists WHERE id=?',(lid,)).fetchone()
    if not lst:return self.out({'error':'Lijst niet gevonden'},404)
    members=[dict(r) for r in c.execute("SELECT user_id,role FROM list_members WHERE list_id=? ORDER BY CASE role WHEN 'owner' THEN 0 WHEN 'member' THEN 1 ELSE 2 END,user_id",(lid,))]
    if len(members)<=1:
     # Explicitly clean optional per-user tables first; list deletion then cascades tasks/subtasks/members.
     try:c.execute('DELETE FROM user_list_order WHERE list_id=?',(lid,))
     except sqlite3.OperationalError:pass
     try:c.execute('DELETE FROM user_sort_preferences WHERE view_key=?',(f'list:{lid}',))
     except sqlite3.OperationalError:pass
     c.execute('UPDATE lists SET deleted_at=?,archived=1 WHERE id=?',(int(time.time()),lid))
     return self.out({'ok':1,'mode':'trashed','list_id':lid})
    remaining=[m for m in members if m['user_id']!=uid]
    new_owner=None
    if lst['owner_id']==uid or not any(m['role']=='owner' for m in remaining):
     successor=sorted(remaining,key=lambda m:({'owner':0,'member':1,'reader':2}.get(m['role'],3),m['user_id']))[0]
     new_owner=successor['user_id']
     c.execute('UPDATE lists SET owner_id=? WHERE id=?',(new_owner,lid))
     c.execute("UPDATE list_members SET role='owner' WHERE list_id=? AND user_id=?",(lid,new_owner))
    c.execute('DELETE FROM list_members WHERE list_id=? AND user_id=?',(lid,uid))
    try:c.execute('DELETE FROM user_list_order WHERE user_id=? AND list_id=?',(uid,lid))
    except sqlite3.OperationalError:pass
    try:c.execute('DELETE FROM user_sort_preferences WHERE user_id=? AND view_key=?',(uid,f'list:{lid}'))
    except sqlite3.OperationalError:pass
    return self.out({'ok':1,'mode':'left','list_id':lid,'new_owner_id':new_owner})
   m=re.match(r'/api/lists/(\d+)/members/(\d+)$',path)
   if m:
    lid,target=int(m.group(1)),int(m.group(2));a=access(c,uid,lid)
    if not a or a['role']!='owner':return self.out({'error':'Alleen de eigenaar kan stoppen met delen'},403)
    lst=c.execute('SELECT owner_id FROM lists WHERE id=?',(lid,)).fetchone()
    if not lst:return self.out({'error':'Lijst niet gevonden'},404)
    if target==uid or target==lst['owner_id']:return self.out({'error':'Gebruik Lijst verwijderen om zelf een gedeelde lijst te verlaten'},400)
    if not access(c,target,lid):return self.out({'error':'Gebruiker heeft geen toegang tot deze lijst'},404)
    c.execute('UPDATE tasks SET assigned_to=NULL WHERE list_id=? AND assigned_to=?',(lid,target))
    c.execute('DELETE FROM list_members WHERE list_id=? AND user_id=?',(lid,target))
    try:c.execute('DELETE FROM user_list_order WHERE user_id=? AND list_id=?',(target,lid))
    except sqlite3.OperationalError:pass
    try:c.execute('DELETE FROM user_sort_preferences WHERE user_id=? AND view_key=?',(target,f'list:{lid}'))
    except sqlite3.OperationalError:pass
    activity(c,lid,None,uid,'member_removed',str(target))
    return self.out({'ok':1})
   m=re.match(r'/api/lists/(\d+)$',path)
   if m:
    lid=int(m.group(1));membership=access(c,uid,lid)
    if not membership:return self.out({'error':'Geen toegang tot deze lijst'},403)
    lst=c.execute('SELECT id,name,owner_id FROM lists WHERE id=?',(lid,)).fetchone()
    if not lst:return self.out({'error':'Lijst niet gevonden'},404)
    members=[dict(r) for r in c.execute("SELECT user_id,role FROM list_members WHERE list_id=? ORDER BY CASE role WHEN 'owner' THEN 0 WHEN 'member' THEN 1 ELSE 2 END,user_id",(lid,))]
    if len(members)<=1:
     # Explicitly clean optional per-user tables first; list deletion then cascades tasks/subtasks/members.
     try:c.execute('DELETE FROM user_list_order WHERE list_id=?',(lid,))
     except sqlite3.OperationalError:pass
     try:c.execute('DELETE FROM user_sort_preferences WHERE view_key=?',(f'list:{lid}',))
     except sqlite3.OperationalError:pass
     c.execute('DELETE FROM lists WHERE id=?',(lid,))
     return self.out({'ok':1,'mode':'deleted','list_id':lid})
    remaining=[m for m in members if m['user_id']!=uid]
    new_owner=None
    if lst['owner_id']==uid or not any(m['role']=='owner' for m in remaining):
     successor=sorted(remaining,key=lambda m:({'owner':0,'member':1,'reader':2}.get(m['role'],3),m['user_id']))[0]
     new_owner=successor['user_id']
     c.execute('UPDATE lists SET owner_id=? WHERE id=?',(new_owner,lid))
     c.execute("UPDATE list_members SET role='owner' WHERE list_id=? AND user_id=?",(lid,new_owner))
    c.execute('DELETE FROM list_members WHERE list_id=? AND user_id=?',(lid,uid))
    try:c.execute('DELETE FROM user_list_order WHERE user_id=? AND list_id=?',(uid,lid))
    except sqlite3.OperationalError:pass
    try:c.execute('DELETE FROM user_sort_preferences WHERE user_id=? AND view_key=?',(uid,f'list:{lid}'))
    except sqlite3.OperationalError:pass
    return self.out({'ok':1,'mode':'left','list_id':lid,'new_owner_id':new_owner})
   m=re.match(r'/api/trash/(task|list)/(\d+)$',path)
   if m:
    typ,oid=m.group(1),int(m.group(2))
    if typ=='task':
     row=c.execute('SELECT list_id FROM tasks WHERE id=? AND deleted_at IS NOT NULL',(oid,)).fetchone();a=access(c,uid,row['list_id']) if row else None
     if not a or not canwrite(a['role']):return self.out({'error':'Geen toegang'},403)
     c.execute('DELETE FROM tasks WHERE id=?',(oid,));return self.out({'ok':1})
    row=c.execute('SELECT owner_id FROM lists WHERE id=? AND deleted_at IS NOT NULL',(oid,)).fetchone();a=access(c,uid,oid) if row else None
    if not a or a['role']!='owner':return self.out({'error':'Alleen de eigenaar kan definitief verwijderen'},403)
    c.execute('DELETE FROM lists WHERE id=?',(oid,));return self.out({'ok':1})
   m=re.match(r'/api/tasks/(\d+)$',path)
   if m:
    t=c.execute('SELECT * FROM tasks WHERE id=?',(int(m.group(1)),)).fetchone();a=access(c,uid,t['list_id']) if t else None
    if not a or not canwrite(a['role']):return self.out({'error':'Geen schrijfrechten'},403)
    c.execute('UPDATE tasks SET deleted_at=?,updated_at=? WHERE id=?',(int(time.time()),int(time.time()),t['id']));activity(c,t['list_id'],t['id'],uid,'task_deleted',t['title']);return self.out({'ok':1,'trashed':True})
   m=re.match(r'/api/subtasks/(\d+)$',path)
   if m:
    z=c.execute('SELECT s.id,t.list_id FROM subtasks s JOIN tasks t ON t.id=s.task_id WHERE s.id=?',(int(m.group(1)),)).fetchone();a=access(c,uid,z['list_id']) if z else None
    if not a or not canwrite(a['role']):return self.out({'error':'Geen schrijfrechten'},403)
    c.execute('DELETE FROM subtasks WHERE id=?',(z['id'],));return self.out({'ok':1})
  return self.out({'error':'Niet gevonden'},404)
if __name__=='__main__':init();print(f'Co-Do v2 op http://0.0.0.0:{PORT}');ThreadingHTTPServer(('0.0.0.0',PORT),H).serve_forever()
