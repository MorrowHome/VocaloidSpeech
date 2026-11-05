"""Prepare pinned, research-only EmotiVoice source and inference weights."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
TREE = "59f0f36de4db12825f4705dd4e0780d79dd6bb01"
WEIGHT_REVISION = "7e370ae7d146d1c96c8a177e536598d0714a02d9"
MODEL_BASE = "https://modelscope.cn/models/syq163/outputs/resolve/master/"
WEIGHTS = {
    "g_00140000": ("prompt_tts_open_source_joint/ckpt/g_00140000", "2dcb15a9ed634be57bcd9054cf29f02a9f27557919427c4d6d36e561ebd9d94f"),
    "checkpoint_163431": ("style_encoder/ckpt/checkpoint_163431", "d51e39fb36c6ba784d8e3436e5b5057cf1867be24e0bdea42f5e7bf1a863e1b1"),
}
BERT_FILES = {
    "config.json": "3f36da21f8125337672529c55384f0aedd07bedc8170a900564a9d0bf37946b5",
    "vocab.txt": "5c3df66617c12834db122e678e6fe8ca267045f8007a34979310ce5eca2dc449",
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download(path, url, expected):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        partial = path.with_suffix(path.suffix + ".download")
        with urllib.request.urlopen(url, timeout=90) as response, partial.open("wb") as out:
            shutil.copyfileobj(response, out, length=1024 * 1024)
        partial.rename(path)
    if digest(path) != expected:
        raise ValueError(f"Unexpected resource hash: {path.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT / ".research/emotivoice")
    args = parser.parse_args()
    root = args.root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(f"https://api.github.com/repos/netease-youdao/EmotiVoice/git/trees/{TREE}?recursive=1", timeout=30) as response:
        tree = json.load(response)
    if tree["sha"] != TREE:
        raise ValueError("Unexpected source tree")
    files = [f for f in tree["tree"] if f["type"] == "blob" and
        ((f["path"].startswith("models/") and f["path"].endswith(".py")) or
         f["path"].startswith("data/youdao/text/") or f["path"] in ("LICENSE", "config/joint/config.yaml"))]

    def source_file(item):
        path = root / item["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_bytes(urllib.request.urlopen(f"https://raw.githubusercontent.com/netease-youdao/EmotiVoice/{TREE}/{item['path']}", timeout=30).read())
        data = path.read_bytes()
        if hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest() != item["sha"]:
            raise ValueError(f"Source differs from pinned Git tree: {item['path']}")
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(source_file, files))
    for name, (relative, expected) in WEIGHTS.items():
        download(root / "weights" / name, MODEL_BASE + relative, expected)
    for name, expected in BERT_FILES.items():
        download(root / "bert" / name, "https://huggingface.co/WangZeJun/simbert-base-chinese/resolve/main/" + name, expected)

    import torch
    from safetensors.torch import save_file
    from transformers import BertConfig, BertModel
    target = root / "weights/style_bert.safetensors"
    if not target.exists():
        checkpoint = torch.load(root / "weights/checkpoint_163431", map_location="cpu", weights_only=True)
        state = {key.removeprefix("module.bert."): value for key, value in checkpoint["model"].items() if key.startswith("module.bert.")}
        legacy = state.pop("embeddings.position_ids")
        if not torch.equal(legacy, torch.arange(legacy.shape[-1]).reshape(1, -1)):
            raise ValueError("Legacy position buffer differs from current sequential positions")
        model = BertModel(BertConfig.from_json_file(str(root / "bert/config.json")))
        model.load_state_dict(state, strict=True)
        save_file({key: value.clone().contiguous() for key, value in state.items()}, str(target))
    manifest = {"project": "https://github.com/netease-youdao/EmotiVoice", "source_tree_sha": TREE,
        "weight_repository": "https://modelscope.cn/models/syq163/outputs", "weight_revision": WEIGHT_REVISION,
        "research_only": True, "files": {},
        "bert_derivation": "Exact learned module.bert.* weights; sequential position_ids rebuilt by transformers; strict state load; unused classifier/optimizer omitted"}
    for path in [target, *(root / "weights" / name for name in WEIGHTS),
            *(root / "bert" / name for name in BERT_FILES), root / "data/youdao/text/tokenlist", root / "config/joint/config.yaml"]:
        manifest["files"][path.relative_to(root).as_posix()] = {"bytes": path.stat().st_size, "sha256": digest(path)}
    (root / "SOURCE.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"root": str(root), "source_files_verified": len(files), "inference_weights_ready": True}))


if __name__ == "__main__":
    main()
