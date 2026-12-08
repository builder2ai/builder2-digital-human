"""Build the OpenAvatarChat config for one scenario (start.cmd runs this for you).

scenarios\\persona.txt        who the avatar is (shared by every scenario)
scenarios\\<name>\\role.txt    what she does in this scenario, and whom to send questions the material doesn't cover
scenarios\\<name>\\kb.md       the material: the only source she answers from
scenarios\\<name>\\face.png    her photo for this scenario (front-on, chest up, square); without it the sample face
settings.json                 which LLM to use (written by install.ps1)

The material goes straight into the system prompt. A few thousand characters fit easily and Ollama reuses the cached
prefix, so no retrieval step is needed. A whole library of documents would need real retrieval instead.
usage (OpenAvatarChat\\.venv python): make_scenario.py <name>   -> OpenAvatarChat\\config\\scene_<name>.yaml
"""
import json
import os
import shutil
import sys

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OAC = os.path.join(ROOT, 'OpenAvatarChat')
BASE = os.path.join(OAC, 'config', 'builder2_base.yaml')

# Tested: stricter wording ("never guess", "say exactly ...") made the model claim rules were missing that ARE in the
# material. These plain rules worked best; when she guesses, write the answer to that question into kb.md instead.
RULES = ('回答规则：只根据下面的资料回答；资料里没有写的，直接说资料里没有，不要猜，也不要编数字。'
         '用平实自然的中文口语，每次两三句，像当面聊天，不念列表，不用表情符号，不讨论标点符号，'
         '回答开头不用哈哈、嗯这类语气词。')


def read(path):
    with open(path, encoding='utf-8-sig') as f:
        return f.read().strip()


def build(name):
    d = os.path.join(HERE, name)
    if not os.path.isdir(d):
        raise SystemExit(f'No scenario folder {d}')
    settings = json.load(open(os.path.join(ROOT, 'settings.json'), encoding='utf-8-sig'))
    persona = read(os.path.join(HERE, 'persona.txt'))
    role, kb = read(os.path.join(d, 'role.txt')), read(os.path.join(d, 'kb.md'))
    cfg = yaml.safe_load(open(BASE, encoding='utf-8'))
    cfg['default']['service']['port'] = int(settings.get('port', 8282))
    h = cfg['default']['chat_engine']['handler_configs']
    llm = h['LLMOpenAICompatible']
    llm['system_prompt'] = f'{persona}{role}\n{RULES}\n\n【资料】\n{kb}'
    llm['api_url'] = settings['llm_url']
    llm['model_name'] = settings['llm_model']
    h['Qwen3TTS_Local']['api_url'] = f'http://127.0.0.1:{int(settings.get("tts_port", 8283))}/tts'
    face = os.path.join(d, 'face.png')
    if os.path.exists(face):
        shutil.copy(face, os.path.join(OAC, 'resource', 'avatar', 'flashhead', f'scene_{name}.png'))
        h['FlashHead']['cond_image_path'] = f'resource/avatar/flashhead/scene_{name}.png'
    h['FlashHead']['record_dir'] = os.path.join(ROOT, 'recordings', name).replace('\\', '/')
    out = os.path.join(OAC, 'config', f'scene_{name}.yaml')
    with open(out, 'w', encoding='utf-8') as f:
        f.write(f'# made by scenarios/make_scenario.py {name}; edit the scenario files and settings.json, not this\n')
        yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False, width=1000)
    print(f'scenario {name}: material {len(kb)} characters, face {"face.png" if os.path.exists(face) else "sample"}, '
          f'LLM {settings["llm_model"]} at {settings["llm_url"]}')


if __name__ == '__main__':
    build(sys.argv[1])
