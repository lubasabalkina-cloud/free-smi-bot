import app as b, subprocess,tempfile,asyncio,time
from pathlib import Path
async def test():
 v='abcdefghijk'
 for s in ['youtu.be/'+v,'https://youtube.com/shorts/'+v+'?x=1','www.youtube.com/watch?v='+v]:assert b.identify(s)==v
 assert not b.identify('https://youtube.com.evil.org/watch?v='+v)
 with tempfile.TemporaryDirectory() as t:
  f=Path(t)
  p=f/'in.mp4'
  subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','color=size=480x854','-f','lavfi','-i','sine','-t','1',str(p)],check=True)
  d,n,_=await b.probe(p)
  assert n==480 and 'v720' not in b.options(n)
  seen=[]
  async def report(x):seen.append(x)
  for q in b.options(n):
   o=await b.convert(p,q,f,d,report)
   subprocess.run(['ffmpeg','-v','error','-xerror','-i',str(o),'-f','null','-'],check=True)
  assert seen and max(seen)>0
  (f/"in-vmax.mp4").unlink()
  async def cancel(x):raise asyncio.CancelledError
  try:await b.convert(p,'vmax',f,d,cancel)
  except asyncio.CancelledError:pass
  else:raise AssertionError()
  sub=f/'expired'
  sub.mkdir()
  b.links['x']=(time.time()-1,sub/'file')
  b.expire()
  assert not sub.exists() and not b.links
 print('OK')
asyncio.run(test())

async def extra():
 import os
 with tempfile.TemporaryDirectory() as t:
  folder=Path(t)
  p=folder/'audio.m4a'
  subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','sine','-t','1',str(p)],check=True)
  d,_,_=await b.probe(p,True)
  async def report(n):pass
  for q in ('a128','a192','a256','a320','am','ao'):
   out=await b.convert(p,q,folder,d,report)
   assert (await b.probe(out,True))[0]>0
  os.environ.update(BOT_TOKEN='test',OWNER_ID='1',AUTHORIZED_YOUTUBE_IDS='')
  b.root=folder
  chat={}
  async def tg(method,**kw):
   if method=='getChat':return chat
   if method=='sendMessage':chat['draft']=dict(message_id=1,text=kw['text']);return chat['draft']
   if method=='pinChatMessage':chat['pinned_message']=chat.pop('draft')
   if method=='editMessageText':chat['pinned_message']['text']=kw['text']
  b.tg=tg
  v='abcdefghijk'
  await b.remember(v,True)
  assert await b.authorized(v)
  await b.remember(v,False)
  assert not await b.authorized(v)
  chat['pinned_message']['text']='other'
  try:await b.remember(v,True)
  except ValueError:pass
  else:raise AssertionError()
  assert chat['pinned_message']['text']=='other'
asyncio.run(extra())

async def delivery():
 with tempfile.TemporaryDirectory() as t:
  b.root=b.cache=Path(t)
  v='abcdefghijk'
  subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','color=size=640x480','-f','lavfi','-i','sine','-t','1','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac',str(b.root/(v+'.mp4'))],check=True)
  calls=[]
  async def transport(method,**kw):
   if method not in ('sendVideo','sendAudio'):return {}
   k=method[4:].lower()
   calls.append((k,'files' in kw))
   if 'files' in kw:
    path=kw['files'][k][1].name
    streams=subprocess.check_output(['ffprobe','-v','error','-show_entries','stream=codec_type','-of','csv=p=0',path]).decode().split()
    assert sorted(streams)==(['audio','video'] if k=='video' else ['audio'])
   return {k:{'file_id':'test'}}
  b.tg=transport
  for q in ['v480','a192','v480','a192']:await b.run(1,2,v,q)
  assert calls==[('video',True),('audio',True),('video',False),('audio',False)],calls
asyncio.run(delivery())
