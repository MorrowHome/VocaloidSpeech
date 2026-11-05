"""Download a pinned official model and keep only encoder + D/P/E predictors.

Run with the optional requirements-fastspeech2.txt environment. This never
loads a neural vocoder or runs the original mel decoder.
"""

import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import urllib.request
import zipfile

import onnx
from onnx import TensorProto, helper

ROOT = Path(__file__).resolve().parents[1]
URL = "https://paddlespeech.cdn.bcebos.com/Parakeet/released_models/fastspeech2/fastspeech2_csmsc_onnx_0.2.0.zip"
ARCHIVE_SHA256 = "e875e1f2294bea743c547c86f254613f653b15f3f99098ae62add79face8f794"
# Names are specific to the hash-pinned public export. They are the outputs
# after predictor masks (and exp/round/clip for duration), before embeddings,
# length regulation and the entire acoustic decoder.
OUTPUTS = ("where_10.tmp_0", "where_8.tmp_0", "where_9.tmp_0")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def crop_predictors(source, destination):
    model = onnx.load(source)
    producers = {output: index for index, node in enumerate(model.graph.node) for output in node.output}
    assert len(model.graph.node) == 2113 and not model.graph.initializer, "Unexpected upstream export"
    assert all(name in producers for name in OUTPUTS)
    assert [producers[name] for name in OUTPUTS] == [1391, 1250, 1317]
    assert list(model.graph.node[1238].input)[-1] == "linear_17.w_0"  # pitch head
    assert list(model.graph.node[1305].input)[-1] == "linear_18.w_0"  # energy head
    assert list(model.graph.node[1370].input)[-1] == "linear_16.w_0"  # duration head
    required, stack = set(), list(OUTPUTS)
    while stack:
        name = stack.pop()
        index = producers.get(name)
        if index is None or index in required:
            continue
        required.add(index)
        stack.extend(model.graph.node[index].input)
    assert max(required) == 1391  # first pitch embedding starts after this
    assert not any(n.op_type in ("Loop", "Scan") for i, n in enumerate(model.graph.node) if i in required)
    shapes = ([1, "phones"], [1, "phones", 1], [1, "phones", 1])
    graph = helper.make_graph([deepcopy(n) for i, n in enumerate(model.graph.node) if i in required],
        "FastSpeech2-text-to-duration-pitch-energy", [deepcopy(model.graph.input[0])],
        [helper.make_tensor_value_info(name, TensorProto.FLOAT, shape) for name, shape in zip(OUTPUTS, shapes)])
    predictor = deepcopy(model)
    predictor.graph.CopyFrom(graph)
    predictor.producer_name = "VocaloidSpeech: retained upstream encoder and variance predictor operators"
    onnx.checker.check_model(predictor)
    onnx.save(predictor, destination)
    # Retained operators/learned constants are byte-identical to the source.
    assert all(original.SerializeToString() == retained.SerializeToString() for original, retained in
        zip((n for i, n in enumerate(model.graph.node) if i in required), predictor.graph.node))
    return {"original_nodes": len(model.graph.node), "predictor_nodes": len(required),
        "removed_nodes": len(model.graph.node) - len(required), "last_original_node_index": max(required),
        "retained_operators_and_weights_unchanged": True,
        "acoustic_decoder_retained": False, "vocoder_retained": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT / ".research/fastspeech2")
    args = parser.parse_args()
    root = args.root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    archive = root / "fastspeech2_csmsc_onnx_0.2.0.zip"
    if not archive.exists():
        partial = archive.with_suffix(".partial")
        with urllib.request.urlopen(URL, timeout=60) as response, partial.open("wb") as output:
            shutil.copyfileobj(response, output, length=1024 * 1024)
        partial.rename(archive)
    if sha256(archive) != ARCHIVE_SHA256:
        raise ValueError("Official FastSpeech2 archive hash differs; refusing an unreviewed graph")
    directory = root / "fastspeech2_csmsc_onnx_0.2.0"
    with zipfile.ZipFile(archive) as package:
        for item in package.infolist():
            if not (root / item.filename).resolve().is_relative_to(root):
                raise ValueError("Archive member escapes experiment directory")
        package.extractall(root)
    predictor = directory / "prosody_predictor.onnx"
    evidence = crop_predictors(directory / "fastspeech2_csmsc.onnx", predictor)
    manifest = {"source": {"project": "PaddleSpeech", "model": "fastspeech2_csmsc_onnx_0.2.0",
        "url": URL, "archive_sha256": ARCHIVE_SHA256,
        "readme": "https://github.com/PaddlePaddle/PaddleSpeech/tree/develop/examples/csmsc/tts3",
        "training": "CSMSC/Baker standard Mandarin reading; no emotion-conditioned weights asserted"},
        "predictor_file": predictor.name, "predictor_sha256": sha256(predictor),
        "original_model_sha256": sha256(directory / "fastspeech2_csmsc.onnx"),
        "phone_vocabulary_sha256": sha256(directory / "phone_id_map.txt"),
        "input_name": "text", "output_names": list(OUTPUTS),
        "output_order": ["duration_frames", "normalized_phoneme_mean_pitch", "normalized_phoneme_mean_energy"],
        "frame_seconds": 300 / 24000, "training_sample_rate": 24000, "training_hop_length": 300,
        "frame_unit_source": "PaddleSpeech CSMSC tts3/conf/default.yaml: fs=24000, n_shift=300",
        "pitch_energy_denormalization_stats_present": False,
        "pitch_granularity": "phoneme-average; no frame-level tone reconstruction claimed",
        "emotion_conditioning": False, **evidence}
    (directory / "predictor.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"directory": str(directory), "predictor_bytes": predictor.stat().st_size, **evidence}), flush=True)


if __name__ == "__main__":
    main()
