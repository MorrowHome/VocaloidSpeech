"""Optional research-only EmotiVoice teacher; final voice remains native V4.

The upstream generator and style BERT use their published weights. No speaker
cloning, voicebank training data, or neural conversion of native audio.
"""

import hashlib
import json
from pathlib import Path
import sys
import time

import numpy as np

from fastspeech2_prosody import syllable_phones
from mandarin_frontend import MandarinFrontend
from mandarin_phonemes import phonemes


class EmotiveTeacher:
    def __init__(self, root: Path, speaker="8051", threads=2, *, allow_cross_lingual_reference=False):
        # This pinned public checkpoint's speaker catalogue is drawn from
        # English LibriTTS/HiFiTTS readers. Its Chinese examples are cross-
        # language synthesis, not evidence of a native Mandarin reference.
        if not allow_cross_lingual_reference:
            raise ValueError("English-reference cross-language Mandarin is disabled for quality use; "
                "use the verified Mandarin acoustic teacher. Explicit opt-in is only for reproducing the rejected experiment.")
        import torch
        from transformers import BertConfig, BertModel, BertTokenizer
        from safetensors.torch import load_file
        from yacs import config as C
        self.root = Path(root).resolve(strict=True)
        self.torch = torch
        torch.set_num_threads(threads)
        sys.path.insert(0, str(self.root))
        from models.prompt_tts_modified.jets import JETSGenerator
        with (self.root / "config/joint/config.yaml").open(encoding="utf-8") as stream:
            config = C.load_cfg(stream)
        tokens = (self.root / "data/youdao/text/tokenlist").read_text(encoding="utf-8").splitlines()
        speakers = (self.root / "data/youdao/text/speaker2").read_text(encoding="utf-8").splitlines()
        self.vocabulary = {token: i for i, token in enumerate(tokens)}
        if speaker not in speakers:
            raise ValueError("Unknown internal reference speaker")
        self.speaker, self.speaker_id = speaker, speakers.index(speaker)
        self.emotions = (self.root / "data/youdao/text/emotion").read_text(encoding="utf-8").splitlines()
        config.n_vocab, config.n_speaker = len(tokens), len(speakers)
        generator_path = self.root / "weights/g_00140000"
        expected = "2dcb15a9ed634be57bcd9054cf29f02a9f27557919427c4d6d36e561ebd9d94f"
        if hashlib.file_digest(generator_path.open("rb"), "sha256").hexdigest() != expected:
            raise ValueError("EmotiVoice generator hash mismatch")
        self.generator = JETSGenerator(config).eval()
        state = torch.load(generator_path, map_location="cpu", weights_only=True)
        self.generator.load_state_dict(state["generator"], strict=True)
        manifest = json.loads((self.root / "SOURCE.json").read_text(encoding="utf-8"))
        style_path = self.root / "weights/style_bert.safetensors"
        expected_style = manifest["files"]["weights/style_bert.safetensors"]["sha256"]
        if hashlib.file_digest(style_path.open("rb"), "sha256").hexdigest() != expected_style:
            raise ValueError("Style BERT differs from the prepared checkpoint")
        bert_config = BertConfig.from_json_file(str(self.root / "bert/config.json"))
        bert_config._attn_implementation = "eager"
        self.bert = BertModel(bert_config).eval()
        # This is the exact BERT subset of the official style checkpoint;
        # only the old persistent position_ids buffer was omitted (now built
        # by transformers). All learned tensors load strictly.
        self.bert.load_state_dict(load_file(str(style_path)), strict=True)
        self.tokenizer = BertTokenizer(vocab_file=str(self.root / "bert/vocab.txt"), do_lower_case=True)
        self.frontend = MandarinFrontend()
        self.frame_seconds, self.sample_rate = config.hop_length / config.sr, config.sr
        self.embeddings = {}
        self.info = {"project": "netease-youdao/EmotiVoice", "source_tree_sha": "59f0f36de4db12825f4705dd4e0780d79dd6bb01",
            "generator_sha256": expected, "style_checkpoint_sha256": "d51e39fb36c6ba784d8e3436e5b5057cf1867be24e0bdea42f5e7bf1a863e1b1",
            "reference_speaker": speaker, "speaker_cloning": False, "emotion_labels": self.emotions,
            "reference_training_language": "en", "cross_language_mandarin": True,
            "quality_status": "rejected by user: foreign-accented Mandarin; diagnostic reproduction only",
            "sampling_rate": self.sample_rate, "hop_length": config.hop_length}

    def embedding(self, text):
        if text not in self.embeddings:
            inputs = self.tokenizer([text], return_tensors="pt")
            with self.torch.inference_mode():
                self.embeddings[text] = self.bert(**inputs).pooler_output
        return self.embeddings[text]

    def generate(self, text, emotion="普通"):
        if emotion not in self.emotions:
            raise ValueError(f"Unknown teacher emotion: {emotion}")
        started = time.perf_counter()
        normalized, syllables, warnings = self.frontend.analyze(text)
        tokens, groups = ["<sos/eos>"], []
        for i, syl in enumerate(syllables):
            start = len(tokens)
            tokens.extend(syllable_phones(syl))
            groups.append({"char": syl.char, "pinyin": syl.pinyin, "tone": syl.tone,
                "phonemes": phonemes(syl.pinyin), "token_start": start, "token_end": len(tokens)})
            if i + 1 < len(syllables):
                if syl.boundary:
                    pause = "sp4" if syl.boundary in ("statement", "question", "exclamation", "paragraph") else "sp3"
                else:
                    pause = "sp0" if syl.word_id == syllables[i + 1].word_id else "sp1"
                tokens.append(pause)
        tokens.append("<sos/eos>")
        unknown = set(tokens) - self.vocabulary.keys()
        if unknown:
            raise ValueError(f"Unsupported EmotiVoice phones: {sorted(unknown)}")
        torch = self.torch
        ids = torch.tensor([[self.vocabulary[t] for t in tokens]], dtype=torch.long)
        with torch.inference_mode():
            result = self.generator(inputs_ling=ids, input_lengths=torch.tensor([len(tokens)]),
                inputs_speaker=torch.tensor([self.speaker_id]),
                inputs_style_embedding=self.embedding(emotion), inputs_content_embedding=self.embedding(normalized), alpha=1.)
        samples = result["wav_predictions"].reshape(-1).numpy().copy()
        durations = result["log_duration_predictions"].reshape(-1).numpy()
        if not np.isfinite(samples).all() or not np.isfinite(durations).all() or np.any(durations < 0):
            raise ValueError("Non-finite/negative reference model output")
        if not np.allclose(durations, np.rint(durations)) or len(durations) != len(tokens):
            raise ValueError("Reference durations do not align with phonemes")
        if abs(len(samples) - np.sum(durations) * 256) > 256:
            raise ValueError("Reference alignment and waveform lengths differ")
        return samples, {"source_text": text, "normalized_text": normalized, "groups": groups, "tokens": tokens,
            "duration_frames": durations.astype(int).tolist(), "frame_seconds": self.frame_seconds,
            "warnings": warnings, "emotion": emotion, "emotion_conditioned_model": True,
            "reference_seconds": len(samples) / self.sample_rate, "teacher_seconds": time.perf_counter() - started,
            "internal_reference_waveform_generated": True, "reference_waveform_exported": False}
