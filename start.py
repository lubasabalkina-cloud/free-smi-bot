import shutil,os,sys
if not all(map(shutil.which,['ffmpeg','ffprobe'])):
 import static_ffmpeg
 static_ffmpeg.add_paths()
os.execvp(sys.executable,[sys.executable,'-m','uvicorn','app:app','--host','0.0.0.0','--port',os.getenv('PORT','8000'),'--no-access-log'])
