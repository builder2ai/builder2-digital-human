"""用 MiniMax H3-Image 给 plan.json 里的每个镜头出首帧（ComfyUI API）。

人物参考图要先放进 ComfyUI 的 input 文件夹（plan.json 的 refs 里写相对路径）。
可以断点续做：已经有的图会跳过。

用法：python h3_image.py plan.json <输出文件夹> [种子=1] [镜头号,镜头号,...]

环境变量：
  COMFY_IMAGE_URL  出图用的 ComfyUI，默认 http://127.0.0.1:8190
  COMFY_OUT        这个 ComfyUI 的 output 文件夹，默认 ~/comfyui/output
模型文件名按我们的安装写的，见 docs/workflow.md；你的文件名不同就改下面 graph() 里的四个名字。
"""
import json
import os
import shutil
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from plan import Plan  # noqa: E402

API = os.environ.get('COMFY_IMAGE_URL', 'http://127.0.0.1:8190')
COMFY_OUT = os.path.expanduser(os.environ.get('COMFY_OUT', '~/comfyui/output'))
W, H = 2752, 1536


def call(path, data=None):
    req = urllib.request.Request(API + path, data=json.dumps(data).encode() if data is not None else None,
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def graph(prompt, seed, prefix, refs):
    g = {
        'unet': {'class_type': 'UNETLoader', 'inputs': {'unet_name': 'minimax_h3_image_pruned_int8_convrot.safetensors', 'weight_dtype': 'default'}},
        'clip': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': 'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors', 'type': 'minimax', 'device': 'default'}},
        'vae': {'class_type': 'VAELoader', 'inputs': {'vae_name': 'minimax_h3_image_vae_fp16.safetensors'}},
        'cond': {'class_type': 'MiniMaxH3ImageConditioning', 'inputs': {'clip': ['clip', 0], 'vae': ['vae', 0], 'prompt': prompt, 'width': W, 'height': H}},
        'neg': {'class_type': 'ConditioningZeroOut', 'inputs': {'conditioning': ['cond', 0]}},
        'ks': {'class_type': 'KSampler', 'inputs': {'model': ['unet', 0], 'positive': ['cond', 0], 'negative': ['neg', 0], 'latent_image': ['cond', 1],
                                                    'seed': seed, 'steps': 6, 'cfg': 1.0, 'sampler_name': 'euler', 'scheduler': 'simple', 'denoise': 1.0}},
        'dec': {'class_type': 'VAEDecode', 'inputs': {'samples': ['ks', 0], 'vae': ['vae', 0]}},
        'save': {'class_type': 'SaveImage', 'inputs': {'images': ['dec', 0], 'filename_prefix': prefix}},
    }
    for i, r in enumerate(refs, 1):
        g[f'ref{i}'] = {'class_type': 'LoadImage', 'inputs': {'image': r}}
        g['cond']['inputs'][f'images.image_{i}'] = [f'ref{i}', 0]
    return g


def main():
    plan = Plan(sys.argv[1])
    out_dir = sys.argv[2]
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    only = [int(x) for x in sys.argv[4].split(',')] if len(sys.argv) > 4 else plan.ids()
    os.makedirs(out_dir, exist_ok=True)
    pend, t0 = [], time.time()
    for i in only:
        out = os.path.join(out_dir, f'f{i:02d}_s{seed}.png')
        if os.path.exists(out):
            continue
        pid = call('/prompt', {'prompt': graph(plan.img_prompt(i), seed, f'remake/f{i:02d}_s{seed}', plan.refs(i))})['prompt_id']
        pend.append((out, pid))
    for out, pid in pend:           # 一次把所有镜头排进队列，模型只加载一次
        while True:
            h = call(f'/history/{pid}').get(pid)
            if h:
                break
            time.sleep(5)
        for o in h['outputs'].values():
            for f in o.get('images', []):
                shutil.copy(os.path.join(COMFY_OUT, f['subfolder'], f['filename']), out)
        print(json.dumps({'out': os.path.basename(out), 'status': h['status'].get('status_str'), 'elapsed': round(time.time() - t0)}), flush=True)
    print('FRAMES_DONE')


if __name__ == '__main__':
    main()
