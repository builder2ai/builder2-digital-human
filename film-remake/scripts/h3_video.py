"""用完整版 MiniMax H3（ref2va + 4 步 turbo）把首帧做成视频（ComfyUI API）。

每个镜头 3 到 5 秒。内存要求很高（我们在 DGX Spark 上跑，100 GB 以上），家用电脑跑不了；
想在家用电脑上做，要换成别的视频模型，这个脚本里的 graph() 要重写。
可以断点续做：已经有的视频会跳过。

用法：python h3_video.py plan.json <首帧文件夹> <输出文件夹> [种子=1] [镜头号,镜头号,...]

环境变量：
  COMFY_VIDEO_URL  视频用的 ComfyUI，默认 http://127.0.0.1:8188
  COMFY_HOME       这个 ComfyUI 的根目录，默认 ~/comfyui/ComfyUI（用到里面的 input 和 output）
"""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from plan import Plan  # noqa: E402

API = os.environ.get('COMFY_VIDEO_URL', 'http://127.0.0.1:8188')
HOME = os.path.expanduser(os.environ.get('COMFY_HOME', '~/comfyui/ComfyUI'))
C_IN, C_OUT = os.path.join(HOME, 'input', 'remake'), os.path.join(HOME, 'output')
W, H = 1344, 768


def graph(prompt, n, seed, img, tag):
    g = {
        'clip': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': 'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors', 'type': 'minimax', 'device': 'default'}},
        'vae': {'class_type': 'VAELoader', 'inputs': {'vae_name': 'minimax_h3_video_vae_fp16.safetensors'}},
        'avae': {'class_type': 'VAELoader', 'inputs': {'vae_name': 'minimax_h3_audio_vae_fp32.safetensors'}},
        'noise': {'class_type': 'RandomNoise', 'inputs': {'noise_seed': seed}},
        'unet': {'class_type': 'UNETLoader', 'inputs': {'unet_name': 'minimax_h3_ref2va_pruned_int8_convrot.safetensors', 'weight_dtype': 'default'}},
        'lora': {'class_type': 'LoraLoaderModelOnly', 'inputs': {'model': ['unet', 0], 'lora_name': 'minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors', 'strength_model': 1.0}},
        'sigmas': {'class_type': 'BasicScheduler', 'inputs': {'model': ['unet', 0], 'scheduler': 'simple', 'steps': 4, 'denoise': 1.0}},
        'sampler': {'class_type': 'KSamplerSelect', 'inputs': {'sampler_name': 'res_multistep'}},
        'cond': {'class_type': 'MiniMaxH3ReferenceToVideo', 'inputs': {'clip': ['clip', 0], 'prompt': prompt, 'width': W, 'height': H, 'length': n, 'ref_image_size': 'match', 'vae': ['vae', 0], 'audio_vae': ['avae', 0]}},
        'kload': {'class_type': 'LoadImage', 'inputs': {'image': img}},
        'kscale': {'class_type': 'ImageScale', 'inputs': {'image': ['kload', 0], 'upscale_method': 'lanczos', 'width': W, 'height': H, 'crop': 'center'}},
        'ref0': {'class_type': 'LoadImage', 'inputs': {'image': img}},
    }
    g['cond']['inputs']['ref_images.ref_image_0'] = ['ref0', 0]
    g['guide'] = {'class_type': 'MiniMaxH3AddGuide', 'inputs': {'positive': ['cond', 0], 'latent': ['cond', 1], 'frame_idx': 0, 'vae': ['vae', 0], 'image': ['kscale', 0]}}
    g['guider'] = {'class_type': 'BasicGuider', 'inputs': {'model': ['lora', 0], 'conditioning': ['guide', 0]}}
    g['run'] = {'class_type': 'SamplerCustomAdvanced', 'inputs': {'noise': ['noise', 0], 'guider': ['guider', 0], 'sampler': ['sampler', 0], 'sigmas': ['sigmas', 0], 'latent_image': ['cond', 1]}}
    g['dec'] = {'class_type': 'VAEDecode', 'inputs': {'samples': ['run', 0], 'vae': ['vae', 0]}}
    g['adec'] = {'class_type': 'VAEDecodeAudio', 'inputs': {'samples': ['run', 0], 'vae': ['avae', 0]}}
    g['video'] = {'class_type': 'CreateVideo', 'inputs': {'images': ['dec', 0], 'audio': ['adec', 0], 'fps': 24.0}}
    g['save'] = {'class_type': 'SaveVideo', 'inputs': {'video': ['video', 0], 'filename_prefix': 'remake/' + tag, 'format': 'auto', 'codec': 'auto'}}
    return g


def call(path, data=None):
    req = urllib.request.Request(API + path, data=json.dumps(data).encode() if data else None, headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=120) as r:
        b = r.read()
        return json.loads(b) if b else {}


def main():
    plan = Plan(sys.argv[1])
    frames_dir, out_dir = sys.argv[2], sys.argv[3]
    seed = int(sys.argv[4]) if len(sys.argv) > 4 else 1
    only = [int(x) for x in sys.argv[5].split(',')] if len(sys.argv) > 5 else plan.ids()
    os.makedirs(C_IN, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)
    for i in only:
        out = os.path.join(out_dir, f'v{i:02d}_s{seed}.mp4')
        src = os.path.join(frames_dir, f'f{i:02d}_s{seed}.png')
        if os.path.exists(out) or not os.path.exists(src):
            continue
        name = f'f{i:02d}_s{seed}.png'
        if plan.flip(i):   # 想要的方向和首帧相反时，先翻转首帧，做完视频再翻回来
            subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', src, '-vf', 'hflip', os.path.join(C_IN, name)], check=True)
        else:
            shutil.copy(src, os.path.join(C_IN, name))
        n, t0 = plan.frames(i), time.time()
        pid = call('/prompt', {'prompt': graph(plan.vid_prompt(i), n, seed, 'remake/' + name, f'v{i:02d}_s{seed}')})['prompt_id']
        while True:
            time.sleep(10)
            try:
                h = call(f'/history/{pid}').get(pid)
            except Exception:
                continue
            if h:
                break
        for f in [f for o in h['outputs'].values() for k in ('images', 'videos', 'gifs') for f in o.get(k, [])]:
            if f['filename'].endswith('.mp4'):
                shutil.copy(os.path.join(C_OUT, f.get('subfolder', ''), f['filename']), out)
        print(json.dumps({'shot': i, 'frames': n, 'status': h['status'].get('status_str'), 'seconds': round(time.time() - t0)}), flush=True)
    print('VIDEO_BATCH_DONE')


if __name__ == '__main__':
    main()
