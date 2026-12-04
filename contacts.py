"""Corporate switchboards only, from explicitly reviewed public contact pages.

Only general clinic/office numbers are extracted (Russian landline/8-800 style).
Personal mobile numbers are intentionally not collected or stored.
"""
import csv, re, time
from html.parser import HTMLParser
from urllib.parse import urlsplit, urljoin
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.robotparser import RobotFileParser
from pathlib import Path
ROOT=Path(__file__).resolve().parent
UA='MedLoopRadar'
ROLE_PATTERNS=[('Регистратура',r'регистратур'),('Администратор',r'администратор'),('Контакт-центр',r'колл[ -]?центр|контакт[ -]?центр'),('Офис / приёмная',r'офис|приемн|приёмн'),('Запись на приём',r'запис.{0,10}(?:на|к)'),('Корпоративный номер',r'.')]
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

def fetch(url):
    with build_opener(NoRedirect()).open(Request(url,headers={'User-Agent':UA}),timeout=12) as r:
        return r.read(1_000_000).decode(r.headers.get_content_charset() or 'utf-8',errors='replace')

class TelParser(HTMLParser):
    def __init__(self): super().__init__(); self.numbers={}; self._href=''; self._buf=''; self._in_a=False
    def handle_starttag(self,tag,attrs):
        if tag!='a': return
        href=dict(attrs).get('href') or ''
        if href.lower().startswith('tel:'):
            self._href=href; self._buf=''; self._in_a=True
    def handle_data(self,data):
        if self._in_a: self._buf+=data
    def handle_endtag(self,tag):
        if tag!='a' or not self._in_a: return
        self._in_a=False; raw=self._href[4:]
        if not re.fullmatch(r'[+\d\s().-]+',raw): self._href=''; return
        digits=re.sub(r'\D','',raw)
        # Russian corporate formats: +7/8 + area code 3/4/8, never mobile 9xx.
        if len(digits)==11 and digits[0] in '78' and digits[1] in '348':
            self.numbers.setdefault('+7'+digits[1:],role_for(self._buf))
        self._href=''; self._buf=''

def role_for(text):
    t=(text or '').lower()
    for label,pat in ROLE_PATTERNS:
        if re.search(pat,t): return label
    return 'Корпоративный номер'

def numbers(page):
    p=TelParser(); p.feed(page); return sorted(p.numbers)

def details(page):
    p=TelParser(); p.feed(page); return p.numbers

def collect(url,fetcher=fetch):
    p=urlsplit(url)
    if p.scheme!='https' or not p.hostname or p.username or p.password or p.port not in (443,None) or not re.fullmatch(r'(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,63}',p.hostname): return []
    # Fail closed on robots.txt failures. No redirects, no discovery of personal profiles.
    robots=RobotFileParser(); robots.parse(fetcher(urljoin(url,'/robots.txt')).splitlines())
    if not robots.can_fetch(UA,url): return []
    return numbers(fetcher(url))

def collect_details(url,fetcher=fetch):
    p=urlsplit(url)
    if p.scheme!='https' or not p.hostname or p.username or p.password or p.port not in (443,None) or not re.fullmatch(r'(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,63}',p.hostname): return []
    robots=RobotFileParser(); robots.parse(fetcher(urljoin(url,'/robots.txt')).splitlines())
    if not robots.can_fetch(UA,url): return []
    return sorted(details(fetcher(url)).items())

def run(out, path=None):
    path=path or ROOT/'approved_contact_pages.csv'
    if not path.exists(): return 0
    rows=[]
    with path.open(encoding='utf-8-sig',newline='') as f:
        for r in csv.DictReader(f,delimiter=';'):
            if r.get('approved','').strip().lower()!='yes' or not r.get('company') or not r.get('url'): continue
            try:
                for role,n in collect_details(r['url']): rows.append((r['company'],role,n,r['url'],'Корпоративный номер; проверить назначение'))
            except Exception as e: print('Контакты:',type(e).__name__,flush=True)
            time.sleep(1)
    from radar import safe_csv
    dest=out/'corporate_contacts.csv'; temp=dest.with_suffix('.tmp')
    with temp.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f,delimiter=';'); w.writerow(['Клиника','Назначение','Телефон','Официальная страница','Примечание']); w.writerows([[safe_csv(v) for v in row] for row in dict.fromkeys(rows)])
    temp.replace(dest); return len(rows)
