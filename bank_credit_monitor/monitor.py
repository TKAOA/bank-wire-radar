import csv, json, re, time, threading, urllib.request, urllib.error, html, os, sys, webbrowser, sqlite3
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from datetime import date, timedelta

ROOT=Path(__file__).resolve().parent
DATA=ROOT/'data'; DATA.mkdir(exist_ok=True)
CONFIG=ROOT/'config.json'
if not CONFIG.exists():
 CONFIG.write_text(json.dumps({'user_agent':'BankWireRadar/1.0 contact ak.basil@yahoo.com','year':2026,'delay_seconds':1.0,'rolling_days':30,'max_filing_documents':20000,'banks':[{'name':'Zions Bancorporation','cik':'109380'},{'name':'FirstSun Capital Bancorp','cik':'1709442'},{'name':'National Bank Holdings','cik':'1475841'},{'name':'BCB Bancorp','cik':'1228454'},{'name':'FB Financial','cik':'1649749'},{'name':'Simmons First National','cik':'90498'},{'name':'Richmond Mutual Bancorporation','cik':'1767837'}]},indent=2))
LOCK=threading.Lock(); RATE_LOCK=threading.Lock(); LAST_SEC_REQUEST=[0.0]; STATE={'running':False,'status':'Ready. Edit config.json with a real email before scanning.','processed':0,'total':0,'errors':[],'last_run':''}
HEADERS=['bank','cik','filing_date','accession','items','classification','score','evidence','amounts','filing_url','document_url','review_status']
POS=['charge-off','charged off','charge off','write-down','write down','write-off','provision for credit losses','specific reserve','material impairment','uncollectible','credit loss provision','credit losses']
FUT=['expects to','expected to','will be reflected','will recognize','determined to','estimates that','anticipated','financial results will','will adversely affect','will record','material impairment']
BAD=['monthly charge-off and delinquency statistics','monthly credit card charge-off','monthly credit-card charge-off']

def config(): return json.loads(CONFIG.read_text(encoding='utf-8'))
def fetch(url,cfg):
 req=urllib.request.Request(url,headers={'User-Agent':cfg['user_agent'],'Accept-Encoding':'identity','Accept':'application/json,text/html,*/*'})
 for attempt in range(3):
  try:
   # Global start-to-start rate limit, including retries and failures.
   with RATE_LOCK:
    interval=max(1.0,float(cfg.get('delay_seconds',1.0)))
    wait=interval-(time.monotonic()-LAST_SEC_REQUEST[0])
    if wait>0:time.sleep(wait)
    LAST_SEC_REQUEST[0]=time.monotonic()
   with urllib.request.urlopen(req,timeout=25) as r: raw=r.read(12_000_000)
   return raw
  except urllib.error.HTTPError as e:
   if e.code in (403,429): raise RuntimeError(f'EDGAR HTTP {e.code}: verify contact User-Agent / slow requests')
   if e.code>=500 and attempt<2: time.sleep(2*(attempt+1));continue
   raise
  except (TimeoutError,urllib.error.URLError):
   if attempt==2: raise
   time.sleep(2*(attempt+1))

def strip_markup(raw):
 s=raw.decode('utf-8','replace');s=re.sub(r'(?is)<(script|style|ix:header).*?</\1>',' ',s)
 s=re.sub(r'(?i)</(p|div|tr|li|br|h[1-6])\s*>','\n',s)
 s=re.sub(r'<[^>]+>',' ',s);s=html.unescape(s)
 return re.sub(r'[ \t]+',' ',s)

def extract(text):
 low=text.lower()
 if any(x in low for x in BAD): return None
 hits=[x for x in POS if x in low]
 if not hits:return None
 future=[x for x in FUT if x in low]
 # Capture sentences around strongest credit event, rather than first boilerplate mention
 snippets=[]
 for m in re.finditer(r'(?i)charge[- ]offs?|provision for credit losses|material impairments?|specific reserves?|write[- ]downs?|uncollectible',text):
  start=max(0,m.start()-180);end=min(len(text),m.end()+300)
  sample=' '.join(text[start:end].split())
  if sample not in snippets:snippets.append(sample)
  if len(snippets)>=3:break
 amounts=list(dict.fromkeys(re.findall(r'\$\s?\d[\d,.]*(?:\s?(?:million|billion|thousand))?', ' '.join(snippets),re.I)))[:12]
 score=min(100,20+min(25,len(hits)*5)+(25 if future else 0)+(15 if any(x in low for x in ['fraud','misrepresentation','borrower','collateral']) else 0))
 return score,' | '.join(snippets)[:1600],'; '.join(amounts),('candidate: forward-looking' if future else 'candidate: credit disclosure')

def filings_for(cik,cfg):
 cutoff=date.today()-timedelta(days=max(1,int(cfg.get('rolling_days',30)))-1)
 obj=json.loads(fetch(f'https://data.sec.gov/submissions/CIK{int(cik):010d}.json',cfg))
 arrays=[obj.get('filings',{}).get('recent',{})]
 for f in obj.get('filings',{}).get('files',[]):
  if f.get('filingTo','')>=cutoff.isoformat() and f.get('filingFrom','')<=date.today().isoformat():
   arrays.append(json.loads(fetch('https://data.sec.gov/submissions/'+f['name'],cfg)))
 for a in arrays:
  for i,form in enumerate(a.get('form',[])):
   day=a['filingDate'][i]
   if form not in ('8-K','8-K/A') or not cutoff.isoformat()<=day<=date.today().isoformat():continue
   yield day,a['accessionNumber'][i],a['primaryDocument'][i],form

DB=DATA/'filings.sqlite3'
def connect():
 c=sqlite3.connect(DB,timeout=30)
 c.execute('PRAGMA journal_mode=WAL')
 c.execute('''CREATE TABLE IF NOT EXISTS filings (accession TEXT PRIMARY KEY, bank TEXT, cik TEXT, ticker TEXT, filing_date TEXT, items TEXT, category TEXT, credit INTEGER, score INTEGER, summary TEXT, evidence TEXT, amounts TEXT, filing_url TEXT, document_url TEXT, status TEXT)''')
 c.execute('''CREATE TABLE IF NOT EXISTS banks (cik TEXT PRIMARY KEY,name TEXT,ticker TEXT,sic TEXT,source TEXT)''')
 c.execute('''CREATE TABLE IF NOT EXISTS coverage (cik TEXT PRIMARY KEY,name TEXT,ticker TEXT,sic TEXT,decision TEXT,reason TEXT,checked_at TEXT)''')
 c.commit();return c

def universe(cfg):
 'Exchange-listed candidates, SIC checked.'
 raw=json.loads(fetch('https://www.sec.gov/files/company_tickers_exchange.json',cfg))
 cols=raw['fields']; banks=[];seen=set()
 for values in raw['data']:
  row=dict(zip(cols,values));name=str(row.get('name',''));ex=str(row.get('exchange',''))
  if ex not in ('Nasdaq','NYSE','NYSE American'):continue
  # Full exchange universe: no name-based exclusion; SIC verifies banks.
  cik=str(int(row['cik']));
  if cik in seen:continue
  seen.add(cik);banks.append({'name':name,'cik':cik,'ticker':str(row.get('ticker',''))})
 for b in cfg.get('banks',[]):
  cik=str(int(b['cik']))
  if cik not in seen:banks.append({'name':b['name'],'cik':cik,'ticker':b.get('ticker','')});seen.add(cik)
 return banks

BOILER=re.compile(r'(?i)securities exchange act|pursuant to section|incorporated herein|forward-looking statements|safe harbor|exhibit index|commission file number|registrant\s telephone|not applicable|check the appropriate box|financial statements and exhibits|item 9\.01|signature|common stock, par value')
EVENTS=[
 ('credit event',r'charge[- ]offs?|specific reserve|provision for credit losses|loan impairment|material impairment|uncollectible',r'charge[- ]offs?|specific reserve|provision for credit losses|loan impairment|material impairment|uncollectible'),
 ('merger / acquisition',r'entered into (?:a |an )?(?:definitive )?(?:merger|acquisition) agreement|completed (?:the |its )?acquisition|business combination',r'merger agreement|acquisition|business combination|merger'),
 ('regulatory / legal',r'consent order|enforcement action|regulatory agreement|settlement agreement|civil money penalty',r'consent order|enforcement action|regulatory agreement|settlement|penalty'),
 ('leadership',r'appointed|resigned|retired|terminated|departure of|named .* (?:chief|president)',r'appointed|resigned|retired|terminated|departure'),
 ('capital / securities',r'subordinated notes|share repurchase|stock repurchase|public offering|private placement|issued .*shares',r'subordinated notes|share repurchase|stock repurchase|offering|issued'),
 ('earnings',r'reported (?:its )?(?:first|second|third|fourth|quarterly|annual)|net income|earnings per (?:diluted )?share|financial results',r'net income|earnings per|financial results|revenue|net interest income'),
 ('dividend',r'declared .*dividend|cash dividend',r'declared .*dividend|cash dividend'),
]

def sentences(text):
 # Keep original facts and numbers, remove markup artifacts and boilerplate.
 text=' '.join(text.split())
 parts=re.split(r'(?<=[.!?])\s+(?=[A-Z$0-9])',text)
 return [x.strip() for x in parts if 45<=len(x)<=650 and not BOILER.search(x)]

def interpret(primary,exhibit,items):
 # Evidence-first extractive brief: never manufacture facts or confuse estimates with actuals.
 # Item headings can precede boilerplate, so score every candidate sentence independently.
 primary_s=sentences(primary)
 exhibit_s=sentences(exhibit)
 all_s=primary_s+exhibit_s
 if not all_s:return ('other disclosure',0,0,'The 8-K was filed; no reliable event sentence extracted.','', '', 'needs manual review')
 credit_patterns=EVENTS[0][1]
 # Choose category from substantive sentences, not the 8-K cover sheet.
 counts=[]
 for cat,pat,_ in EVENTS:
  matches=[x for x in all_s if re.search(pat,x,re.I)]
  counts.append((sum(3 if x in primary_s else 2 for x in matches[:4]),cat))
 counts.sort(reverse=True)
 category=counts[0][1] if counts[0][0] else 'other disclosure'
 credit_hits=[x for x in all_s if re.search(credit_patterns,x,re.I)]
 credit=bool(credit_hits)
 # Prefer statements with an actual action and financial amounts over generic description.
 action=r'(?i)announced|reported|expects|estimated|determined|entered into|completed|appointed|resigned|declared|recorded|recognized|charged off|will record|intends|filed|agreed|issued|acquired'
 selected=[]
 pat=next((x[2] for x in EVENTS if x[0]==category),r'announced|reported|entered into')
 ranked=[]
 for i,st in enumerate(all_s):
  pts=3*bool(re.search(pat,st,re.I))+2*bool(re.search(action,st))+2*bool(re.search(r'\$\s?\d|\d+(?:\.\d+)?%',st))+bool(i<len(primary_s))
  if BOILER.search(st):pts-=10
  ranked.append((pts,i,st))
 for pts,i,st in sorted(ranked,key=lambda x:(-x[0],x[1])):
  if pts<3:continue
  if any(st in prev or prev in st for prev in selected):continue
  selected.append(st)
  if len(selected)==2:break
 if not selected:selected=all_s[:1]
 # Sentence is the evidence. Brief stays verbatim/extractive and attributed to company.
 summary=' '.join(selected)[:750]
 evidence=' | '.join(credit_hits[:2] if credit else selected)[:1100]
 amounts='; '.join(dict.fromkeys(re.findall(r'\$\s?\d[\d,.]*(?:\s?(?:million|billion|thousand))?',evidence,re.I)))[:350]
 prospective=bool(re.search(r'(?i)expects|estimates|anticipated|will record|may incur|plans to',evidence))
 score=min(100, (35 if credit else 10)+(20 if prospective else 0)+(20 if re.search(r'(?i)fraud|misrepresentation|default|collateral',evidence) else 0)+(10 if '2.06' in items else 0))
 status='estimated / forward-looking; review' if prospective else 'company disclosure; review'
 return category,int(credit),score,summary,evidence,amounts,status

def classify(text,items):
 cat,credit,score,summary,evidence,amounts,_=interpret(text,'',items)
 return cat,credit,score,summary,evidence,amounts

def scan():
 try:
  cfg=config();ua=cfg.get('user_agent','')
  if '@' not in ua or 'example.com' in ua:raise ValueError('open config.json and replace the placeholder with your real contact email')
  with LOCK:STATE.update(status='loading listed-company directory...',processed=0,total=0,errors=[])
  banks=universe(cfg)
  with LOCK:STATE.update(total=len(banks),status=f'using cached SIC checks where available; {len(banks)} listed companies in directory...')
  db=connect();db.execute('DELETE FROM filings WHERE filing_date < ?',((date.today()-timedelta(days=29)).isoformat(),));db.commit();maxdocs=int(cfg.get('max_filing_documents',20000));docs=0
  for bank in banks:
   if docs>=maxdocs:break
   cik=bank['cik'];name=bank['name']
   with LOCK:STATE['status']=f'checking filings / cached SIC · {STATE["processed"]+1}/{len(banks)} · {name}'
   try:
    # Use persistent SIC checkpoints for seven days; don't request 5,992 submissions again.
    cached=db.execute('SELECT sic,decision,checked_at FROM coverage WHERE cik=?',(cik,)).fetchone()
    fresh=False
    if cached and cached[1]!='error':
     try:fresh=(date.today()-date.fromisoformat(cached[2][:10])).days < max(1,int(cfg.get('universe_refresh_days',7)))
     except (ValueError,TypeError):pass
    if fresh:
     sic=cached[0]
    else:
     obj=json.loads(fetch(f'https://data.sec.gov/submissions/CIK{int(cik):010d}.json',cfg))
     sic=str(obj.get('sic',''))
    # 6021/6022/6035/6036/6099: banks and thrifts; 6712: bank holding companies.
    # SEC SIC classification is not perfect; preserve explicit seed entries.
    allowed={'6021','6022','6035','6036','6099','6712'}
    lenders={'6141','6153','6159','6162','6163'}
    seed={str(int(x['cik'])) for x in cfg.get('banks',[])}
    decision='bank' if sic in allowed or cik in seed else ('nonbank lender' if sic in lenders else 'excluded')
    reason=('seed override' if cik in seed else ('bank SIC '+sic if sic in allowed else ('nonbank lender SIC '+sic if sic in lenders else 'outside selected SICs')))
    if not fresh:
     db.execute('INSERT OR REPLACE INTO coverage VALUES (?,?,?,?,?,?,?)',(cik,name,bank['ticker'],sic,decision,reason,time.strftime('%Y-%m-%d %H:%M:%S')))
     db.commit()
    if decision=='excluded':continue
    db.execute('INSERT OR REPLACE INTO banks VALUES (?,?,?,?,?)',(cik,name,bank['ticker'],sic,'SEC ticker directory + SIC' if cik not in seed else 'seed / SEC'))
    db.commit()
    for day,acc,primary,form in filings_for(cik,cfg):
     if db.execute('SELECT 1 FROM filings WHERE accession=?',(acc,)).fetchone():continue
     if docs>=maxdocs:break
     docs+=1
     root=f'https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace("-","")}/'
     url=root+primary; text='';exhibit=''
     try:
      text=strip_markup(fetch(url,cfg))
      # Get exhibit names from index. Search exhibits for summaries and credit signals.
      idx=json.loads(fetch(root+'index.json',cfg))
      names=[x.get('name','') for x in idx.get('directory',{}).get('item',[])]
      for filename in names:
       if filename==primary or not filename.lower().endswith(('.htm','.html','.txt')):continue
       if re.search(r'(?i)(ex(?:hibit)?[-_]?99[._-]?1|earnings|pressrelease|release)',filename):
        try:
         candidate=strip_markup(fetch(root+filename,cfg))
         if len(candidate)>len(exhibit):exhibit=candidate[:200000]
        except Exception as e:
         with LOCK:STATE['errors'].append(f'{name} {acc} exhibit: {str(e)[:100]}')
      combined=text[:150000]+'\n'+exhibit
      items=', '.join(dict.fromkeys(re.findall(r'(?i)Item\s+(?:1\.01|1\.02|2\.02|2\.06|3\.01|5\.02|7\.01|8\.01)',text[:14000])))
      category,credit,score,summary,evidence,amounts,review=interpret(text[:150000],exhibit,items)
      db.execute('INSERT INTO filings VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(acc,name,cik,bank['ticker'],day,items,category,credit,score,summary,evidence,amounts,root+acc+'-index.htm',url,review))
      db.commit()
     except Exception as e:
      with LOCK:STATE['errors'].append(f'{name} {acc}: {str(e)[:120]}')
   except Exception as e:
    with LOCK:STATE['errors'].append(f'{name}: {str(e)[:120]}')
    db.execute('INSERT OR REPLACE INTO coverage VALUES (?,?,?,?,?,?,?)',(cik,name,bank['ticker'],'','error',str(e)[:300],time.strftime('%Y-%m-%d %H:%M:%S')));db.commit()
   finally:
    with LOCK:STATE['processed']+=1
  db.close()
  with LOCK:STATE['status']=f'finished · {docs} new filings examined; review errors for gaps';STATE['last_run']=time.strftime('%Y-%m-%d %H:%M:%S')
 except Exception as e:
  with LOCK:STATE['status']='stopped · '+str(e)
 finally:
  with LOCK:STATE['running']=False

def rows(kind='all',q='',limit=500):
 db=connect();where='WHERE filing_date >= ?';args=[(date.today()-timedelta(days=29)).isoformat()]
 if kind=='credit':where+=' AND credit=1'
 if kind=='nonbank lender':where+=" AND cik IN (SELECT cik FROM banks WHERE sic IN ('6141','6153','6159','6162','6163'))"
 if kind=='banks':where+=" AND cik IN (SELECT cik FROM banks WHERE sic NOT IN ('6141','6153','6159','6162','6163'))"
 if kind not in ('all','credit','nonbank lender','banks'):where+=' AND category=?';args.append(kind)
 if q:where+=' AND (bank LIKE ? OR summary LIKE ? OR evidence LIKE ? OR filing_date LIKE ?)';args.extend(['%'+q+'%']*4)
 res=[dict(zip([d[0] for d in cur.description],r)) for cur in [db.execute('SELECT * FROM filings '+where+' ORDER BY filing_date DESC, score DESC LIMIT ?',args+[limit])] for r in cur.fetchall()]
 db.close();return res

PAGE=r'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>bank wire radar</title><style>
:root{--bg:#E4DCFF;--card:#FFFFFF;--ink:#1B1340;--muted:#5E5584;--border:#1B1340;--shadow:#1B1340;--pink:#FF4FA3;--sky:#5CC8FF;--mint:#6BEBB4;--orange:#FF9A3C;--lilac:#B79CFF;--yellow:#FFD84D;--focus:#5CC8FF}*{box-sizing:border-box}body{margin:0;min-height:100vh;font-family:'Plus Jakarta Sans',system-ui,sans-serif;color:var(--ink);background-color:var(--bg);background-image:radial-gradient(var(--muted) 0.6px,transparent 0.7px);background-size:22px 22px}body.night{--bg:#15103A;--card:#221B52;--ink:#F2EEFF;--muted:#B9AFE7;--border:#7A66E8;--shadow:#0A0624;background-image:radial-gradient(#554987 0.6px,transparent 0.7px)}main{max-width:1240px;margin:auto;padding:22px 18px 80px}.surface{background:var(--card);border:2.5px solid var(--border);border-radius:20px;box-shadow:5px 5px 0 var(--shadow)}.hero{background:var(--lilac);color:#1B1340;padding:26px;display:flex;justify-content:space-between;gap:22px;flex-wrap:wrap}.hero p{max-width:650px}.hero h1{font-family:'Bricolage Grotesque',system-ui,sans-serif;font-weight:800;font-size:clamp(35px,6vw,68px);letter-spacing:-.02em;line-height:1.05;margin:5px 0 12px}.radar{display:inline-block;width:15px;height:15px;border-radius:50%;background:var(--mint);border:2px solid #1B1340;box-shadow:0 0 0 4px #6BEBB455;animation:pulse 2s infinite}.stickers{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.sticker{border:2.5px solid #1B1340;background:var(--yellow);border-radius:9px;padding:12px;box-shadow:4px 4px #1B1340;transform:rotate(-2deg);min-width:92px}.sticker:nth-child(2){background:var(--mint);transform:rotate(2deg)}.sticker:nth-child(3){background:var(--sky);transform:rotate(-1deg)}.sticker strong{display:block;font-size:26px}.toolbar,.controls{display:flex;gap:12px;flex-wrap:wrap;align-items:center;margin:22px 0}.btn,.chip{font:700 14px 'Plus Jakarta Sans',system-ui,sans-serif;color:#1B1340;border:2.5px solid #1B1340;border-radius:999px;background:var(--yellow);padding:11px 17px;box-shadow:4px 4px 0 #1B1340;cursor:pointer;transition:transform .12s,box-shadow .12s}.btn:hover,.chip:hover{transform:translate(-1px,-1px);box-shadow:5px 5px 0 #1B1340}.btn:active,.chip:active{transform:translate(3px,3px);box-shadow:none}.primary{background:var(--pink)}.chip{background:var(--card);color:var(--ink)}.chip.active{background:var(--border);color:var(--card);box-shadow:3px 3px var(--shadow)}input{background:var(--card);color:var(--ink);border:2.5px solid var(--border);border-radius:12px;padding:13px;font:600 14px system-ui;min-width:180px;flex:1}button:focus-visible,input:focus-visible,a:focus-visible{outline:3px solid var(--focus);outline-offset:3px}.status{padding:16px 20px;margin-top:20px}.muted{color:var(--muted)}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,340px),1fr));gap:18px;margin-top:18px}.card{padding:18px;border-left:12px solid var(--sky);overflow-wrap:anywhere;animation:pop .2s ease-out}.card.credit{border-left-color:var(--pink)}.card.earnings{border-left-color:var(--mint)}.card h2{font:800 20px 'Bricolage Grotesque',system-ui,sans-serif;letter-spacing:-.02em;margin:8px 0}.badge{display:inline-block;background:var(--lilac);color:#1B1340;border:2px solid #1B1340;border-radius:8px;padding:4px 8px;font-size:12px;font-weight:700;transform:rotate(-1deg)}.card p{font-size:14px;line-height:1.55}.card a{color:var(--ink);font-weight:800;text-decoration-thickness:2px}.card .links{display:flex;gap:16px;flex-wrap:wrap}.warning{background:var(--orange);color:#1B1340;padding:14px;border-radius:12px;border:2px solid #1B1340}.hidden{display:none}details{margin-top:12px}summary{cursor:pointer;font-weight:700}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:12px system-ui}.toggle{margin-left:auto}@keyframes pulse{50%{box-shadow:0 0 0 9px #6BEBB455}}@keyframes pop{from{transform:scale(.98);opacity:.6}to{transform:scale(1);opacity:1}}@media(prefers-reduced-motion:reduce){*,*:before,*:after{animation:none!important;transition:none!important}}@media(max-width:520px){main{padding:12px}.hero{padding:19px}.toolbar{align-items:stretch}.btn{flex:1}.sticker{min-width:75px}}
</style><main><section class="hero surface"><div><span class="radar" aria-hidden="true"></span> <b>bank wire radar</b><h1>30-day wire.<br>credit gets loud.</h1><p>rolling 30-day 8-k feed for listed u.s. bank parents. credit events get priority. every summary links back to the filing.</p></div><div class="stickers"><div class="sticker"><strong id="banks">0</strong><span>banks</span></div><div class="sticker"><strong id="filings">0</strong><span>filings</span></div><div class="sticker"><strong id="credit">0</strong><span>credit flags</span></div></div></section><div class="toolbar"><button type="button" class="btn primary" id="run">scan sec ↗</button><a class="btn" href="/download">export briefs ↓</a><a class="btn" href="/coverage">coverage audit ↓</a><button type="button" class="btn" id="refresh">refresh</button><button type="button" class="btn toggle" id="theme" aria-pressed="false">night mode ☾</button></div><section class="status surface" aria-live="polite"><strong id="status">ready to scan</strong><p class="muted" id="progress"></p><p class="warning">newsroom briefs quote company disclosure sentences and are not independently verified. credit flags are candidates, not confirmed preannouncements. coverage audit exports every currently exchange-listed company checked against SEC SIC; bank holding companies require editorial review.</p><details><summary>scan errors / missing coverage</summary><pre id="errors">none yet</pre></details></section><section class="status surface" style="border-left:12px solid var(--sky)"><h2 style="margin:0 0 10px;font-weight:800">sic codes we're crawling</h2><div class="stickers" style="align-items:stretch"><span class="badge">6021 · national commercial banks</span><span class="badge">6022 · state commercial banks</span><span class="badge">6035 · federal savings institutions</span><span class="badge">6036 · savings institutions, not federally chartered</span><span class="badge">6099 · deposit banking functions, nec</span><span class="badge">6712 · bank holding companies*</span></div><p class="muted">*6712 also contains nonbank holding companies. the coverage audit lists every inclusion, exclusion and SEC classification. 1 SEC request per second, including retries.</p><h3 style="margin-bottom:10px">nonbank lenders · separate feed</h3><div class="stickers"><span class="badge" style="background:var(--orange)">6141 · personal credit institutions</span><span class="badge" style="background:var(--orange)">6153 · short-term business credit institutions</span><span class="badge" style="background:var(--orange)">6159 · miscellaneous business credit institutions</span><span class="badge" style="background:var(--orange)">6162 · mortgage bankers and loan correspondents</span><span class="badge" style="background:var(--orange)">6163 · loan brokers</span></div><p class="muted">these are lenders, not deposit-taking banks by default. browse them under the nonbank lenders tab.</p></section><section class="controls"><button type="button" class="chip active" data-kind="all">last 30 days</button><button type="button" class="chip" data-kind="credit">credit alerts</button><button type="button" class="chip" data-kind="banks">banks</button><button type="button" class="chip" data-kind="nonbank lender">nonbank lenders</button><button type="button" class="chip" data-kind="earnings">earnings</button><button type="button" class="chip" data-kind="other disclosure">other</button><input id="query" aria-label="search filings" placeholder="search bank, event, date..."></section><p class="muted" id="count"></p><div class="grid" id="cards"></div></main><script>
const root=document.querySelector('main');const el=id=>root.querySelector('#'+id);let kind='all',records=[];const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));function draw(){let q=el('query').value.toLowerCase(),r=records.filter(x=>!q||[x.bank,x.summary,x.evidence,x.filing_date].some(v=>String(v||'').toLowerCase().includes(q)));el('count').textContent=r.length+' filings in the rolling 30-day feed (up to 500 loaded)';el('cards').innerHTML=r.map(x=>`<article class="surface card ${x.credit?'credit':x.category==='earnings'?'earnings':''}"><span class="badge">${esc(x.category)}</span> ${x.credit?'<span class="badge" style="background:var(--pink)">credit flag</span>':''}<h2>${esc(x.bank)}</h2><small class="muted">${esc(x.filing_date)} · ${esc(x.ticker)} · ${esc(x.items)}</small><p>${esc(x.summary)}</p>${x.credit?`<details><summary>credit evidence</summary><p>${esc(x.evidence||'no excerpt')}</p><p>${esc(x.amounts)}</p></details>`:''}<p class="links"><a href="${esc(x.filing_url)}" target="_blank" rel="noopener">open sec ↗</a><a href="${esc(x.document_url)}" target="_blank" rel="noopener">read filing ↗</a></p></article>`).join('')||'<p>nothing yet. run a scan to pull filings.</p>'}async function refresh(){try{let [s,stats,r]=await Promise.all([fetch('/status').then(r=>r.json()),fetch('/stats').then(r=>r.json()),fetch('/results?kind='+encodeURIComponent(kind)).then(r=>r.json())]);el('status').textContent=s.status;el('progress').textContent=`${s.processed} / ${s.total} companies checked · last run: ${s.last_run||'not yet'}`;el('errors').textContent=(stats.checked+' companies audited; '+stats.errors+' directory errors\n')+(s.errors.join('\n')||'no scan errors');el('run').disabled=s.running;el('banks').textContent=stats.banks;el('filings').textContent=stats.filings;el('credit').textContent=stats.credit;records=r;draw()}catch(e){el('status').textContent='local server not responding. restart the bat file.'}}el('run').addEventListener('click',async()=>{await fetch('/scan',{method:'POST'});refresh()});el('refresh').addEventListener('click',refresh);el('query').addEventListener('input',draw);root.querySelectorAll('[data-kind]').forEach(b=>b.addEventListener('click',()=>{kind=b.dataset.kind;root.querySelectorAll('[data-kind]').forEach(x=>x.classList.toggle('active',x===b));refresh()}));el('theme').addEventListener('click',()=>{let on=document.body.classList.toggle('night');el('theme').setAttribute('aria-pressed',String(on));el('theme').textContent=on?'day mode ☀':'night mode ☾'});refresh();setInterval(refresh,5000);
</script></html>'''

class Handler(BaseHTTPRequestHandler):
 def respond(self,code,body,ctype):
  self.send_response(code);self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
 def do_GET(self):
  path=urlparse(self.path).path;params=parse_qs(urlparse(self.path).query)
  if path=='/':return self.respond(200,PAGE.encode(),'text/html; charset=utf-8')
  if path=='/status':
   with LOCK:payload=json.dumps(STATE).encode()
   return self.respond(200,payload,'application/json')
  if path=='/results':return self.respond(200,json.dumps(rows(params.get('kind',['all'])[0],params.get('q',[''])[0])).encode(),'application/json')
  if path=='/stats':
   db=connect();d={'banks':db.execute("SELECT COUNT(*) FROM banks WHERE sic NOT IN ('6141','6153','6159','6162','6163')").fetchone()[0],'filings':db.execute('SELECT COUNT(*) FROM filings WHERE filing_date >= ? ',((date.today()-timedelta(days=29)).isoformat(),)).fetchone()[0],'credit':db.execute('SELECT COUNT(*) FROM filings WHERE credit=1 AND filing_date >= ?',((date.today()-timedelta(days=29)).isoformat(),)).fetchone()[0],'checked':db.execute('SELECT COUNT(*) FROM coverage').fetchone()[0],'errors':db.execute("SELECT COUNT(*) FROM coverage WHERE decision='error'").fetchone()[0]};db.close()
   return self.respond(200,json.dumps(d).encode(),'application/json')
  if path=='/coverage':
   db=connect();cur=db.execute('SELECT * FROM coverage ORDER BY decision,name');cols=[x[0] for x in cur.description];import io
   buf=io.StringIO();w=csv.writer(buf);w.writerow(cols);w.writerows(cur.fetchall());db.close()
   return self.respond(200,buf.getvalue().encode('utf-8-sig'),'text/csv; charset=utf-8')
  if path=='/download':
   db=connect();cur=db.execute('SELECT * FROM filings WHERE filing_date >= ? ORDER BY filing_date DESC',((date.today()-timedelta(days=29)).isoformat(),));cols=[x[0] for x in cur.description];import io
   buf=io.StringIO();writer=csv.writer(buf);writer.writerow(cols);writer.writerows(cur.fetchall());db.close()
   return self.respond(200,buf.getvalue().encode('utf-8-sig'),'text/csv; charset=utf-8')
  return self.respond(404,b'not found','text/plain')
 def do_POST(self):
  if self.path!='/scan':return self.respond(404,b'not found','text/plain')
  with LOCK:
   if STATE['running']:return self.respond(409,b'already scanning','text/plain')
   STATE['running']=True;STATE['status']='starting...'
  threading.Thread(target=scan,daemon=True).start();return self.respond(202,b'started','text/plain')
 def log_message(self,*args):pass
if __name__=='__main__':
 connect().close();server=ThreadingHTTPServer(('127.0.0.1',8766),Handler)
 print('open http://127.0.0.1:8766/');server.serve_forever()
