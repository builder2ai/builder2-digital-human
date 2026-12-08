"""Builder² 口播工作台的核心（studio_app.py 是网页界面，make_video.py 是命令行版）。

一张照片 + 一段录音 + 稿子（或资料加题目）→ 带字幕的讲解视频，四种模板：
  竖屏口播  1080x1920：标题、数字人、字幕、三个要点依次出现
  横屏课程  1920x1080：一页页课件（标题和要点），数字人在右边小窗
  产品介绍  1920x1080：产品图、卖点，数字人在右边小窗
  只出数字人 512x512：只有说话的人，不加标题、要点和字幕（字幕在 .srt 里），自己拿去排版
数字人画面用 SoulX-FlashHead（快：Lite；清楚：Pro），声音用你的声音服务（tts\\tts_server.py），
写稿用 settings.json 里的大模型。全部在本机跑（大模型可以放在另一台电脑上）。
"""
import contextlib
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

import cv2
import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
import make_video as mv  # noqa: E402  (same folder: script writing, voice, sentence pieces)
from studio_looks import LookLibrary  # noqa: E402

SCEN = os.path.join(ROOT, 'scenarios')
LOOKS = LookLibrary(os.path.join(ROOT, 'looks'))
OUT_DIR = os.path.join(ROOT, 'videos')
SR_OUT = 48000
FPS = 25
FB = next((p for p in (r'C:\Windows\Fonts\msyhbd.ttc', r'C:\Windows\Fonts\simhei.ttf') if os.path.exists(p)), None)
FR = next((p for p in (r'C:\Windows\Fonts\msyh.ttc', r'C:\Windows\Fonts\simhei.ttf') if os.path.exists(p)), None)
BG, ACC, TXT, SUB, PANEL = (28, 24, 30), (255, 186, 92), (240, 236, 230), (170, 162, 154), (42, 37, 46)


def settings():
    return json.load(open(os.path.join(ROOT, 'settings.json'), encoding='utf-8-sig'))


def font(bold, size):
    return ImageFont.truetype(FB if bold else FR, size)


def log(msg):
    print(f'[{time.strftime("%H:%M:%S")}] {msg}', file=sys.__stdout__, flush=True)


# ---------------------------------------------------------------- 1 photo
_cas = None


def crop_face(src, out_path, share=0.45):
    """Square 512 crop with the face about `share` of the width, eyes a little above the middle (what FlashHead
    needs: a face too small in the frame comes out blurry and less like you). Returns (ok, message)."""
    global _cas
    if _cas is None:
        _cas = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
    im = cv2.imdecode(np.fromfile(src, np.uint8), cv2.IMREAD_COLOR) if isinstance(src, str) else src
    if im is None:
        return False, '读不了这张图片'
    H, W = im.shape[:2]
    g = cv2.equalizeHist(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY))
    fs = _cas.detectMultiScale(g, scaleFactor=1.1, minNeighbors=5, minSize=(max(40, min(W, H) // 12),) * 2)
    if len(fs) == 0:
        return False, '没找到正脸。换一张正脸、光线均匀、脸没被挡住的照片。'
    x, y, w, h = max(fs, key=lambda f: f[2] * f[3])
    # the Haar box is about 1.24x the face width (cheek to cheek) and sits a little high (calibrated 12-02)
    fw = w / 1.24
    cx, cy = x + w / 2, y + h / 2 + 0.075 * fw
    side = fw / share
    x0, y0 = cx - side / 2, cy - side * 0.42
    pad = int(max(0, -x0, -y0, x0 + side - W, y0 + side - H)) + 2
    big = cv2.copyMakeBorder(im, pad, pad, pad, pad, cv2.BORDER_REPLICATE)
    crop = big[int(y0 + pad):int(y0 + pad + side), int(x0 + pad):int(x0 + pad + side)]
    out = cv2.resize(crop, (512, 512), interpolation=cv2.INTER_AREA if side > 512 else cv2.INTER_CUBIC)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    cv2.imencode('.png', out)[1].tofile(out_path)
    msg = f'裁好了：脸大约占画面宽度的 {int(share * 100)}%'
    if fw < 230:
        msg += f'。原图里的脸只有 {int(fw)} 像素宽，放大后可能偏糊，最好换一张脸更大、更清楚的照片'
    if pad > side * 0.08:
        msg += '。照片四周不够，边上是补出来的，最好换一张胸口以上、头顶留空的照片'
    return True, msg


def release_gpu():
    """unload the avatar model so another model (AI 换装) gets the GPU memory; the next video loads it again"""
    _pipe.clear()
    if 'torch' in sys.modules:
        import torch
        torch.cuda.empty_cache()


def dress_look(photo, preset, custom='', name='', progress=None):
    """AI 换装: the same person in other clothes and another background, saved as a work look.
    Returns (record, message)."""
    import studio_dress as sd
    t0 = time.time()
    prompt = sd.prompt_for(preset, custom)
    release_gpu()
    out = sd.dress(photo, prompt, progress=progress)
    record, msg = LOOKS.save((name or '').strip() or sd.short_name(preset), out, crop_face)
    secs = time.time() - t0
    log(f'换装 {record["name"]}：{secs:.0f} 秒')
    return record, f'{msg}，用时 {secs:.0f} 秒'


def roles():
    if not os.path.isdir(SCEN):
        return []
    return sorted(d for d in os.listdir(SCEN) if os.path.isdir(os.path.join(SCEN, d)) and not d.startswith(('_', '.')))


def scenario_dir(role):
    role = (role or '').strip()
    if (not role or role in ('.', '..') or role.endswith('.')
            or any(c in role for c in '\\/:*?"<>|') or any(ord(c) < 32 for c in role)):
        raise ValueError('请填写岗位名，不要使用路径或文件名中的特殊字符')
    return os.path.join(SCEN, role)


def resolve_face(role, look_id=None):
    """An explicit saved look changes the picture, never the role's knowledge or voice."""
    directory = scenario_dir(role)
    if look_id:
        return LOOKS.resolve(look_id)
    face = os.path.join(directory, 'face.png')
    if not os.path.isfile(face):
        raise ValueError('这个岗位还没有照片，请选择一个工作形象，或在第 1 步裁一张岗位照片')
    return face


# ---------------------------------------------------------------- 2 script
STYLE = ('写法：平实自然的中文口语，像对着镜头说话；不要自问自答，不要排比和对仗，不要破折号，不要表情符号，不堆语气词。')


def llm(system, user, temp=0.5):
    s = settings()
    body = {'model': s['llm_model'], 'temperature': temp, 'reasoning_effort': 'none',
            'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]}
    req = urllib.request.Request(s['llm_url'].rstrip('/') + '/chat/completions', data=json.dumps(body).encode('utf-8'),
                                 headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ollama'})
    with urllib.request.urlopen(req, timeout=300) as r:
        t = json.load(r)['choices'][0]['message']['content']
    return re.sub(r'<think>.*?</think>', '', t, flags=re.S).strip()


def script_from_material(role, topic, chars=200):
    return mv.write_script(role, topic, chars, True, settings())


def suggest_points(script, kind='要点'):
    """a title (<=14) and three short points (<=12) for the vertical short or the product page"""
    t = llm('你帮短视频做封面标题和要点。' + STYLE + '只用稿子里有的内容。只输出 JSON：'
            '{"title": "不超过14个字", "points": ["不超过12个字", "…", "…"]}', f'{kind}，稿子：\n{script}', 0.4)
    j = json.loads(t[t.find('{'):t.rfind('}') + 1])
    return j['title'], j['points'][:3]


def script_to_lesson(script, n=3):
    """split a script into n slides; returned as the editable lesson text (see parse_lesson)"""
    t = llm('你把一段讲稿排成课件。' + STYLE + f'分成 {n} 页，讲稿原话尽量保留，只按内容切开。只输出 JSON：'
            '{"title": "课名，不超过16个字", "slides": [{"heading": "不超过14个字", "bullets": ["不超过18个字", "…", "…"], '
            '"say": "这一页要念的原话"}]}', script, 0.3)
    j = json.loads(t[t.find('{'):t.rfind('}') + 1])
    return lesson_text(j)


def lesson_text(j):
    out = [f"# {j['title']}"]
    for s in j['slides']:
        out += ['', f"## {s['heading']}"] + [f'- {b}' for b in s['bullets']] + [f"> {s['say']}"]
    return '\n'.join(out)


def parse_lesson(text):
    """# 课名 / ## 页标题 / - 要点 / > 这一页要说的话"""
    title, slides = '', []
    for ln in text.splitlines():
        ln = ln.strip()
        if ln.startswith('## '):
            slides.append({'heading': ln[3:].strip(), 'bullets': [], 'say': ''})
        elif ln.startswith('# '):
            title = ln[2:].strip()
        elif ln.startswith('- ') and slides:
            slides[-1]['bullets'].append(ln[2:].strip())
        elif ln.startswith('>') and slides:
            slides[-1]['say'] += ln[1:].strip()
    slides = [s for s in slides if s['say']]
    if not slides:
        raise ValueError('课件里没有要念的话（每页要有一行以 > 开头的讲稿）')
    return title or slides[0]['heading'], slides


# ---------------------------------------------------------------- 3 voice
def narrate_segments(texts, gap=0.45):
    """each text voiced sentence by sentence with your voice; returns audio (24 kHz), captions, segment bounds"""
    port = int(settings().get('tts_port', 8283))
    audio, caps, bounds, t = [np.zeros(int(0.3 * mv.SR), np.float32)], [], [], 0.3
    for k, text in enumerate(texts):
        a, c = mv.narrate(mv.pieces(text), port)          # starts with 0.3 s silence, ends with 0.4 s
        a = a[int(0.3 * mv.SR):]
        bounds.append((t, t + len(a) / mv.SR))
        caps += [(t + s - 0.3, t + e - 0.3, x) for s, e, x in c]
        audio.append(a)
        t += len(a) / mv.SR
        if k < len(texts) - 1:
            audio.append(np.zeros(int(gap * mv.SR), np.float32))
            t += gap
    return np.concatenate(audio), caps, bounds


# ---------------------------------------------------------------- 4 picture (FlashHead, kept loaded)
_pipe = {}


def _flashhead(model_type, face):
    import flash_head  # noqa: F401  (path set below)
    from flash_head.inference import get_base_data, get_pipeline
    if model_type not in _pipe:
        for k in list(_pipe):                      # one model on the GPU at a time
            del _pipe[k]
        import torch
        torch.cuda.empty_cache()
        with contextlib.redirect_stdout(io.StringIO()):
            _pipe[model_type] = {'pipe': get_pipeline(world_size=1, ckpt_dir=mv.CKPT, model_type=model_type,
                                                      wav2vec_dir=mv.W2V), 'face': None}
    p = _pipe[model_type]
    # A default role photo may be replaced at the same path between renders.
    with open(face, 'rb') as f:
        face_key = (face, hashlib.sha256(f.read()).digest())
    if p['face'] != face_key:
        with contextlib.redirect_stdout(io.StringIO()):
            get_base_data(p['pipe'], cond_image_path_or_dir=face, base_seed=42, use_face_crop=False)
        p['face'] = face_key
    return p['pipe']


def render_avatar(face, wav, model_type='lite', progress=None):
    """frames (N, 512, 512, 3) uint8 RGB of the photo saying the wav"""
    import librosa
    import warnings
    warnings.filterwarnings('ignore')
    cwd = os.getcwd()
    os.chdir(mv.FH)
    if mv.FH not in sys.path:
        sys.path.insert(0, mv.FH)
    os.environ.setdefault('XFORMERS_IGNORE_FLASH_VERSION_CHECK', '1')
    try:
        import flash_head.src.pipeline.flash_head_pipeline as fhp
        fhp.COMPILE_MODEL = fhp.COMPILE_VAE = False
        from flash_head.inference import get_audio_embedding, get_infer_params, run_pipeline
        if model_type == 'pro':
            mv.ensure_pro()
        pipe = _flashhead(model_type, os.path.abspath(face))
        pr = get_infer_params()
        sr, fps, frame_num, motion = pr['sample_rate'], pr['tgt_fps'], pr['frame_num'], pr['motion_frames_num']
        sl = frame_num - motion
        speech, _ = librosa.load(wav, sr=sr, mono=True)
        n_out = int(len(speech) / sr * fps)
        speech = np.concatenate([speech, np.zeros(sr * 2, np.float32)])
        emb = get_audio_embedding(pipe, speech)
        chunks = [emb[:, i * sl:i * sl + frame_num].contiguous() for i in range((emb.shape[1] - frame_num) // sl)]
        out, done = [], 0
        for k, c in enumerate(chunks):
            with contextlib.redirect_stdout(io.StringIO()):
                v = run_pipeline(pipe, c)
            if k:
                v = v[motion:]
            v = v.cpu().numpy().astype(np.uint8)[:max(0, n_out - done)]
            out.append(v)
            done += len(v)
            if progress is not None:
                progress(min(1.0, done / max(1, n_out)))
            if done >= n_out:
                break
        return np.concatenate(out)
    finally:
        os.chdir(cwd)


# ---------------------------------------------------------------- 5 layout
def _rounded(s, r):
    m = np.zeros((s, s), np.uint8)
    cv2.rectangle(m, (r, 0), (s - r, s), 255, -1)
    cv2.rectangle(m, (0, r), (s, s - r), 255, -1)
    for cx, cy in ((r, r), (s - r, r), (r, s - r), (s - r, s - r)):
        cv2.circle(m, (cx, cy), r, 255, -1)
    return (cv2.GaussianBlur(m, (3, 3), 0).astype(np.float32) / 255)[..., None]


def _paste(dst, src, x, y, alpha):
    h, w = src.shape[:2]
    roi = dst[y:y + h, x:x + w].astype(np.float32)
    dst[y:y + h, x:x + w] = (roi * (1 - alpha) + src * alpha).astype(np.uint8)


def _wrap(d, text, f, width):
    lines, cur = [], ''
    for ch in text:
        if d.textlength(cur + ch, font=f) > width and cur:
            lines.append(cur)
            cur = ch
        else:
            cur += ch
    return lines + ([cur] if cur else [])


def _caption(d, W, text, y, f, maxw):
    for k, ln in enumerate(_wrap(d, text, f, maxw)):
        tw = d.textlength(ln, font=f)
        yy = y + k * (f.size + 18)
        d.rounded_rectangle(((W - tw) / 2 - 22, yy - 10, (W + tw) / 2 + 22, yy + f.size + 14), radius=14,
                            fill=(0, 0, 0, 165))
        d.text(((W - tw) / 2, yy), ln, font=f, fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))


def _fit(path, w, h):
    im = Image.open(path).convert('RGB')
    s = min(w / im.width, h / im.height)
    return im.resize((int(im.width * s), int(im.height * s)), Image.LANCZOS)


def _finish(tmp, audio24, lead, caps, out_mp4):
    """put the voice (with `lead` seconds of silence first) on the silent video tmp, write the .srt next to out_mp4"""
    wav = out_mp4.replace('.mp4', '.wav')
    a48 = subprocess.run(['ffmpeg', '-v', 'error', '-f', 'f32le', '-ar', str(mv.SR), '-ac', '1', '-i', '-', '-ar', str(SR_OUT),
                          '-f', 'f32le', '-'], input=audio24.astype(np.float32).tobytes(), capture_output=True).stdout
    a48 = np.frombuffer(a48, np.float32)
    a48 = np.concatenate([np.zeros(int(lead * SR_OUT), np.float32), a48])
    sf.write(wav, a48, SR_OUT, subtype='PCM_16')
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', tmp, '-i', wav, '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k',
                    '-shortest', out_mp4], check=True)
    os.remove(tmp)
    os.remove(wav)
    mv.srt([(a + lead, b + lead, x) for a, b, x in caps], out_mp4.replace('.mp4', '.srt'))
    return out_mp4


def compose_avatar(frames, audio24, caps, out_mp4):
    """「只出数字人」: only her talking picture, at the size FlashHead draws it (512 square), with no title, points or
    burnt-in caption, for people who lay the video out in their own editor (12-08, her call: the three templates are
    fixed layouts). The captions come as the .srt next to it."""
    n, h, w = frames.shape[:3]
    tmp = out_mp4.replace('.mp4', '_v.mp4')
    ff = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{w}x{h}', '-r',
                           str(FPS), '-i', '-', '-c:v', 'libx264', '-crf', '16', '-preset', 'veryfast', '-pix_fmt', 'yuv420p',
                           tmp], stdin=subprocess.PIPE)
    for fr in frames:
        ff.stdin.write(np.ascontiguousarray(fr).tobytes())
    ff.stdin.close()
    ff.wait()
    return _finish(tmp, audio24, 0.0, caps, out_mp4)


def compose(kind, data, frames, audio24, caps, bounds, out_mp4):
    """kind: short | lesson | product | avatar. Writes out_mp4 (+ .srt next to it)."""
    if kind == 'avatar':
        return compose_avatar(frames, audio24, caps, out_mp4)
    W, H = (1080, 1920) if kind == 'short' else (1920, 1080)
    lead = 2.0 if kind == 'lesson' else 0.0             # the lesson opens on a title card
    n = len(frames)
    total = lead + n / FPS
    tmp = out_mp4.replace('.mp4', '_v.mp4')
    ff = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r',
                           str(FPS), '-i', '-', '-c:v', 'libx264', '-crf', '18', '-preset', 'veryfast', '-pix_fmt', 'yuv420p',
                           tmp], stdin=subprocess.PIPE)
    if kind == 'short':
        S, al = 1000, _rounded(1000, 40)
    else:
        S, al = 470, _rounded(470, 30)
    prod = _fit(data['image'], 1060, 640) if kind == 'product' and data.get('image') else None
    cap_y, cap_f, cap_w = (1190, font(True, 50), W - 120) if kind == 'short' else (960, font(True, 44), W - 200)
    layers, cap_cache = {}, {}

    def layer(state):
        """the static picture for one state: background, title, the points or bullets shown so far, frames"""
        if state in layers:
            return layers[state]
        pil = Image.new('RGB', (W, H), BG)
        d = ImageDraw.Draw(pil, 'RGBA')
        if state[0] == 'card':
            for txt, f, y, c in ((data['title'], font(True, 86), 420, TXT), (data.get('sub', ''), font(False, 40), 560, SUB)):
                d.text(((W - d.textlength(txt, font=f)) / 2, y), txt, font=f, fill=c)
        elif state[0] == 'short':
            ft = font(True, 76)
            d.text(((W - d.textlength(data['title'], font=ft)) / 2, 120), data['title'], font=ft, fill=TXT)
            if data.get('sub'):
                d.text(((W - d.textlength(data['sub'], font=font(False, 34))) / 2, 225), data['sub'], font=font(False, 34), fill=SUB)
            for k, p in enumerate((data.get('points') or [])[:state[1]]):
                y = 1440 + k * 130
                d.rounded_rectangle((90, y, W - 90, y + 104), radius=22, fill=(48, 42, 50, 255))
                d.text((130, y + 22), f'{k + 1}', font=font(True, 56), fill=ACC)
                d.text((210, y + 26), p, font=font(True, 50), fill=TXT)
        elif state[0] == 'lesson':
            sl = data['slides'][state[1]]
            d.rectangle((60, 60, 1370, 900), fill=PANEL)
            d.rectangle((1400, 290, 1400 + S + 20, 290 + S + 20), outline=ACC, width=3)
            d.text((120, 110), sl['heading'], font=font(True, 64), fill=ACC)
            d.text((1210, 820), f'{state[1] + 1} / {len(bounds)}', font=font(False, 34), fill=SUB)
            for k, bl in enumerate(sl['bullets'][:state[2]]):
                y = 280 + k * 150
                d.ellipse((130, y + 18, 152, y + 40), fill=ACC)
                d.text((185, y), bl, font=font(True, 50), fill=TXT)
            d.text((1410 + (S - d.textlength(data.get('name', ''), font=font(True, 36))) / 2, 790), data.get('name', ''),
                   font=font(True, 36), fill=TXT)
        else:   # product
            d.rectangle((1400, 290, 1400 + S + 20, 290 + S + 20), outline=ACC, width=3)
            d.text((80, 60), data['title'], font=font(True, 64), fill=ACC)
            if prod is not None:
                d.rounded_rectangle((60, 170, 1180, 830), radius=26, fill=(255, 255, 255, 255))
                pil.paste(prod, (60 + (1120 - prod.width) // 2, 170 + (660 - prod.height) // 2))
            for k, p in enumerate((data.get('points') or [])[:state[1]]):
                x = 80 + k * 370
                d.rounded_rectangle((x, 850, x + 350, 925), radius=20, fill=(255, 186, 92, 255))
                d.text((x + (350 - d.textlength(p, font=font(True, 36))) / 2, 865), p, font=font(True, 36), fill=(30, 26, 32))
        layers[state] = np.asarray(pil).copy()
        return layers[state]

    def caption_layer(text):
        """the caption drawn once on a transparent strip: (top y, rgb, alpha)"""
        if text not in cap_cache:
            strip = Image.new('RGBA', (W, min(260, H - (cap_y - 20))), (0, 0, 0, 0))
            _caption(ImageDraw.Draw(strip, 'RGBA'), W, text, 20, cap_f, cap_w)
            a = np.asarray(strip).astype(np.float32)
            cap_cache[text] = (cap_y - 20, a[..., :3], a[..., 3:] / 255)
        return cap_cache[text]

    for i in range(int(total * FPS)):
        t = i / FPS
        ta = t - lead
        if kind == 'lesson' and t < lead:
            ff.stdin.write(layer(('card',)).tobytes())
            continue
        # everything except her picture and the caption only changes when a point or a slide appears: draw it
        # once per state and reuse it (drawing text every frame was the slowest step)
        if kind == 'short':
            pts = data.get('points') or []
            state = ('short', sum(ta >= (k + 1) * (n / FPS) / (len(pts) + 1) for k in range(len(pts))))
        elif kind == 'lesson':
            si = next((k for k, (a, b) in enumerate(bounds) if ta < b + 0.45), len(bounds) - 1)
            a, b = bounds[si]
            nb = len(data['slides'][si]['bullets'])
            state = ('lesson', si, sum(ta >= a + k * (b - a) / (max(1, nb) + 0.6) for k in range(nb)))
        else:
            pts = data.get('points') or []
            state = ('product', sum(ta >= (k + 0.5) * (n / FPS) / (len(pts) + 0.5) for k in range(len(pts))))
        img = layer(state).copy()
        fr = frames[min(n - 1, int(ta * FPS))]
        if kind == 'short':
            _paste(img, cv2.resize(fr, (S, S), interpolation=cv2.INTER_CUBIC), 40, 300, al)
        else:
            _paste(img, cv2.resize(fr, (S, S), interpolation=cv2.INTER_AREA), 1410, 300, al)
        cur = next((x for a_, b_, x in caps if a_ <= ta < b_), '')
        if cur:
            y0, rgb, alpha = caption_layer(cur)
            roi = img[y0:y0 + rgb.shape[0]].astype(np.float32)
            img[y0:y0 + rgb.shape[0]] = (roi * (1 - alpha) + rgb * alpha).astype(np.uint8)
        ff.stdin.write(img.tobytes())
    ff.stdin.close()
    ff.wait()
    return _finish(tmp, audio24, lead, caps, out_mp4)


# ---------------------------------------------------------------- 7 batch
BATCH_SEP = '==='


def parse_batch(kind, text):
    """Several videos in one text, separated by a line that is only ===.
    横屏课程: each part is either a lesson already in the slide format (# 课名 / ## 页标题 / - 要点 / > 要说的话), used
    as it is, or a plain script (optionally a first line '# 课名'), which batch() lays out as slides with the language
    model, the same step as the 「把稿子排成课件」 button (12-08: viewers paste scripts, nobody learns the format).
    竖屏口播 / 产品介绍: each part is '# 标题', '- 要点或卖点' lines (up to three), and the script as the other lines.
    只出数字人: the same, but only the script is used ('# 标题' just names the file in the report).
    Returns a list of dicts for make()."""
    parts = [p.strip() for p in re.split(r'^\s*===\s*$', text or '', flags=re.M) if p.strip()]
    if not parts:
        raise ValueError('没有内容。每条视频之间用单独一行 === 隔开')
    jobs = []
    for k, p in enumerate(parts, 1):
        if kind == 'lesson':
            if re.search(r'^\s*##\s', p, flags=re.M):
                title, _ = parse_lesson(p)          # checks the format, raises a clear error
                jobs.append({'lesson': p, 'name': title})
                continue
            lines = [ln.strip() for ln in p.splitlines() if ln.strip()]
            title = lines[0][2:].strip() if lines[0].startswith('# ') else ''
            raw = ''.join(lines[1:] if title else lines)
            if not raw:
                raise ValueError(f'第 {k} 条只有课名，没有讲稿')
            jobs.append({'raw': raw, 'title': title, 'name': title or f'第 {k} 课'})
            continue
        title, points, script = '', [], []
        for ln in p.splitlines():
            s = ln.strip()
            if s.startswith('# '):
                title = s[2:].strip()
            elif s.startswith('- '):
                points.append(s[2:].strip())
            elif s:
                script.append(s)
        if not script:
            raise ValueError(f'第 {k} 条没有稿子（# 标题、- 要点以外的文字就是稿子）')
        jobs.append({'script': ''.join(script), 'title': title, 'points': points[:3], 'name': title or f'第 {k} 条'})
    return jobs


def raw_to_lesson(raw, title, k):
    """a plain lesson script from the batch as slide text: about one page per 130 characters (1 to 5 pages);
    the batch's own 「# 课名」 line wins over the model's title"""
    n = max(1, min(5, round(len(raw) / 130)))
    try:
        lesson = script_to_lesson(raw, n)
        parse_lesson(lesson)
    except (OSError, ValueError, KeyError) as e:
        raise ValueError(f'第 {k} 条是普通讲稿，排成课件要用大模型，这一步没成功（{e}）。'
                         '看一下大模型有没有打开（settings.json 里的 llm_url），或者这一条按课件格式写：'
                         '## 页标题 / - 要点 / > 这一页要说的话')
    if title:
        lesson = re.sub(r'^# .*$', f'# {title}', lesson, count=1, flags=re.M)
    return lesson


def batch(kind, role, text, image=None, quality='lite', progress=None, look_id=None):
    """make() for every part of a batch text, one after another (the GPU does one video at a time).
    Returns (list of mp4 paths, report)."""
    jobs = parse_batch(kind, text)
    t0 = time.time()
    outs, lines, vids = [], [], []
    for k, j in enumerate(jobs):
        def sub(f, desc='', k=k):
            if progress is not None:
                progress((k + f) / len(jobs), f'第 {k + 1}/{len(jobs)} 条：{desc}')
        ts = time.time()
        if 'raw' in j:
            sub(0.0, '把讲稿排成课件')
            j['lesson'] = raw_to_lesson(j['raw'], j['title'], k + 1)
        mp4, one = make(kind, role, script=j.get('script'), lesson=j.get('lesson'), title=j.get('title', ''),
                        points=j.get('points'), image=image, quality=quality, progress=sub, look_id=look_id)
        outs.append(mp4)
        m = re.search(r'视频 (\d+) 秒', one)
        vids.append(int(m.group(1)) if m else 0)
        lines.append(f'{k + 1}. {j["name"]}：视频 {vids[-1]} 秒，用时 {time.time() - ts:.0f} 秒')
    total = time.time() - t0
    rep = (f'{len(jobs)} 条视频，共 {sum(vids)} 秒；一共用时 {total:.0f} 秒（{"Pro" if quality == "pro" else "Lite"}）\n'
           + '\n'.join(lines))
    log(rep.replace('\n', ' | '))
    return outs, rep


# ---------------------------------------------------------------- 6 one call
def make(kind, role, script=None, lesson=None, title='', points=None, image=None, quality='lite', progress=None, look_id=None):
    """kind short/product/avatar need `script`; kind lesson needs `lesson` (the lesson text). Returns (mp4, report)."""
    t0 = time.time()
    directory = scenario_dir(role)
    if not os.path.isdir(directory):
        raise ValueError('岗位不存在，请先在第 1 步保存岗位资料')
    role = os.path.basename(directory)
    face = resolve_face(role, look_id)
    if kind == 'lesson':
        ltitle, slides = parse_lesson(lesson)
        texts = [s['say'] for s in slides]
        data = {'title': ltitle, 'slides': slides, 'sub': 'Builder² 口播工作台', 'name': role}
    else:
        texts = [re.sub(r'\s+', '', script or '')]
        if not texts[0]:
            raise ValueError('稿子是空的')
        data = {'title': title or role, 'points': [p for p in (points or []) if p.strip()][:3], 'image': image,
                'sub': role}
    if progress is not None:
        progress(0.02, '配音中')
    audio, caps, bounds = narrate_segments(texts)
    t1 = time.time()
    os.makedirs(OUT_DIR, exist_ok=True)
    stem = os.path.join(OUT_DIR, f'{role}_{kind}_{time.strftime("%Y%m%d_%H%M%S")}')
    wav = stem + '_voice.wav'
    sf.write(wav, audio, mv.SR, subtype='PCM_16')
    if progress is not None:
        progress(0.15, '出数字人画面')
    frames = render_avatar(face, wav, quality,
                           (lambda f: progress(0.15 + 0.65 * f, '出数字人画面')) if progress is not None else None)
    os.remove(wav)
    t2 = time.time()
    if progress is not None:
        progress(0.82, '合成视频')
    out = compose(kind, data, frames, audio, caps, bounds, stem + '.mp4')
    t3 = time.time()
    secs = len(audio) / mv.SR
    rep = (f'视频 {secs + (2 if kind == "lesson" else 0):.0f} 秒；配音 {t1 - t0:.0f} 秒，'
           f'数字人画面（{"Pro" if quality == "pro" else "Lite"}）{t2 - t1:.0f} 秒，合成 {t3 - t2:.0f} 秒，'
           f'一共 {t3 - t0:.0f} 秒。\n{out}')
    log(rep.replace('\n', ' | '))
    return out, rep
