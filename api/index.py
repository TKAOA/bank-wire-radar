"""Vercel read-only adapter. Original v6 monitor.py is not modified."""
import json,csv,io,sys
from pathlib import Path
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse,parse_qs
BASE=Path(__file__).resolve().parent.parent
import ast

source = (BASE / "bank_credit_monitor" / "monitor.py").read_text(
    encoding="utf-8"
)

tree = ast.parse(source)

PAGE = next(
    ast.literal_eval(node.value)
    for node in tree.body
    if isinstance(node, ast.Assign)
    and any(
        isinstance(target, ast.Name) and target.id == "PAGE"
        for target in node.targets
    )
)
SNAP=BASE/'snapshot.json'
def snapshot():
 try:return json.loads(SNAP.read_text(encoding='utf-8'))
 except (OSError,ValueError):return {'results':[],'coverage':[],'status':{'running':False,'status':'no published scan yet. run the manual github action.','processed':0,'total':0,'errors':[],'last_run':''}}
class handler(BaseHTTPRequestHandler):
 def reply(self,status,data,mime='application/json'):
  if isinstance(data,str):data=data.encode('utf-8')
  self.send_response(status);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
 def do_GET(self):
  path=urlparse(self.path).path;params=parse_qs(urlparse(self.path).query);s=snapshot();r=s.get('results',[])
  if path=='/':return self.reply(200,PAGE,'text/html; charset=utf-8')
  if path=='/status':return self.reply(200,json.dumps(s['status']))
  if path=='/stats':
   d={'banks':s.get('banks',0),'filings':len(r),'credit':sum(bool(x.get('credit')) for x in r),'checked':len(s.get('coverage',[])),'errors':sum(x.get('decision')=='error' for x in s.get('coverage',[]))}
   return self.reply(200,json.dumps(d))
  if path=='/results':
   kind=params.get('kind',['all'])[0];q=params.get('q',[''])[0].lower()
   def valid(x):
    if kind=='credit' and not x.get('credit'):return False
    if kind=='banks' and x.get('sic') in ('6141','6153','6159','6162','6163'):return False
    if kind=='nonbank lender' and x.get('sic') not in ('6141','6153','6159','6162','6163'):return False
    if kind not in ('all','credit','banks','nonbank lender') and x.get('category')!=kind:return False
    return not q or q in json.dumps(x).lower()
   return self.reply(200,json.dumps([x for x in r if valid(x)][:500]))
  if path in ('/download','/coverage'):
   records=r if path=='/download' else s.get('coverage',[]);buf=io.StringIO();fields=list(records[0]) if records else ['no_data'];w=csv.DictWriter(buf,fieldnames=fields,extrasaction='ignore');w.writeheader();w.writerows(records)
   return self.reply(200,buf.getvalue(),'text/csv; charset=utf-8')
  return self.reply(404,'not found','text/plain')
 def do_POST(self):
  return self.reply(409,'manual github actions scan only. open github > actions > run workflow.','text/plain')
