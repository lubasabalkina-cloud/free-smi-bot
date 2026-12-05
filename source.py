"""Public, individually authorized YouTube downloads. No credentials or DRM."""
import asyncio as a,json,sys,os,signal,time
from pathlib import Path

class Unavailable(Exception):pass

async def invoke(v,args,report=None,timeout=90):
 cmd=[sys.executable,'-m','yt_dlp','--ignore-config','--no-playlist','--no-cache-dir',
      '--no-remote-components','--socket-timeout','15','--retries','1',
      '--match-filter',"availability=public & !is_live & age_limit<=?0",
      *args,'https://www.youtube.com/watch?v='+v]
 proc=await a.create_subprocess_exec(*cmd,stdout=-1,stderr=a.subprocess.DEVNULL,start_new_session=True,limit=16777216)
 try:
  async with a.timeout(timeout):
   data=None
   async for raw in proc.stdout:
    if report:
     if raw.startswith(b'P:'):
      try:n=int(float(raw[2:].strip().rstrip(b'%')))
      except ValueError:continue
      await report(n)
    else:data=json.loads(raw)
   if await proc.wait():raise Unavailable()
   return data
 finally:
  if proc.returncode is None:
   try:os.killpg(proc.pid,signal.SIGKILL)
   except ProcessLookupError:pass
   await proc.wait()

metadata={}
async def info(v):
 now=time.monotonic()
 if v in metadata and metadata[v][0]>now:return metadata[v][1]

 d=await invoke(v,['--dump-single-json','--skip-download'])
 if not d or d.get('id')!=v or d.get('availability')!='public' or d.get('is_live') or d.get('age_limit') or not d.get('duration'):raise Unavailable()
 formats=[f for f in d['formats'] if not f.get('has_drm') and f.get('protocol')=='https']
 if not any(f.get('acodec') not in (None,'none') for f in formats):raise Unavailable()
 sizes=[min(f['width'],f['height']) for f in formats if f.get('width') and f.get('height') and f.get('vcodec') not in (None,'none')]
 if not sizes:raise Unavailable()
 result=float(d['duration']),max(sizes),d['title']
 if len(metadata)>=128:metadata.pop(next(iter(metadata)))
 metadata[v]=(now+600,result)
 return result

async def fetch(v,folder,report,q="vmax"):
 try:
  await info(v)
  audio=q.startswith('a')
  fmt='ba[protocol=https]/b[protocol=https]' if audio else 'bv[protocol=https]+ba[protocol=https]/b[protocol=https]'
  if not audio and q!='vmax':
   size=q[1:]
   limit=f'[width>={size}][height>={size}]'
   fmt=f'bv[protocol=https]{limit}+ba[protocol=https]/b[protocol=https]{limit}'
  sort=[] if audio or q=='vmax' else ['-S','res:'+q[1:]]
  await invoke(v,[*sort,'--no-simulate','--newline','--progress','--no-color','--progress-template','download:P:%(progress._percent_str)s',
    '-f',fmt,'--merge-output-format','mkv',
    '--max-filesize','1200M','-o',str(folder/'source.%(ext)s')],report,1800)
  files=[p for p in folder.glob('source.*') if p.suffix in ('.m4a','.opus','.ogg','.mp4','.webm','.mkv','.mov','.m4v')]
  if len(files)!=1:raise Unavailable()
  return files[0]
 except Exception as e:raise Unavailable() from e
