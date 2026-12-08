"""Record an explainer video from your material (not real time): the LLM writes a short script from the scenario's
kb.md, your voice reads it (the same voice server as the live avatar), and FlashHead makes the scenario photo say it.

Without the pressure of real time it can use the slower FlashHead Pro (sharper eyes, glasses and teeth; on a 4090
laptop about 7 s per second of video, Lite about 0.5 s). Pro's weights (about 6 GB) are downloaded the first time.

Output in videos\\:  <scene>_<time>.mp4 (512x512, 25 fps), .srt (captions), .txt (the script).
usage (OpenAvatarChat\\.venv python, make_video.cmd does this for you):
  make_video.py <scene> "<topic>" [--pro] [--chars 220] [--script my_script.txt] [--no-material]
  --script         read your own script instead of letting the LLM write one
  --no-material    write without kb.md (to see what the model makes up on its own)
"""
import argparse
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

import numpy as np
import soundfile as sf

ROOT = os.path.dirname(os.path.abspath(__file__))
OAC = os.path.join(ROOT, 'OpenAvatarChat')
FH = os.path.join(OAC, 'src', 'handlers', 'avatar', 'flashhead', 'SoulX-FlashHead')
CKPT = os.path.join(OAC, 'models', 'SoulX-FlashHead-1_3B')
W2V = os.path.join(OAC, 'models', 'wav2vec2-base-960h')
SR = 24000  # the voice server's rate

WRITE_RULES = ('写稿规则：写一段对着镜头讲的口播稿，平实自然的中文口语，大约 {n} 个字。'
               '不要标题、列表、表情符号和括号里的说明，开头不用语气词，只输出要念的话。')
MATERIAL_RULE = '只根据下面的资料写；资料里没有的内容不写，也不要编数字。'


def read(path):
    with open(path, encoding='utf-8-sig') as f:
        return f.read().strip()


def log(msg):
    print(f'[{time.strftime("%H:%M:%S")}] {msg}', file=sys.__stdout__, flush=True)


# ---------------------------------------------------------------- 1 script
def write_script(scene, topic, chars, material, settings):
    d = os.path.join(ROOT, 'scenarios', scene)
    system = read(os.path.join(ROOT, 'scenarios', 'persona.txt')) + read(os.path.join(d, 'role.txt')) + '\n'
    system += WRITE_RULES.format(n=chars)
    if material:
        system += MATERIAL_RULE + '\n\n【资料】\n' + read(os.path.join(d, 'kb.md'))
    body = {'model': settings['llm_model'], 'temperature': 0.7, 'reasoning_effort': 'none',
            'messages': [{'role': 'system', 'content': system},
                         {'role': 'user', 'content': f'题目：{topic}'}]}
    req = urllib.request.Request(settings['llm_url'].rstrip('/') + '/chat/completions',
                                 data=json.dumps(body).encode('utf-8'),
                                 headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ollama'})
    with urllib.request.urlopen(req, timeout=300) as r:
        text = json.load(r)['choices'][0]['message']['content']
    text = re.sub(r'<think>.*?</think>', '', text, flags=re.S)
    text = re.sub(r'[*#>`_]|（[^）]*）|\([^)]*\)', '', text)
    return re.sub(r'\s+', '', text).strip()


def pieces(text, cut=30):
    """sentences; long ones split at a comma, so every piece is a natural breath"""
    out = []
    for s in re.findall(r'[^。！？；!?;]+[。！？；!?;]?', text):
        s = s.strip()
        while len(s) > cut + 10:
            k = max(s.rfind('，', 0, cut + 10), s.rfind(',', 0, cut + 10))
            if k < 8:
                break
            out.append(s[:k + 1])
            s = s[k + 1:]
        if s:
            out.append(s)
    return out


# ---------------------------------------------------------------- 2 voice
def tts(text, port):
    req = urllib.request.Request(f'http://127.0.0.1:{port}/tts', data=json.dumps({'text': text}).encode('utf-8'),
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=300) as r:
        w, sr = sf.read(io.BytesIO(r.read()), dtype='float32')
    assert sr == SR
    return w


def narrate(parts, port):
    audio, caps, t = [np.zeros(int(0.3 * SR), np.float32)], [], 0.3
    for p in parts:
        w = tts(p, port)
        caps.append((t, t + len(w) / SR, p.rstrip('，。,')))
        gap = 0.18 if p.endswith(('，', ',')) else 0.35
        audio += [w, np.zeros(int(gap * SR), np.float32)]
        t += len(w) / SR + gap
    audio.append(np.zeros(int(0.4 * SR), np.float32))  # end on a closed mouth
    return np.concatenate(audio), caps


def srt(caps, path):
    f = lambda s: f'{int(s // 3600):02d}:{int(s % 3600 // 60):02d}:{int(s % 60):02d},{int(s % 1 * 1000):03d}'
    with open(path, 'w', encoding='utf-8') as fh:
        for i, (a, b, x) in enumerate(caps, 1):
            fh.write(f'{i}\n{f(a)} --> {f(b)}\n{x}\n\n')


# ---------------------------------------------------------------- 3 picture
def ensure_pro():
    if os.path.isdir(os.path.join(CKPT, 'Model_Pro')) and os.path.isdir(os.path.join(CKPT, 'VAE_Wan')):
        return
    log('第一次用 Pro，先下载 FlashHead Pro（约 6 GB）')
    from huggingface_hub import snapshot_download
    snapshot_download('Soul-AILab/SoulX-FlashHead-1_3B', local_dir=CKPT, allow_patterns=['Model_Pro/*', 'VAE_Wan/*'])


def quiet():
    """FlashHead prints a timing line per step; keep the console to our own progress lines"""
    return contextlib.redirect_stdout(io.StringIO())


def render(face, wav, out_mp4, model_type):
    import warnings

    import librosa
    import torch
    import transformers
    from loguru import logger
    warnings.filterwarnings('ignore')
    transformers.logging.set_verbosity_error()
    logger.remove()
    logger.add(sys.stderr, level='WARNING')
    os.chdir(FH)  # FlashHead reads its configs relative to its own folder
    sys.path.insert(0, FH)
    os.environ.setdefault('XFORMERS_IGNORE_FLASH_VERSION_CHECK', '1')
    import flash_head.src.pipeline.flash_head_pipeline as fhp
    fhp.COMPILE_MODEL = fhp.COMPILE_VAE = False  # torch.compile needs Triton, which Windows doesn't have
    from flash_head.inference import get_audio_embedding, get_base_data, get_infer_params, get_pipeline, run_pipeline
    with quiet():
        pipe = get_pipeline(world_size=1, ckpt_dir=CKPT, model_type=model_type, wav2vec_dir=W2V)
        get_base_data(pipe, cond_image_path_or_dir=face, base_seed=42, use_face_crop=False)
    p = get_infer_params()
    sr, fps, frame_num, motion = p['sample_rate'], p['tgt_fps'], p['frame_num'], p['motion_frames_num']
    slice_len = frame_num - motion
    speech, _ = librosa.load(wav, sr=sr, mono=True)
    n_out = int(len(speech) / sr * fps)
    # pad so the last chunk covers the end (the chunking otherwise drops up to one chunk)
    speech = np.concatenate([speech, np.zeros(sr * 2, np.float32)])
    emb = get_audio_embedding(pipe, speech)
    chunks = [emb[:, i * slice_len:i * slice_len + frame_num].contiguous()
              for i in range((emb.shape[1] - frame_num) // slice_len)]
    ff = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', '512x512',
                           '-r', str(fps), '-i', '-', '-i', wav, '-map', '0:v', '-map', '1:a', '-c:v', 'libx264',
                           '-crf', '17', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '192k', '-shortest', out_mp4],
                          stdin=subprocess.PIPE)
    done, t0 = 0, time.time()
    for k, c in enumerate(chunks):
        with quiet():
            v = run_pipeline(pipe, c)
        if k:
            v = v[motion:]
        v = v.cpu().numpy().astype(np.uint8)[:max(0, n_out - done)]
        ff.stdin.write(v.tobytes())
        done += len(v)
        if done >= n_out:
            break
        if k % 10 == 0:
            log(f'    画面 {done / fps:.0f}/{n_out / fps:.0f} 秒')
    ff.stdin.close()
    ff.wait()
    torch.cuda.empty_cache()
    return time.time() - t0, done / fps


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('scene')
    ap.add_argument('topic')
    ap.add_argument('--pro', action='store_true')
    ap.add_argument('--chars', type=int, default=220)
    ap.add_argument('--script')
    ap.add_argument('--no-material', action='store_true')
    a = ap.parse_args()
    settings = json.load(open(os.path.join(ROOT, 'settings.json'), encoding='utf-8-sig'))
    face = os.path.join(ROOT, 'scenarios', a.scene, 'face.png')
    if not os.path.exists(face):
        raise SystemExit(f'No photo at {face}')
    out_dir = os.path.join(ROOT, 'videos')
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.join(out_dir, f'{a.scene}_{time.strftime("%Y%m%d_%H%M%S")}' + ('_nomaterial' if a.no_material else ''))

    t0 = time.time()
    if a.script:
        text = re.sub(r'\s+', '', read(a.script))
        log(f'稿子：{a.script}（{len(text)} 个字）')
    else:
        log(f'1/3 写稿：{settings["llm_model"]}，{"不给资料" if a.no_material else "按资料写"}，题目「{a.topic}」')
        text = write_script(a.scene, a.topic, a.chars, not a.no_material, settings)
        log(f'    {len(text)} 个字，用时 {time.time() - t0:.0f} 秒')
    with open(stem + '.txt', 'w', encoding='utf-8') as fh:
        fh.write(text + '\n')
    print(text, flush=True)

    t1 = time.time()
    parts = pieces(text)
    log(f'2/3 配音：{len(parts)} 句，用你的声音')
    audio, caps = narrate(parts, int(settings.get('tts_port', 8283)))
    wav = stem + '.wav'
    sf.write(wav, audio, SR, subtype='PCM_16')
    srt(caps, stem + '.srt')
    log(f'    {len(audio) / SR:.1f} 秒语音，用时 {time.time() - t1:.0f} 秒')

    model_type = 'pro' if a.pro else 'lite'
    if a.pro:
        ensure_pro()
    log(f'3/3 出画面：FlashHead {model_type.capitalize()}')
    took, secs = render(face, wav, stem + '.mp4', model_type)
    log(f'    {secs:.1f} 秒画面，用时 {took:.0f} 秒')
    os.remove(wav)
    log(f'完成，一共 {time.time() - t0:.0f} 秒：{stem}.mp4')


if __name__ == '__main__':
    main()
