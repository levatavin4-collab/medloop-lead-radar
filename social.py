"""Read-only official API adapters; no account scraping or private messages."""
import datetime as dt, os, re, time
from urllib.parse import urlencode, urlsplit

PHONE = re.compile(r'(?<!\w)(?:\+?7|8)[\s().-]*\d{3}[\s().-]*\d{3}[\s().-]*\d{2}[\s().-]*\d{2}(?!\d)')
EMAIL = re.compile(r'[\w.+-]+@[\w.-]+\.[a-zа-я]{2,}', re.I)

def scrub(text):
    return EMAIL.sub('[email скрыт]', PHONE.sub('[номер скрыт]',str(text or '')))

def date_utc(ts):
    return dt.datetime.fromtimestamp(int(ts), dt.timezone.utc).isoformat() if ts else ''

def make(source, text, url, published):
    from radar import candidate
    text=scrub(text)
    # Do not use parent post's organization or intent as the comment author's identity.
    return candidate(source,'Публичный комментарий',text,url,published=published)

def pages(call, params, limit, cursor='pageToken', next_key='nextPageToken'):
    seen=set()
    for _ in range(limit):
        data=call(params); yield data
        token=data.get(next_key)
        if not token: return
        if token in seen: raise RuntimeError('Повтор курсора')
        seen.add(token); params=dict(params,**{cursor:token})
    raise RuntimeError('Достигнут лимит страниц; источник обработан частично')

def youtube(cfg, key, request):
    base='https://www.googleapis.com/youtube/v3/'
    limit=cfg['max_pages']; videos=list(cfg.get('youtube_videos',[]))
    for channel in cfg.get('youtube_channels',[]):
        if not re.fullmatch(r'UC[\w-]{22}',channel): continue
        data=request(base+'channels',{'id':channel,'part':'contentDetails','key':key})
        for item in data.get('items',[]):
            uploads=item['contentDetails']['relatedPlaylists']['uploads']
            data=request(base+'playlistItems',{'playlistId':uploads,'part':'contentDetails','maxResults':min(50,cfg['recent_videos_per_channel']),'key':key})
            videos.extend(x['contentDetails']['videoId'] for x in data.get('items',[]))
    def one(video,x):
        s=x.get('snippet',{}); cid=x.get('id','')
        if cid: return make('YOUTUBE',s.get('textOriginal') or s.get('textDisplay'), 'https://www.youtube.com/watch?'+urlencode({'v':video,'lc':cid}),s.get('publishedAt'))
    for video in dict.fromkeys(videos):
        if not re.fullmatch(r'[\w-]{11}',video): continue
        try:
            for page in pages(lambda p:request(base+'commentThreads',p),{'part':'snippet','videoId':video,'maxResults':100,'textFormat':'plainText','order':'time','key':key},limit):
                for item in page.get('items',[]):
                    sn=item['snippet']; top=sn['topLevelComment']; yield one(video,top)
                    if sn.get('totalReplyCount',0):
                        try:
                            for replies in pages(lambda p:request(base+'comments',p),{'part':'snippet','parentId':top['id'],'maxResults':100,'textFormat':'plainText','key':key},limit):
                                for reply in replies.get('items',[]): yield one(video,reply)
                        except RuntimeError as e: print('YouTube ответы:',str(e),flush=True)
        except RuntimeError as e: print('YouTube видео:',str(e),flush=True)

def vk(cfg,key,request):
    def call(params):
        time.sleep(0.35)
        data=request('https://api.vk.com/method/wall.getComments',dict(params,access_token=key,v='5.199'))
        if 'error' in data: raise RuntimeError('VK API error '+str(data['error'].get('error_code','?')))
        return data.get('response',{})
    def collect(owner,post,parent=None):
        for p in range(cfg['max_pages']):
            args={'owner_id':owner,'post_id':post,'count':100,'offset':p*100,'sort':'desc','thread_items_count':0}
            if parent is not None: args['comment_id']=parent
            data=call(args); items=data.get('items',[])
            for item in items:
                if item.get('deleted') or not item.get('id'): continue
                cid=item['id']; url=f'https://vk.com/wall{owner}_{post}?reply={cid}'
                yield make('VK',item.get('text'),url,date_utc(item.get('date')))
                if parent is None and (item.get('thread') or {}).get('count',0): yield from collect(owner,post,cid)
            if len(items)<100 or (p+1)*100>=data.get('count',10**9): return
        print('VK: лимит страниц; неполный обход',flush=True)
    for post in cfg.get('vk_posts',[]):
        try: yield from collect(int(post['owner_id']),int(post['post_id']))
        except RuntimeError as e: print('VK запись:',str(e),flush=True)

def threads(cfg,key,request):
    for post in cfg.get('threads_own_post_ids',[]):
        if not str(post).isdigit(): continue
        params={'fields':'id,text,permalink,timestamp','access_token':key,'limit':50}; seen=set()
        for _ in range(cfg['max_pages']):
            data=request(f'https://graph.threads.net/v1.0/{post}/conversation',params)
            for item in data.get('data',[]):
                url=item.get('permalink','')
                if urlsplit(url).hostname in ('threads.net','www.threads.net','threads.com','www.threads.com'):
                    yield make('THREADS',item.get('text'),url,item.get('timestamp'))
            paging=data.get('paging',{}); cursor=paging.get('cursors',{}).get('after')
            if not paging.get('next') or not cursor: break
            if cursor in seen: raise RuntimeError('Повтор курсора Threads')
            seen.add(cursor); params['after']=cursor
        else: print('Threads: лимит страниц; неполный обход',flush=True)

def telegram(cfg,key,request,db):
    # Separate dedicated bot; only configured authorized business discussion chats.
    ids={int(i) for i in cfg.get('telegram_allowed_chat_ids',[])}
    if not ids: return
    row=db.execute("SELECT value FROM state WHERE key='tg_offset'").fetchone()
    offset=int(row[0]) if row else 0
    data=request(f'https://api.telegram.org/bot{key}/getUpdates',{'offset':offset,'limit':100,'timeout':0,'allowed_updates':'["message","channel_post"]'})
    if not data.get('ok'): raise RuntimeError('Telegram error')
    for update in data.get('result',[]):
        offset=max(offset,int(update['update_id'])+1)
        msg=update.get('message') or update.get('channel_post') or {}; chat=msg.get('chat',{})
        if chat.get('id') not in ids or chat.get('type') not in ('group','supergroup','channel'): continue
        # Only public messages with public permalinks; no private conversations.
        username=chat.get('username','')
        if re.fullmatch(r'[A-Za-z0-9_]{5,}',username) and msg.get('message_id'):
            yield make('TELEGRAM',msg.get('text') or msg.get('caption'),f'https://t.me/{username}/{msg["message_id"]}',date_utc(msg.get('date')))
    db.execute("INSERT OR REPLACE INTO state VALUES('tg_offset',?)",(str(offset),)); db.commit()

def run(db,cfg,request,save):
    social=cfg.get('social',{}); new=ok=errors=0
    for name,token,fn in [('YOUTUBE','YOUTUBE_API_KEY',youtube),('VK','VK_ACCESS_TOKEN',vk),('THREADS','THREADS_ACCESS_TOKEN',threads),('TELEGRAM','TELEGRAM_READ_BOT_TOKEN',telegram)]:
        key=os.getenv(token)
        if not key: continue
        try:
            stream=fn(social,key,request,db) if fn is telegram else fn(social,key,request)
            for c in stream: new+=save(db,c,cfg['min_score'])
            ok+=1
        except Exception as e:
            errors+=1; print(name+': '+type(e).__name__+' (проверьте доступ и настройки)',flush=True)
    return new,ok,errors
