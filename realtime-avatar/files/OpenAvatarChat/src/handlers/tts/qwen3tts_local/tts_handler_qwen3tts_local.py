"""Builder² addition: OpenAvatarChat TTS handler that voices answers with your own cloned voice.

Same structure as the Edge TTS handler, but the synthesis is done by the local Qwen3-TTS server
(realtime-avatar/tts/tts_server.py, 127.0.0.1:8283), which reads every line with your saved voice profile.

Text is cut at sentence ends (。！？), and at a comma once comma_cut_chars characters are waiting, so the first audio
comes quickly without chopping every short clause (each call is a separate take, so a cut is also a small break).
"""
import io
import json
import re
import time
import urllib.request
from abc import ABC
from typing import Dict, Optional, cast

import librosa
import numpy as np
from loguru import logger
from pydantic import BaseModel, Field

from chat_engine.common.handler_base import HandlerBase, HandlerBaseInfo, HandlerDataInfo, HandlerDetail
from chat_engine.contexts.handler_context import HandlerContext
from chat_engine.contexts.session_context import SessionContext
from chat_engine.data_models.chat_data.chat_data_model import ChatData
from chat_engine.data_models.chat_data_type import ChatDataType
from chat_engine.data_models.chat_engine_config_data import ChatEngineConfigModel, HandlerBaseConfigModel
from chat_engine.data_models.runtime_data.data_bundle import DataBundle, DataBundleDefinition, DataBundleEntry


class Qwen3TTSLocalConfig(HandlerBaseConfigModel, BaseModel):
    api_url: str = Field(default='http://127.0.0.1:8283/tts')
    sample_rate: int = Field(default=24000)
    comma_cut_chars: int = Field(default=20)
    # On one 16 GB laptop GPU, voicing the next sentence while FlashHead renders the current one slows both down
    # (stutter). With buffer_answer the whole answer is voiced first and handed to FlashHead in one piece, so FlashHead
    # renders alone and plays smoothly; the price is a later start (2-3 s more).
    buffer_answer: bool = Field(default=True)
    sentence_gap_s: float = Field(default=0.12)


class Qwen3TTSLocalContext(HandlerContext):
    def __init__(self, session_id: str):
        super().__init__(session_id)
        self.input_text = ''
        self.pending_audio = []


# Lines that open with an interjection drift to another speaker most often, so a leading interjection is dropped
# before synthesis.
LEAD_INTERJECTION = re.compile(r'^\s*(?:哈哈+|呵呵+|嘿嘿+|嗯+|啊+|哦+|噢+|呃+|诶+|欸+|哎+|唉+|嘿+|呀+)[，,、。！!~～\s]*')

MIN_PIECE = 8  # chars; very short pieces (「好的。」) also drift most often, so they wait for more text


def cut_point(s: str, comma_cut_chars: int) -> int:
    idx = max(s.rfind(p) for p in '。！？!?~')
    if idx + 1 >= MIN_PIECE:
        return idx + 1
    if len(s) >= comma_cut_chars:
        idx = max(s.rfind(p) for p in '，,；;')
        if idx + 1 >= MIN_PIECE:
            return idx + 1
    return 0


class HandlerQwen3TTSLocal(HandlerBase, ABC):
    def __init__(self):
        super().__init__()
        self.config: Optional[Qwen3TTSLocalConfig] = None

    def get_handler_info(self) -> HandlerBaseInfo:
        return HandlerBaseInfo(config_model=Qwen3TTSLocalConfig)

    def get_handler_detail(self, session_context: SessionContext, context: HandlerContext) -> HandlerDetail:
        definition = DataBundleDefinition()
        definition.add_entry(DataBundleEntry.create_audio_entry('avatar_audio', 1, self.config.sample_rate))
        inputs = {ChatDataType.AVATAR_TEXT: HandlerDataInfo(type=ChatDataType.AVATAR_TEXT)}
        outputs = {ChatDataType.AVATAR_AUDIO: HandlerDataInfo(type=ChatDataType.AVATAR_AUDIO, definition=definition)}
        return HandlerDetail(inputs=inputs, outputs=outputs)

    def load(self, engine_config: ChatEngineConfigModel, handler_config: Optional[BaseModel] = None):
        self.config = cast(Qwen3TTSLocalConfig, handler_config) if handler_config else Qwen3TTSLocalConfig()

    def create_context(self, session_context, handler_config=None):
        return Qwen3TTSLocalContext(session_context.session_info.session_id)

    def start_context(self, session_context, context: HandlerContext):
        pass

    @staticmethod
    def filter_text(text):
        return re.sub(r"[^a-zA-Z0-9一-鿿,.~!?;，。！？；、 ]", '', text)

    def synth(self, text: str) -> np.ndarray:
        t0 = time.time()
        req = urllib.request.Request(self.config.api_url, data=json.dumps({'text': text}).encode('utf-8'),
                                     headers={'Content-Type': 'application/json'})
        r = urllib.request.urlopen(req, timeout=60)
        data = r.read()
        audio, sr = librosa.load(io.BytesIO(data), sr=None)
        if sr != self.config.sample_rate:
            audio = librosa.resample(audio, orig_sr=sr, target_sr=self.config.sample_rate)
        logger.info(f'Qwen3TTS: {text} -> {len(audio) / self.config.sample_rate:.2f}s in {time.time() - t0:.2f}s, '
                    f'voice check {r.headers.get("X-Speaker-Sim")} after {r.headers.get("X-Tries")} take(s)')
        return audio.astype(np.float32)

    def emit(self, context, definition, text, finish=False):
        text = LEAD_INTERJECTION.sub('', text or '')
        if text.strip() and re.search(r'[a-zA-Z0-9一-鿿]', text):
            try:
                audio = self.synth(text)
            except Exception as e:  # noqa: BLE001
                logger.error(f'Qwen3TTS failed for {text!r}: {e}')
                audio = np.zeros(240, dtype=np.float32)
            if self.config.buffer_answer:
                if context.pending_audio:
                    context.pending_audio.append(np.zeros(int(self.config.sentence_gap_s * self.config.sample_rate),
                                                          dtype=np.float32))
                context.pending_audio.append(audio)
            else:
                output = DataBundle(definition)
                output.set_main_data(audio[np.newaxis, ...])
                context.submit_data(output)
        if finish:
            if context.pending_audio:
                whole = np.concatenate(context.pending_audio)
                context.pending_audio = []
                output = DataBundle(definition)
                output.set_main_data(whole[np.newaxis, ...])
                context.submit_data(output)
                logger.info(f'Qwen3TTS: whole answer {len(whole) / self.config.sample_rate:.2f}s handed to the avatar')
            output = DataBundle(definition)
            output.set_main_data(np.zeros(shape=(1, 240), dtype=np.float32))
            context.submit_data(output, finish_stream=True)
            logger.info('Qwen3TTS: speech end')

    def handle(self, context: HandlerContext, inputs: ChatData, output_definitions: Dict[ChatDataType, HandlerDataInfo]):
        if inputs.type != ChatDataType.AVATAR_TEXT:
            return
        definition = output_definitions.get(ChatDataType.AVATAR_AUDIO).definition
        context = cast(Qwen3TTSLocalContext, context)
        # A new LLM answer supersedes an unfinished one (the user spoke again and the old answer was cancelled
        # upstream): drop its leftover text and audio instead of voicing it.
        sid = inputs.stream_id.stream_key_str if inputs.stream_id else None
        if sid != getattr(context, 'current_sid', None):
            if context.input_text or context.pending_audio:
                logger.info(f'Qwen3TTS: new answer {sid}, dropping the unfinished one')
            context.input_text, context.pending_audio, context.current_sid = '', [], sid
        text = inputs.data.get_main_data()
        if text is not None:
            context.input_text += self.filter_text(re.sub(r'<\|.*?\|>', '', text))
        if inputs.is_last_data or inputs.data.get_meta('avatar_text_end', False):
            rest, context.input_text = context.input_text, ''
            self.emit(context, definition, rest, finish=True)
            return
        k = cut_point(context.input_text, self.config.comma_cut_chars)
        if k:
            sentence, context.input_text = context.input_text[:k], context.input_text[k:]
            self.emit(context, definition, sentence)

    def destroy_context(self, context: HandlerContext):
        pass
