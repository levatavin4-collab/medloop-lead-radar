import tempfile, unittest, os, json, datetime as dt, csv, sqlite3
from pathlib import Path
from unittest.mock import patch
import radar
from qualification import evaluate, service_matches
TODAY=dt.date.today().isoformat()
class RadarTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.path=Path(self.tmp.name); self.db=radar.db_open(self.path/'test.sqlite3')
    def tearDown(self): self.db.close(); self.tmp.cleanup()
    def sample(self,url='https://example.org/post/1'):
        return radar.candidate('WEB','Стоматология «Альфа»: ищем сервис','Нужны напоминания пациентам',url,published=TODAY)
    def test_hot(self): self.assertEqual(self.sample()['score'],92)
    def test_nonmedical(self): self.assertEqual(evaluate('Wazzup магазин','ищем альтернативу','WEB')['score'],0)
    def test_vendor(self): self.assertEqual(evaluate('Наш сервис для клиник','Подключите напоминания пациентам','WEB')['score'],0)
    def test_vacancy(self): self.assertEqual(evaluate('Администратор стоматологии','Обзвон пациентов','HH','Клиника Альфа',published=TODAY)['score'],78)
    def test_canonical(self): self.assertEqual(radar.canonical('http://EXAMPLE.org/post/1/?utm_source=abc#x'),'https://example.org/post/1')
    def test_dedup(self):
        self.assertTrue(radar.save(self.db,self.sample(),55)); self.assertFalse(radar.save(self.db,self.sample('https://example.org/post/1?utm_campaign=x'),55)); self.assertEqual(self.db.execute('select count(*) from leads').fetchone()[0],1)
    def test_export(self):
        radar.save(self.db,self.sample(),55); radar.export(self.db,self.path); self.assertIn('Стоматология',(self.path/'dashboard.html').read_text()); self.assertTrue((self.path/'leads.csv').exists()); self.assertTrue((self.path/'organizations.csv').exists())
    def test_csv_safety(self): self.assertEqual(radar.safe_csv('=1+1'),"'=1+1")
    def test_url_safety(self): self.assertEqual(radar.canonical('javascript:alert(1)'),'')
    @patch('radar.request_json',return_value={'web':{'results':[{'title':'Стоматология «Альфа» ищет сервис','description':'Ищем напоминания пациентам','url':'https://example.org/1','page_age':TODAY}]}})
    def test_brave(self,m): self.assertEqual(list(radar.brave({'q':'test'},'token',10))[0]['score'],92)
    @patch('radar.request_json',return_value={'items':[{'name':'Администратор стоматологии','snippet':{'responsibility':'Обзвон пациентов'},'employer':{'name':'Клиника Альфа','alternate_url':'https://hh.ru/employer/123'},'alternate_url':'https://hh.ru/vacancy/123','published_at':TODAY}]})
    def test_hh(self,m):
        x=list(radar.hh('test'))[0]; self.assertEqual(x['score'],78); self.assertEqual(x['company'],'Клиника Альфа')
    @patch.dict(os.environ,{'TELEGRAM_BOT_TOKEN':'test','TELEGRAM_CHAT_ID':'1'})
    @patch('radar.request_json',return_value={'ok':True})
    def test_notify(self,m):
        radar.save(self.db,self.sample(),55); self.assertEqual(radar.notify(self.db,{'notify_score':90}),1); self.assertEqual(radar.notify(self.db,{'notify_score':90}),0); self.assertEqual(m.call_count,1)
    @patch.dict(os.environ,{'TELEGRAM_BOT_TOKEN':'test','TELEGRAM_CHAT_ID':'1'})
    @patch('radar.request_json',side_effect=RuntimeError('HTTP 403'))
    def test_notify_failure(self,m):
        radar.save(self.db,self.sample(),55); self.assertEqual(radar.notify(self.db,{'notify_score':90}),0); self.assertEqual(self.db.execute('select notified from leads').fetchone()[0],0)
    @patch.dict(os.environ,{'BRAVE_API_KEY':'test','TELEGRAM_BOT_TOKEN':''})
    @patch('radar.time.sleep')
    @patch('radar.brave')
    @patch('radar.hh',side_effect=RuntimeError('HTTP 403'))
    def test_cycle_partial(self,hh,brave,sleep):
        brave.return_value=[self.sample()]; cfg={'brave_enabled':True,'web_queries':[{'q':'test'}],'web_queries_per_run':1,'web_results_per_query':10,'hh_enabled':True,'hh_queries':['x'],'min_score':55,'notify_score':90}; self.assertEqual(radar.run(self.db,cfg,self.path),0); self.assertTrue((self.path/'dashboard.html').exists())
    def test_seven_services(self):
        for d in ['skolko.online','medpushbot.ru','kit-med.com','medchat.tech','reservi.ru','medihost.ru','revvy.ai']:
            with self.subTest(d=d): self.assertTrue(service_matches('', 'https://'+d))
    def test_new_competitor_intent(self):
        for name in ['Сколько рассылок','Медпуш Бот','KIT MED','МедЧат','Reservi','Medihost','Revvy']:
            with self.subTest(name=name): self.assertEqual(evaluate('Стоматология «Альфа»','ищем альтернативу '+name,'WEB',published=TODAY)['score'],95)
    def test_unknown_date(self): self.assertEqual(evaluate('Клиника «Альфа»','ищем альтернативу Revvy','WEB')['score'],78)
    def test_old_date(self): self.assertEqual(evaluate('Клиника «Альфа»','ищем альтернативу Revvy','WEB',published='2020-01-01')['score'],60)
    def test_unknown_org(self): self.assertEqual(evaluate('Стоматология ищет сервис','Ищем напоминания пациентам','WEB',published=TODAY)['score'],72)
    def test_patient(self): self.assertEqual(evaluate('Клиника «Альфа»','Я пациент, не могу записаться','WEB')['score'],0)
    def test_patient_search(self): self.assertEqual(evaluate('Ищу клинику','онлайн запись','WEB')['score'],0)
    def test_vet(self): self.assertEqual(evaluate('Ветклиника «Альфа»','ищем напоминания пациентам','WEB')['score'],0)
    def test_salon(self): self.assertEqual(evaluate('Салон красоты','ищем онлайн запись','WEB',url='https://reservi.ru/1')['score'],0)
    def test_catalog(self): self.assertEqual(evaluate('Стоматология «Альфа»','Медицинский центр','WEB',url='https://medihost.ru/clinics/1')['score'],55)
    def test_catalog_unquoted(self):
        r=evaluate('Стоматологическая служба | Москва - Медихост','Тип учреждения: медицинский центр','WEB',url='https://medihost.ru/clinics/stomatologicheskaya_sluzhba_57516'); self.assertEqual(r['score'],55);self.assertIn('Москва',r['company'])
    def test_catalog_generic_page(self): self.assertEqual(evaluate('Лучшие клиники','Клиника «Альфа»','WEB',url='https://medihost.ru/clinics')['score'],0)
    def test_catalog_doctor(self): self.assertEqual(evaluate('Врач клиники «Альфа»','стоматология','WEB',url='https://medihost.ru/doctors/1')['score'],0)
    def test_vendor_generic(self): self.assertEqual(evaluate('МедЧат для клиник','ищем решение для записи пациентов','WEB',url='https://medchat.tech')['score'],0)
    def test_vendor_case(self): self.assertLess(evaluate('Кейс клиники «Альфа»','подключили Revvy, напоминания пациентам','WEB',url='https://revvy.ai/blog/1',published=TODAY)['score'],90)
    def test_article(self): self.assertEqual(evaluate('Как снизить неявки в клинике','напоминания пациентам','WEB')['score'],0)
    def test_multiple_companies_one_url(self):
        for name in ['Клиника «Альфа»','Клиника «Бета»']:
            self.assertTrue(radar.save(self.db,radar.candidate('SEED','KIT MED: клиент','клиника', 'https://kit-med.com/',company=name),55))
        self.assertEqual(self.db.execute('select count(*) from leads').fetchone()[0],2)
    def test_seed_count_and_repeat(self):
        first=radar.load_seeds(self.db,{'min_score':55}); self.assertGreaterEqual(first,11); self.assertEqual(radar.load_seeds(self.db,{'min_score':55}),0)
        self.assertEqual(self.db.execute('select count(*) from leads where score>=90').fetchone()[0],0)
    def test_status_preservation(self):
        c=self.sample();radar.save(self.db,c,55);self.db.execute("update leads set status='В работе' where id=?",(c['id'],)); self.db.commit();radar.save(self.db,c,55);self.assertEqual(self.db.execute('select status from leads').fetchone()[0],'В работе')
    def test_migration(self):
        path=self.path/'old.sqlite3';old=sqlite3.connect(path);old.execute('CREATE TABLE leads(id TEXT PRIMARY KEY, source TEXT,title TEXT,text TEXT,url TEXT,company TEXT,company_url TEXT,published TEXT,query TEXT,score INTEGER,reason TEXT,action TEXT,first_seen TEXT,last_seen TEXT,notified INTEGER DEFAULT 0,status TEXT DEFAULT "Новый")');old.commit();old.close(); new=radar.db_open(path);self.assertIn('services',[x[1] for x in new.execute('pragma table_info(leads)')]);new.close()
    def test_refresh_old(self):
        c=self.sample();radar.save(self.db,c,55);self.db.execute("update leads set published='2020-01-01'");self.db.commit();radar.refresh_scores(self.db,{'min_score':55});self.assertEqual(self.db.execute('select score from leads').fetchone()[0],60)
    def test_relative_age(self): self.assertEqual(radar.candidate('WEB','Клиника «Альфа»','ищем альтернативу Revvy','https://example.org/',published='2 days ago')['published'],(dt.date.today()-dt.timedelta(days=2)).isoformat())
    @patch.dict(os.environ,{'BRAVE_API_KEY':'test','TELEGRAM_BOT_TOKEN':''})
    @patch('radar.time.sleep')
    @patch('radar.brave',return_value=[])
    def test_budget(self,b,s):
        cfg={'brave_enabled':True,'web_queries':[{'q':'x'},{'q':'y'}],'web_queries_per_run':2,'web_daily_limit':1,'web_results_per_query':10,'hh_enabled':False,'min_score':55,'notify_score':90};radar.run(self.db,cfg,self.path);radar.run(self.db,cfg,self.path);self.assertEqual(b.call_count,1)
    def test_config_coverage(self):
        c=json.loads((radar.ROOT/'config.json').read_text());self.assertEqual(len(c['web_queries']),48)
        for d in ['skolko.online','medpushbot.ru','kit-med.com','medchat.tech','reservi.ru','medihost.ru','revvy.ai']: self.assertTrue(any(d in x['q'] for x in c['web_queries']))
if __name__=='__main__': unittest.main()
