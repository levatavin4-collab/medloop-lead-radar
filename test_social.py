import unittest, datetime as dt, tempfile, os
from pathlib import Path
from unittest.mock import patch
import social, contacts, radar
DATE=dt.datetime.now(dt.timezone.utc).isoformat()
TEXT='В клинике «Ромашка» ищем систему напоминаний пациентам, подскажите альтернативу Wazzup'
class SocialTests(unittest.TestCase):
    def test_scrub(self): self.assertNotIn('999',social.scrub('тел +7 999 123-45-67')); self.assertNotIn('a@b.ru',social.scrub('a@b.ru'))
    def test_no_med(self): self.assertEqual(social.make('VK','ищем альтернативу Wazzup','https://vk.com/wall-1_1?reply=1',DATE)['score'],0)
    def test_patient(self): self.assertEqual(social.make('VK','Я пациент, ищу клинику','https://vk.com/wall-1_1?reply=1',DATE)['score'],0)
    def test_qualified(self): self.assertGreaterEqual(social.make('VK',TEXT,'https://vk.com/wall-1_1?reply=1',DATE)['score'],90)
    def test_youtube_pages_replies(self):
        def req(url,p):
            def comment(id): return {'id':id,'snippet':{'textOriginal':TEXT,'publishedAt':DATE}}
            if url.endswith('/comments'): return {'items':[comment('r1')]}
            if p.get('pageToken'): return {'items':[{'snippet':{'topLevelComment':comment('c2')}}]}
            return {'nextPageToken':'p2','items':[{'snippet':{'topLevelComment':comment('c1'),'totalReplyCount':1}}]}
        rows=list(social.youtube({'max_pages':3,'youtube_videos':['yfdFteAC4UI']},'x',req)); self.assertEqual(len(rows),3); self.assertEqual(len({x['id'] for x in rows}),3)
    def test_vk(self):
        with patch('social.time.sleep'):
            rows=list(social.vk({'max_pages':2,'vk_posts':[{'owner_id':-1,'post_id':2}]},'x',lambda u,p:{'response':{'count':1,'items':[{'id':1,'text':TEXT,'date':1764800000}]}}))
        self.assertEqual(len(rows),1); self.assertIn('reply=1',rows[0]['url'])
    def test_threads_pages(self):
        def req(u,p):
            return {'data':[{'id':'1','text':TEXT,'timestamp':DATE,'permalink':'https://www.threads.net/@example/post/x'}],**({'paging':{'next':'x','cursors':{'after':'n'}}} if not p.get('after') else {})}
        self.assertEqual(len(list(social.threads({'max_pages':3,'threads_own_post_ids':['1']},'x',req))),2)
    def test_telegram_scope(self):
        with tempfile.TemporaryDirectory() as d:
            db=radar.db_open(Path(d)/'db'); msg={'chat':{'id':-1,'type':'supergroup','username':'publicgroup'},'message_id':2,'date':1764800000,'text':TEXT}; private=dict(msg,chat={'id':5,'type':'private','username':'privateuser'}); out=list(social.telegram({'telegram_allowed_chat_ids':[-1]},'x',lambda u,p:{'ok':True,'result':[{'update_id':1,'message':msg},{'update_id':2,'message':private}]},db)); self.assertEqual(len(out),1); self.assertEqual(db.execute("SELECT value FROM state WHERE key='tg_offset'").fetchone()[0],'3'); db.close()
    def test_phones(self): self.assertEqual(contacts.numbers('<a href="tel:+7(495)123-45-67">Регистратура</a><a href="tel:+79991234567">личный</a>'),['+74951234567'])
    def test_robots(self): self.assertEqual(contacts.collect('https://example.com/contacts',lambda u:'User-agent: *\nDisallow: /'),[])
    def test_contact_ok(self): self.assertEqual(contacts.collect('https://example.com/contacts',lambda u:'User-agent: *\nAllow: /' if u.endswith('robots.txt') else '<a href="tel:+74951234567">Контакты</a>'),['+74951234567'])
    def test_page_limit(self):
        with self.assertRaises(RuntimeError): list(social.pages(lambda p:{'nextPageToken':'a'}, {},1))
if __name__=='__main__': unittest.main()
