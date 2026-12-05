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
