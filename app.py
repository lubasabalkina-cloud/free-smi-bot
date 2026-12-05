import source
import asyncio as a, os,json,re,time,secrets,tempfile,shutil
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from contextlib import asynccontextmanager,suppress
import httpx
from fastapi import FastAPI,HTTPException
from fastapi.responses import FileResponse,RedirectResponse

root=Path(os.getenv('MEDIA_DIR','media'))
cache=Path('/srv/cache/ultra') if os.getenv('CONTAINER_CACHE') else Path('cache/ultra')
links={}
jobs={}
gate=a.Semaphore(2)
base=os.getenv('PUBLIC_URL',os.getenv('RENDER_EXTERNAL_URL','https://free-smi-bot.onrender.com')).rstrip('/')
bot=os.getenv('BOT_NAME','')
def identify(s):
 for raw in re.findall(r'(?:https?://)?(?:[\w-]+\.)*(?:youtube\.com|youtu\.be)/[^\s]+',s):
  u=urlsplit(raw if '://' in raw else 'https://'+raw)
  parts=u.path.strip('/').split('/')
  if u.hostname=='youtu.be': v=parts[0]
  elif u.hostname in ('youtube.com','www.youtube.com','m.youtube.com','music.youtube.com'):
   v=parse_qs(u.query).get('v',[''])[0] if parts==['watch'] else parts[1] if len(parts)==2 and parts[0] in ('shorts','embed','live') else ''
  else: continue
  if re.fullmatch('[A-Za-z0-9_-]{11}',v):return v

async def probe(p,audio=False):
 proc=await a.create_subprocess_exec('ffprobe','-v','error','-show_streams','-show_format','-of','json',str(p),stdout=-1)
 d=json.loads((await proc.communicate())[0])
 v={'width':0,'height':0} if audio else next(x for x in d['streams'] if x['codec_type']=='video' and not x['disposition']['attached_pic'])
 next(x for x in d['streams'] if x['codec_type']=='audio')
 return float(d['format']['duration']),min(v['width'],v['height']),d['format'].get('tags',{}).get('title',p.stem)

def options(n):
 return dict([('v'+str(h),label) for h,label in zip([480,720,1080,1440,2160],['480p','720p HD','1080p Full HD','1440p 2K','2160p 4K']) if h<=n]+[('vmax','⭐ Максимум'),*[(f'a{k}',f'MP3 · {k} кбит/с') for k in (128,192,256,320)],('am','M4A'),('ao','Оригинальная дорожка')])

async def convert(p,q,folder,duration,report):
 proc=await a.create_subprocess_exec('ffprobe','-v','error','-show_streams','-of','json',str(p),stdout=-1)
 streams=json.loads((await proc.communicate())[0])['streams']
 audio=next(x for x in streams if x['codec_type']=='audio')
 aac=audio['codec_name']=='aac'

 if q.startswith('v'):
  ext='mp4'
  scale='scale=trunc(iw/2)*2:trunc(ih/2)*2' if q=='vmax' else f"scale='if(gt(iw,ih),-2,{q[1:]})':'if(gt(iw,ih),{q[1:]},-2)'"
  args=['-map','0:V:0','-map','0:a:0','-vf',scale,'-c:v','libx264','-threads','2','-preset','veryfast','-crf','19','-pix_fmt','yuv420p','-c:a','aac','-b:a','192k','-movflags','+faststart']
  video=next(x for x in streams if x['codec_type']=='video' and not x['disposition']['attached_pic'])
  same=q=='vmax' or min(video['width'],video['height'])==int(q[1:])
  if same and video['codec_name']=='h264' and video.get('pix_fmt')=='yuv420p':
   args=args[:4]+['-c:v','copy']+args[args.index('-c:a'):]
  if aac:args=args[:args.index('-c:a')]+['-c:a','copy','-movflags','+faststart']
 else:
  ext,codec=('mka',['copy']) if q=='ao' else ('m4a',['aac','-b:a','256k']) if q=='am' else ('mp3',['libmp3lame','-b:a',q[1:]+'k'])
  if q=='am' and aac:codec=['copy']
  args=['-map','0:a:0','-c:a',*codec]
 out=folder/(p.stem+'-'+q+'.'+ext)
 proc=await a.create_subprocess_exec('ffmpeg','-nostdin','-loglevel','error','-progress','pipe:1','-i',str(p),*args,'-map_metadata','-1',str(out),stdout=-1)
 try:
  async for line in proc.stdout:
   if line.startswith(b'out_time_us=') and line[12:].strip().isdigit():
    await report(min(99,int(int(line[12:])/10000/duration)))
  if await proc.wait():raise ValueError()
  return out
 finally:
  if proc.returncode is None:
   with suppress(ProcessLookupError):proc.kill()
   await proc.wait()

async def tg(method,files=None,**data):
 r=await client.post('https://api.telegram.org/bot'+os.environ['BOT_TOKEN']+'/'+method,data=data,files=files,timeout=180)
 r.raise_for_status()
 return r.json()['result']
def keys(rows):
 return json.dumps({'inline_keyboard':[[{'text':t,'callback_data':v} for t,v in row] for row in rows]})
async def edit(c,m,t,k='{}'):
 with suppress(Exception):await tg('editMessageText',chat_id=c,message_id=m,text=t,reply_markup=k)
sent_files={}
async def run(c,m,v,q):
 folder=Path(tempfile.mkdtemp(dir=cache))
 keep=False
 stop=keys([[('✖ Отменить','stop')]])
 last=0
 async def progress(n):
  nonlocal last
  if time.monotonic()-last>=3:
   last=time.monotonic()
   await edit(c,m,f'⚙️ Обработка · {n}%',stop)
 try:
  await edit(c,m,'В очереди',stop)
  async with gate:
   p=root/(v+'.mp4')
   local=p.is_file()
   if not local and not await authorized(v):raise source.Unavailable()
   key=(c,v,q,p.stat().st_mtime_ns if local else None)
   if key in sent_files:
    until,kind,fid=sent_files.pop(key)
    if until>time.monotonic():
     try:await tg('send'+kind,chat_id=c,**{kind.lower():fid})
     except Exception:pass
     else:
      sent_files[key]=(until,kind,fid)
      await edit(c,m,'✅ Готово')
      return
   if not local:
    stamp=0
    async def downloading(n):
     nonlocal stamp
     if time.monotonic()-stamp>=3:
      stamp=time.monotonic()
      await edit(c,m,f'Загрузка дорожки · {n}%',stop)
    await edit(c,m,'Получаю дорожки с YouTube…',stop)
    p=await source.fetch(v,folder,downloading,q)
   d,n,title=await probe(p,q.startswith("a"))
   if not local:title=source.metadata.get(v,(0,(0,0,v)))[1][2]
   if q not in options(n):raise ValueError()
   await progress(0)
   out=await convert(p,q,folder,d,progress)
   await edit(c,m,'Обработка 100% · Отправляю…',stop)
   if out.stat().st_size<49000000:
    kind={'mp4':'Video','mp3':'Audio','m4a':'Audio'}.get(out.suffix[1:],'Document')
    filename=(re.sub(r'[^\w .()-]','',title).strip()[:75] or v)+out.suffix
    extra={'supports_streaming':'true'} if kind=='Video' else {'title':title[:120]} if kind=='Audio' else {}
    with out.open('rb') as f:
     try:result=await tg('send'+kind,files={kind.lower():(filename,f)},chat_id=c,**extra)
     except httpx.HTTPStatusError as exc:
      if exc.response.status_code!=400 or kind=='Document':raise
      f.seek(0)
      kind='Document'
      result=await tg('sendDocument',files={'document':(filename,f)},chat_id=c)
    fid=result.get(kind.lower(),{}).get('file_id')
    if fid:
     if len(sent_files)>=128:sent_files.pop(next(iter(sent_files)))
     sent_files[key]=(time.monotonic()+3600,kind,fid)
    await edit(c,m,'✅ Готово')
   else:
    token=secrets.token_urlsafe(32)
    links[token]=(time.time()+3600,out)
    keep=True
    await tg('sendMessage',chat_id=c,text='🔒 Ссылка действует час. Не пересылайте её.\n'+base+'/f/'+token,disable_web_page_preview='true')
    await edit(c,m,'✅ Ссылка отправлена')
 except a.CancelledError:
  await edit(c,m,'Отменено. Уже переданный файл может прийти.')
  raise
 except source.Unavailable:await edit(c,m,'YouTube не предоставил доступный файл. Можно отправить свой MP4 с этой ссылкой в подписи.')
 except Exception:await edit(c,m,'Ошибка обработки или отправки. Проверьте исходник и повторите.')
 finally:
  if not keep:shutil.rmtree(folder,ignore_errors=True)
  jobs.pop(c,None)

def permitted(v):
 return v in os.getenv('AUTHORIZED_YOUTUBE_IDS','').split(',') or (root/(v+'.permission')).is_file()

def digest(value):
 return hmac.digest(os.environ['BOT_TOKEN'].encode(),value.encode(),'sha256').hex()[:32]

def ledger(ids):
 body='🔐 Сохранённые разрешения FREE DOWNLOADER ULTRA. Не открепляйте для сохранения после перезапуска.\n'+' '.join(sorted(ids))
 return body+'\n'+digest('ledger:'+body)

async def saved():
 owner=os.environ['OWNER_ID']
 pin=(await tg('getChat',chat_id=owner)).get('pinned_message')
 if not pin:return None,set()
 body,_,sig=pin.get('text','').rpartition('\n')
 if not hmac.compare_digest(sig.encode(),digest('ledger:'+body).encode()):raise ValueError()
 return pin['message_id'],set(body.split('\n')[-1].split())

async def authorized(v):
 if permitted(v):return True
 try:return digest('id:'+v) in (await saved())[1]
 except Exception:return False

async def remember(v,add):
 owner=os.environ['OWNER_ID']
 mid,ids=await saved()
 key=digest('id:'+v)
 if (key in ids)==add:return
 if add:ids.add(key)
 else:ids.discard(key)
 text=ledger(ids)
 if len(text)>4000:raise ValueError()
 if mid:await tg('editMessageText',chat_id=owner,message_id=mid,text=text)
 else:
  msg=await tg('sendMessage',chat_id=owner,text=text)
  await tg('pinChatMessage',chat_id=owner,message_id=msg['message_id'],disable_notification='true')

async def handle(u):
 cb=u.get('callback_query')
 msg=cb['message'] if cb else u.get('message',{})
 if msg.get('chat',{}).get('type')!='private':return
 c=msg['chat']['id']
 async def say(t,**kw):return await tg('sendMessage',chat_id=c,text=t,**kw)
 if cb:
  with suppress(Exception):await tg('answerCallbackQuery',callback_query_id=cb['id'])
 if str(c) not in allowed.split(','):return await say(f'Нет доступа. Ваш Telegram ID {c}')
 s=cb['data'] if cb else msg.get('text','')
 if s in ('stop','/cancel'):
  if c in jobs:jobs[c].cancel()
  else:await say('Нет активной задачи.')
  return
 if c in jobs:return await say('Уже идёт обработка. Отмена /cancel')
 upload=msg.get('video') or msg.get('document')
 if upload and str(c)==os.environ.get('OWNER_ID'):
  v=identify(msg.get('caption',''))
  if not v:return await say('Добавьте ссылку YouTube в подпись к разрешённому MP4.')
  tmp=root/(v+'.part')
  try:
   meta=await tg('getFile',file_id=upload['file_id'])
   r=await client.get('https://api.telegram.org/file/bot'+os.environ['BOT_TOKEN']+'/'+meta['file_path'],timeout=90)
   r.raise_for_status()
   tmp.write_bytes(r.content)
   await probe(tmp)
   tmp.replace(root/(v+'.mp4'))
   s=msg['caption']
  except Exception:return await say('Не удалось добавить исходник. Проверьте формат и размер.')
  finally:tmp.unlink(missing_ok=True)
 if cb:
  v,q=s.split(':')
  if not re.fullmatch('[A-Za-z0-9_-]{11}',v):return
  if q in ('permit','remember'):
   if str(c)!=os.environ.get('OWNER_ID'):return
   (root/(v+'.permission')).touch()
   await edit(c,msg['message_id'],'Разрешение подтверждено для https://youtu.be/'+v)
   if q=='remember':
    try:await remember(v,True)
    except Exception:await say('Подтверждение сохранено только на сервере. Проверьте закрепление в чате или размер списка.')
   cb=None
   s='https://youtu.be/'+v
 elif s.startswith('/start yt_') and re.fullmatch('[A-Za-z0-9_-]{11}',s[10:]):v=s[10:]
 else:v=identify(s)
 if not v:return await say('Пришлите ссылку YouTube или Shorts. Для прямой загрузки нужны разрешения платформы и правообладателя. Отмена /cancel')
 if not cb and str(c)==os.environ.get('OWNER_ID'):
  marker=root/(v+'.permission')
  if s.startswith('/confirm_rights '):marker.touch()
  if s.startswith('/revoke '):
   marker.unlink(missing_ok=True)
   try:await remember(v,False)
   except Exception:return await say('Локальная запись удалена. Не удалось проверить закреплённый список. Удалите старое служебное закрепление, если оно есть.')
   return await say('Запись удалена. Если ID задан в настройках сервера, удалите его и там.')
 p=root/(v+'.mp4')
 if p.is_file():
  try:d,n,title=await probe(p)
  except Exception:return await say('Нужен исправный файл с видео и звуком.')
 elif await authorized(v):
  if not cb:await say('Получаю название и доступное качество…')
  try:d,n,title=await source.info(v)
  except Exception:return await say('Не удалось получить доступные дорожки с YouTube. Если это ваш ролик, отправьте MP4 со ссылкой в подписи.')
 elif str(c)==os.environ.get('OWNER_ID'):
  return await say('https://youtu.be/'+v+'\nПодтвердите, только если YouTube и правообладатель уже разрешили загрузку и передачу файла. Для сохранения после перезапуска бот закрепит в личном чате список кодов роликов. Отзыв — /revoke и ссылка.',reply_markup=keys([[('✅ Подтверждаю и сохраняю в закреплении',v+':remember')],[('Подтверждаю до перезапуска',v+':permit')]]))
 else:return await say('Для этого видео владелец бота ещё не подтвердил права на скачивание.')
 if cb:
  if q in ('v','a'):
   return await say('Выберите качество',reply_markup=keys([[(label,v+':'+k)] for k,label in options(n).items() if k.startswith(q)]))
  if q in options(n):
   m=await say('Подготовка…')
   jobs[c]=a.create_task(run(c,m['message_id'],v,q))
  return
 url='https://www.youtube.com/watch?v='+v
 if p.is_file():
  with suppress(Exception):title=(await client.get('https://www.youtube.com/oembed',params={'url':url,'format':'json'},timeout=5)).json()['title']
 caption=f'🎞 {title[:350]}\n⏱ {int(d)//60}:{int(d)%60:02} · {n}p'
 keyboard=keys([[('🎬 Скачать видео',v+':v')],[('🎵 Скачать аудио',v+':a')]])
 try:await tg('sendPhoto',chat_id=c,photo=f'https://i.ytimg.com/vi/{v}/hqdefault.jpg',caption=caption,reply_markup=keyboard)
 except Exception:await say(caption,reply_markup=keyboard)

def expire():
 for k,(end,p) in list(links.items()):
  if end<=time.time():
   links.pop(k)
   shutil.rmtree(p.parent,ignore_errors=True)
import hmac
from fastapi import Request
incoming=a.Queue(128)
seen={}
def secret():
 return hmac.digest(os.environ['BOT_TOKEN'].encode(),b'ultra-hook-v1','sha256').hex()
async def poll():
 while True:
  expire()
  try:u=await a.wait_for(incoming.get(),30)
  except TimeoutError:continue
  try:await handle(u)
  except Exception:print('Ошибка обработки сообщения',flush=True)
  finally:incoming.task_done()
@asynccontextmanager
async def life(app):
 global client,bot,allowed
 allowed=os.getenv('USERS') or os.environ['OWNER_ID']
 root.mkdir(parents=True,exist_ok=True)
 if not base.startswith('https://') or not allowed:raise RuntimeError('Проверьте настройки')
 cache.mkdir(parents=True,exist_ok=True)
 for p in cache.glob('tmp*'):
  if p.is_dir():shutil.rmtree(p)
 async with httpx.AsyncClient() as client:
  try:identity=await tg('getMe')
  except Exception:raise RuntimeError('Проверьте токен и сеть') from None
  bot=bot or identity['username']
  if identity['username'].lower()!=bot.lower():raise RuntimeError('Проверьте BOT_NAME')
  try:
   await tg('setWebhook',url=base+'/telegram',secret_token=secret(),allowed_updates=json.dumps(['message','callback_query']))
   await tg('setMyName',name='FREE DOWNLOADER ULTRA')
   await tg('setMyCommands',commands=json.dumps([dict(command='start',description='Как скачать'),dict(command='cancel',description='Отмена')]))
  except Exception:raise RuntimeError('Ошибка настройки Telegram') from None
  task=a.create_task(poll())
  try:yield
  finally:
   tasks=[task,*jobs.values()]
   for t in tasks:t.cancel()
   await a.gather(*tasks,return_exceptions=True)
app=FastAPI(lifespan=life,docs_url=None,redoc_url=None,openapi_url=None)
@app.get('/')
@app.get('/health')
def health():return {'ok':True,'bot':bot,'version':'ultra-fast-2'}
@app.get('/shortcut')
def shortcut(url:str):
 v=identify(url)
 if not v:raise HTTPException(400)
 return RedirectResponse(f'https://t.me/{bot}?start=yt_{v}')
@app.get('/f/{token}')
async def download(token:str):
 expire()
 if token not in links:raise HTTPException(404)
 p=links[token][1]
 return FileResponse(p,filename=p.name,headers={'Cache-Control':'private, no-store','Referrer-Policy':'no-referrer'})

@app.post('/telegram')
async def receive(request:Request):
 if not hmac.compare_digest(request.headers.get('x-telegram-bot-api-secret-token','').encode(),secret().encode()):raise HTTPException(403)
 u=await request.json()
 key=u['update_id']
 if key not in seen:
  if incoming.full():raise HTTPException(503)
  incoming.put_nowait(u)
  seen[key]=True
  if len(seen)>2048:seen.pop(next(iter(seen)))
 return {'ok':True}
