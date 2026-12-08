"""Local voice server for the real-time avatar: Qwen3-TTS 1.7B Base reads every line with your saved voice profile.

Runs in its own Python environment (tts\\.venv), because Qwen3-TTS needs a newer transformers than OpenAvatarChat.
OpenAvatarChat's handler tts/qwen3tts_local posts one piece of text at a time to http://127.0.0.1:8283/tts and gets a
24 kHz float WAV back. Bound to 127.0.0.1 only.

Files (next to this script unless set by environment variables):
  models/Qwen3-TTS-12Hz-1.7B-Base   the voice model                         TTS_MODEL
  models/campplus.onnx              CAM++ speaker model for the voice check
  ../voice/voice.pt                 your voice profile (make_voice.cmd)      TTS_VOICE_PROFILE
  ../voice/ref.wav                  the recording it was made from           TTS_VOICE_REF
usage: .venv\\Scripts\\python.exe tts_server.py
"""
import io
import os
import threading
import time

import librosa
import numpy as np
import onnxruntime as ort
import soundfile as sf
import torch
import torchaudio
import uvicorn
from fastapi import Body, FastAPI
from fastapi.responses import Response
from qwen_tts.inference.qwen3_tts_model import VoiceClonePromptItem

D = os.path.dirname(os.path.abspath(__file__))
MODEL = os.environ.get('TTS_MODEL', os.path.join(D, 'models', 'Qwen3-TTS-12Hz-1.7B-Base'))
PROFILE = os.environ.get('TTS_VOICE_PROFILE', os.path.join(D, '..', 'voice', 'voice.pt'))
REF = os.environ.get('TTS_VOICE_REF', os.path.join(D, '..', 'voice', 'ref.wav'))
PORT = int(os.environ.get('TTS_PORT', '8283'))
SEED = int(os.environ.get('TTS_SEED', '1'))
OUT_SR = 24000

if not os.path.exists(PROFILE):
    raise SystemExit(f'No voice profile at {PROFILE}. Run make_voice.cmd with a 10-20 s recording first.')

# faster-qwen3-tts (CUDA graphs, about 3x the plain qwen-tts loop on a laptop GPU) wraps the same model and takes the
# same voice profile. TTS_FAST=0 falls back to plain qwen-tts.
FAST = os.environ.get('TTS_FAST', '1') == '1'
if FAST:
    from faster_qwen3_tts import FasterQwen3TTS
    model = FasterQwen3TTS.from_pretrained(MODEL, device='cuda', dtype=torch.bfloat16)
else:
    from qwen_tts import Qwen3TTSModel
    model = Qwen3TTSModel.from_pretrained(MODEL, device_map='cuda:0', dtype=torch.bfloat16, attn_implementation='sdpa')
item = VoiceClonePromptItem(**torch.load(PROFILE, weights_only=False)['item'])
lock = threading.Lock()

# Voice check: a cloned voice sometimes drifts to another speaker, most often on short lines and lines that open
# with an interjection. Live there is no picking afterwards, so every line is compared with your reference recording
# (CAM++ speaker embedding) and redone with the next seed below SIM_MIN, up to TRIES takes; the best take is kept.
# TEMP/TOPK: sampling (upstream default 0.9 / 50); lower = steadier voice, flatter delivery.
SIM_MIN = float(os.environ.get('TTS_SIM_MIN', '0.6'))
TRIES = int(os.environ.get('TTS_TRIES', '3'))
TEMP = float(os.environ.get('TTS_TEMP', '0.9'))
TOPK = int(os.environ.get('TTS_TOPK', '50'))
spk = ort.InferenceSession(os.path.join(D, 'models', 'campplus.onnx'), providers=['CPUExecutionProvider'])


def spk_emb(y, sr):
    w = torch.tensor(y, dtype=torch.float32).reshape(1, -1)
    if sr != 16000:
        w = torchaudio.functional.resample(w, sr, 16000)
    f = torchaudio.compliance.kaldi.fbank(w, num_mel_bins=80, dither=0, sample_frequency=16000)
    e = spk.run(None, {spk.get_inputs()[0].name: (f - f.mean(0, keepdim=True)).unsqueeze(0).numpy()})[0].flatten()
    return e / np.linalg.norm(e)


_ref, _ref_sr = sf.read(REF, dtype='float32')
REF_EMB = spk_emb(_ref.mean(1) if _ref.ndim > 1 else _ref, _ref_sr)


# Length cap: a take that never produces its end token would run to the default 2048 tokens (about 170 s of audio)
# and hang the conversation. The codec runs at 12 tokens/s and Chinese speech at 4-5 characters/s, so 0.4 s per
# character + 3 s is generous. A take that hits the cap is a runaway: scored -1 and redone.
def cap_tokens(text):
    return int(12 * (len(text) * 0.4 + 3))


def generate(text, seed, temp, topk):
    cap = cap_tokens(text)
    with lock:
        torch.manual_seed(seed)
        kw = {'temperature': temp, 'top_k': topk, 'max_new_tokens': cap} if FAST else {'max_new_tokens': cap}
        wavs, sr = model.generate_voice_clone(text, 'Chinese', voice_clone_prompt=[item], **kw)
    w = np.asarray(wavs[0], dtype=np.float32)
    if sr != OUT_SR:
        w = librosa.resample(w, orig_sr=sr, target_sr=OUT_SR)
    return w, len(w) / OUT_SR >= cap / 12 - 0.5


def synth(text, seed=None, temp=None, topk=None, tries=None):
    seed = SEED if seed is None else seed
    best, best_sim, log = None, -1.0, []
    for k in range(TRIES if tries is None else tries):
        w, runaway = generate(text, seed + k, TEMP if temp is None else temp, TOPK if topk is None else topk)
        sim = -1.0 if runaway else float(np.dot(REF_EMB, spk_emb(w, OUT_SR)))
        log.append('cut' if runaway else round(sim, 2))
        if best is None:
            best = w
        if sim > best_sim:
            best, best_sim = w, sim
        if sim >= SIM_MIN:
            break
    return best, best_sim, log


app = FastAPI()


@app.post('/tts')
def tts(payload: dict = Body(...)):
    t0 = time.time()
    w, sim, tries = synth(payload['text'], payload.get('seed'), payload.get('temperature'), payload.get('top_k'),
                          payload.get('tries'))
    buf = io.BytesIO()
    sf.write(buf, w, OUT_SR, format='WAV', subtype='FLOAT')
    print(f'tts {len(payload["text"])} chars -> {len(w) / OUT_SR:.2f}s audio in {time.time() - t0:.2f}s, '
          f'voice check {tries}', flush=True)
    return Response(buf.getvalue(), media_type='audio/wav', headers={'X-Speaker-Sim': f'{sim:.3f}',
                                                                      'X-Tries': str(len(tries))})


if __name__ == '__main__':
    t0 = time.time()
    synth('你好，很高兴见到你。')  # warm-up
    print(f'warm-up {time.time() - t0:.2f}s, VRAM allocated {torch.cuda.memory_allocated() / 2**30:.2f} GB', flush=True)
    uvicorn.run(app, host='127.0.0.1', port=PORT)
