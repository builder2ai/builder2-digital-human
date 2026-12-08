"""Write down what a recording says, with the SenseVoiceSmall model the avatar already uses for listening.
make_voice.ps1 runs this when you don't type the words of your recording yourself.
usage (OpenAvatarChat\\.venv python): transcribe.py <install folder> <recording.wav>
"""
import os
import sys

ROOT = os.path.abspath(sys.argv[1])
os.environ['MODELSCOPE_CACHE'] = os.path.join(ROOT, 'OpenAvatarChat')  # same cache as the running avatar

from funasr import AutoModel  # noqa: E402
from funasr.utils.postprocess_utils import rich_transcription_postprocess  # noqa: E402

# the folder download_models.py fills (older installs have it only in the ModelScope cache, by name)
local = os.path.join(ROOT, 'OpenAvatarChat', 'models', 'iic', 'SenseVoiceSmall')
model = AutoModel(model=local if os.path.isfile(os.path.join(local, 'model.pt')) else 'iic/SenseVoiceSmall',
                  disable_update=True, device='cpu')
res = model.generate(input=sys.argv[2], language='auto', use_itn=True)
print('TEXT=' + rich_transcription_postprocess(res[0]['text']).strip(), flush=True)
