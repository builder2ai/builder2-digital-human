"""Download the models of the real-time avatar into the install folder (install.ps1 step 6 runs this).

  SenseVoiceSmall (ASR, Hugging Face FunAudioLLM/SenseVoiceSmall,
                   ModelScope iic/SenseVoiceSmall as the fallback)   OpenAvatarChat\\models\\iic\\SenseVoiceSmall
  SoulX-FlashHead Lite + its LTX VAE (Soul-AILab)                OpenAvatarChat\\models\\SoulX-FlashHead-1_3B
  wav2vec2-base-960h (audio features for FlashHead, Meta)        OpenAvatarChat\\models\\wav2vec2-base-960h
  Qwen3-TTS-12Hz-1.7B-Base (voice, Qwen)                         tts\\models\\Qwen3-TTS-12Hz-1.7B-Base
  campplus.onnx (CAM++ speaker model for the voice check,
                 the copy in FunAudioLLM/CosyVoice2-0.5B)        tts\\models\\campplus.onnx
Files already there are skipped, so it can be run again after a broken download.
usage (OpenAvatarChat\\.venv python): download_models.py <install folder>
"""
import os
import sys
import time

ROOT = os.path.abspath(sys.argv[1])
OAC_MODELS = os.path.join(ROOT, 'OpenAvatarChat', 'models')
TTS_MODELS = os.path.join(ROOT, 'tts', 'models')
os.makedirs(OAC_MODELS, exist_ok=True)
os.makedirs(TTS_MODELS, exist_ok=True)
# OpenAvatarChat's demo.py sets the ModelScope cache to its own folder, and ModelScope keeps models in <cache>\models,
# so SenseVoice lands in OpenAvatarChat\models\iic--SenseVoiceSmall, where the running avatar looks for it
os.environ['MODELSCOPE_CACHE'] = os.path.join(ROOT, 'OpenAvatarChat')

from huggingface_hub import hf_hub_download, snapshot_download  # noqa: E402


def size(path):
    if os.path.isfile(path):
        return os.path.getsize(path)
    return sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(path) for f in fs if '.cache' not in d)


def step(label, fn, path):
    t0 = time.time()
    print(f'\n--- {label}', flush=True)
    fn()
    print(f'    {path}  {size(path) / 1e9:.2f} GB  ({time.time() - t0:.0f} s)', flush=True)


SV = os.path.join(OAC_MODELS, 'iic', 'SenseVoiceSmall')   # the ASR handler and transcribe.py load this folder first


def sensevoice():
    # Hugging Face first (FunAudioLLM's own copy, same files as ModelScope iic/SenseVoiceSmall); ModelScope only if that
    # fails. 12-05 fresh install: ModelScope stalled at a few kB/s outside mainland China, Hugging Face did not.
    try:
        snapshot_download('FunAudioLLM/SenseVoiceSmall', local_dir=SV,
                          allow_patterns=['model.pt', 'config.yaml', 'configuration.json', 'am.mvn', '*.bpe.model'])
    except Exception as e:  # noqa: BLE001
        print(f'    Hugging Face 下载失败（{e}），改从 ModelScope 下载', flush=True)
        from modelscope import snapshot_download as ms_download
        ms_download('iic/SenseVoiceSmall', local_dir=SV)


step('SenseVoiceSmall', sensevoice, SV)
fh = os.path.join(OAC_MODELS, 'SoulX-FlashHead-1_3B')
step('SoulX-FlashHead Lite', lambda: snapshot_download(
    'Soul-AILab/SoulX-FlashHead-1_3B', local_dir=fh,
    allow_patterns=['Model_Lite/*', 'VAE_LTX/*', 'config.json', 'model_index.json']), fh)
w2v = os.path.join(OAC_MODELS, 'wav2vec2-base-960h')
step('wav2vec2-base-960h', lambda: snapshot_download(
    'facebook/wav2vec2-base-960h', local_dir=w2v, allow_patterns=['*.json', 'model.safetensors']), w2v)
tts = os.path.join(TTS_MODELS, 'Qwen3-TTS-12Hz-1.7B-Base')
step('Qwen3-TTS-12Hz-1.7B-Base', lambda: snapshot_download('Qwen/Qwen3-TTS-12Hz-1.7B-Base', local_dir=tts), tts)
cam = os.path.join(TTS_MODELS, 'campplus.onnx')
step('CAM++ (campplus.onnx)', lambda: hf_hub_download('FunAudioLLM/CosyVoice2-0.5B', 'campplus.onnx',
                                                      local_dir=TTS_MODELS), cam)
print('\nMODELS_DONE', flush=True)
