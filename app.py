import os, re, tempfile, shutil, threading
from urllib.parse import urlsplit, parse_qs
from flask import Flask, request, jsonify, send_file
from yt_dlp import YoutubeDL

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 4096
slot = threading.BoundedSemaphore(1)
ORIGIN = 'https://fusca833.github.io'

@app.after_request
def cors(response):
    response.headers['Access-Control-Allow-Origin'] = ORIGIN
    response.headers['Access-Control-Allow-Headers'] = 'Content-Type'
    response.headers['Access-Control-Allow-Methods'] = 'POST, OPTIONS, GET'
    return response

@app.get('/')
def health():
    return jsonify(status='online', service='AutoCut AI')

def canonical(raw):
    u = urlsplit(raw)
    if u.scheme != 'https' or u.username or u.password or u.port:
        raise ValueError()
    host = u.hostname
    p = u.path
    if host in ('youtube.com','www.youtube.com','m.youtube.com','youtu.be'):
        v = p.strip('/') if host == 'youtu.be' else (parse_qs(u.query).get('v',[''])[0] if p == '/watch' else p.removeprefix('/shorts/'))
        if re.fullmatch(r'[A-Za-z0-9_-]{11}',v):
            return 'https://www.youtube.com/watch?v='+v
    if host in ('instagram.com','www.instagram.com') and re.fullmatch(r'/(reel|p)/[A-Za-z0-9_-]+/?',p):
        return 'https://www.instagram.com'+p
    if host in ('tiktok.com','www.tiktok.com') and re.fullmatch(r'/@[A-Za-z0-9_.]+/video/[0-9]+/?',p):
        return 'https://www.tiktok.com'+p
    raise ValueError()

@app.post('/import')
def import_video():
    data = request.get_json(silent=True) or {}
    if not isinstance(data,dict) or data.get('authorized') is not True:
        return jsonify(error='Confirme que possui autorização para importar.'),400
    try:
        url = canonical(str(data.get('url','')))
    except ValueError:
        return jsonify(error='Use um link completo HTTPS de vídeo público.'),400
    if not slot.acquire(blocking=False):
        return jsonify(error='Servidor ocupado. Tente novamente.'),429
    folder = tempfile.mkdtemp()
    try:
        def check(info, **kwargs):
            if (info.get('duration') or 0)>600:
                return 'Limite de 10 minutos'
            if (info.get('filesize') or info.get('filesize_approx') or 0)>50*1024*1024:
                return 'Limite de 50 MB'
        def progress(d):
            if d.get('downloaded_bytes',0)>50*1024*1024:
                raise ValueError('Limite de tamanho')
        opts = {'format':'best[ext=mp4][height<=?720]/best[ext=mp4]', 'outtmpl':os.path.join(folder,'video.%(ext)s'), 'noplaylist':True,'max_filesize':50*1024*1024,'socket_timeout':15,'retries':0,'fragment_retries':0,'match_filter':check,'progress_hooks':[progress],'quiet':True}
        with YoutubeDL(opts) as ydl:
            ydl.download([url])
        path = os.path.join(folder,'video.mp4')
        if not os.path.isfile(path) or os.path.getsize(path)>50*1024*1024:
            raise ValueError()
        response = send_file(path,mimetype='video/mp4',download_name='video.mp4')
        response.call_on_close(lambda: shutil.rmtree(folder,ignore_errors=True))
        # On Linux the open file remains readable after unlinking.
        shutil.rmtree(folder,ignore_errors=True)
        return response
    except Exception as exc:
        msg = str(exc).lower()
        if '429' in msg or 'not a bot' in msg or 'sign in' in msg:
            reason = 'A plataforma restringiu o acesso automático. Use o arquivo original autorizado.'
        elif 'requested format' in msg:
            reason = 'Nenhum formato MP4 compatível disponível. Use o arquivo original.'
        elif 'limite' in msg or 'max-filesize' in msg:
            reason = 'Vídeo acima do limite de 10 minutos ou 50 MB.'
        else:
            reason = 'Vídeo indisponível ou incompatível. Importe o arquivo original.'
        return jsonify(error=reason),422
    finally:
        shutil.rmtree(folder,ignore_errors=True)
        slot.release()
