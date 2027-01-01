"""Run the unchanged v6 HTTP scanner and export its existing SQLite tables."""
import sys,time,json,subprocess,urllib.request,sqlite3
from pathlib import Path
ROOT=Path(__file__).resolve().parent;APP=ROOT/'bank_credit_monitor';sys.path.insert(0,str(APP))
import monitor
p=subprocess.Popen([sys.executable,'-u',str(APP/'monitor.py')],cwd=str(APP))
try:
 for _ in range(40):
  try:
   with urllib.request.urlopen('http://127.0.0.1:8766/status',timeout=3) as r:r.read()
   break
  except Exception:time.sleep(1)
 else:raise RuntimeError('v6 server failed to start')
 req=urllib.request.Request('http://127.0.0.1:8766/scan',data=b'',method='POST')
 with urllib.request.urlopen(req,timeout=10) as r:r.read()
 deadline=time.monotonic()+5*3600
 while time.monotonic()<deadline:
  with urllib.request.urlopen('http://127.0.0.1:8766/status',timeout=10) as r:status=json.load(r)
  if not status['running']:break
  time.sleep(15)
 else:raise TimeoutError('scan exceeded 5 hours')
 if status['status'].startswith('stopped'):raise RuntimeError(status['status'])
 db=sqlite3.connect(APP/'data/filings.sqlite3');db.row_factory=sqlite3.Row
 rows=[dict(r) for r in db.execute("SELECT * FROM filings WHERE filing_date >= date('now','-29 days') ORDER BY filing_date DESC,score DESC")]
 coverage=[dict(r) for r in db.execute('SELECT * FROM coverage')]
 banks={r['cik']:r['sic'] for r in db.execute('SELECT cik,sic FROM banks')}
 for r in rows:r['sic']=banks.get(r['cik'],'')
 payload={'results':rows,'coverage':coverage,'banks':len(banks),'status':status}
 (ROOT/'snapshot.json').write_text(json.dumps(payload,ensure_ascii=False),encoding='utf-8')
 print('exported',len(rows),'filings and',len(coverage),'coverage entries')
finally:p.terminate()
