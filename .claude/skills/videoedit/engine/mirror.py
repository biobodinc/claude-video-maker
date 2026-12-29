"""Second source for the speech model, for networks that block huggingface.co.

Google hosts OpenAI's original Whisper weights for KerasNLP. This downloads that copy,
checks it against the published checksums, and rewrites it into the folder layout
faster-whisper reads (CTranslate2). The numbers are the same; only the packaging differs.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import urllib.request
from pathlib import Path
from typing import Callable, Dict, Tuple

HOST = "https://storage.googleapis.com/keras-nlp/models"
ENGLISH_FILES = {"vocab.json": "22377f841debacb023848b3468ea3281", "merges.txt": "093ecf3f30371012f2e96fcfb10ea6ab"}
MULTI_FILES = {"vocab.json": "1b87ed3e3ecd9ccfdca74e64cbe81d68", "merges.txt": "c7f01d4100f6211417988889bf35ccd8"}
WEIGHTS: Dict[str, Tuple[str, str]] = {
    "tiny.en": ("whisper_tiny_en", "3dc3768ac48ec90b1029fbf52ffbacc7"),
    "base.en": ("whisper_base_en", "799d3c143993d42f7446bafbc0f46d7d"),
    "small.en": ("whisper_small_en", "b75a89225e20019d85ff5f1c362f8a49"),
    "medium.en": ("whisper_medium_en", "107184882d1cc65926815e4cc50dc5f3"),
    "tiny": ("whisper_tiny_multi", "b1279a81001ad5eb35970d1aea706396"),
    "base": ("whisper_base_multi", "5208396e2d5efac43114a4a3d4f583ab"),
    "small": ("whisper_small_multi", "c90c6a895e522056b77b924b6e907ed8"),
    "medium": ("whisper_medium_multi", "6f993f732fe397e9c5e3a96a9505a3a9"),
}
LANGUAGES = (
    "en zh de es ru ko fr ja pt tr pl ca nl ar sv it id hi fi vi he uk el ms cs ro da hu ta no th ur hr bg lt la mi ml cy sk "
    "te fa lv bn sr az sl kn et mk br eu is hy ne mn bs kk sq sw gl mr pa si km sn yo so af oc ka be tg sd gu am yi lo uz fo "
    "ht ps tk nn mt sa lb my bo tl mg as tt haw ln ha ba jw su"
).split()


def fetch(name: str, target: Path, scratch: Path, report: Callable[[str], None]) -> None:
    """Download, verify, convert. Leaves only the finished model folder behind."""
    folder, weights_md5 = WEIGHTS[name]
    files = {"model.h5": weights_md5, **(ENGLISH_FILES if name.endswith(".en") else MULTI_FILES)}
    scratch.mkdir(parents=True, exist_ok=True)
    for file, md5 in files.items():
        _download(f"{HOST}/{folder}/v1/{file}", scratch / file, md5, report)
    report("converting the weights for faster-whisper")
    partial = target.with_name(target.name + ".partial")
    shutil.rmtree(partial, ignore_errors=True)
    convert(scratch, name, partial)
    shutil.rmtree(target, ignore_errors=True)
    partial.rename(target)
    shutil.rmtree(scratch, ignore_errors=True)


def _download(url: str, path: Path, md5: str, report: Callable[[str], None]) -> None:
    if path.is_file() and _md5(path) == md5:
        return
    with urllib.request.urlopen(url, timeout=60) as reply, path.open("wb") as out:
        total = int(reply.headers.get("Content-Length") or 0)
        if total > 5 << 20:
            report(f"downloading {total >> 20} MB from Google's copy")
        shutil.copyfileobj(reply, out, 1 << 20)
    if _md5(path) != md5:
        path.unlink()
        raise RuntimeError(f"{url} did not match its published checksum, so it was thrown away")


def _md5(path: Path) -> str:
    sha = hashlib.md5()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1 << 20), b""):
            sha.update(block)
    return sha.hexdigest()


def convert(source: Path, name: str, out: Path) -> None:
    """Rewrite the KerasNLP layout into CTranslate2's."""
    import h5py
    import numpy as np
    from ctranslate2.converters import utils
    from ctranslate2.converters.transformers import _WHISPER_ALIGNMENT_HEADS as ALIGNMENT_HEADS
    from ctranslate2.specs import common_spec, whisper_spec

    with h5py.File(source / "model.h5", "r") as store:
        def weight(layer: str, path: str) -> "np.ndarray":
            return np.asarray(store[f"{layer}/{layer}/{path}:0"], dtype=np.float32)

        def dense(spec, kernel, bias=None) -> None:
            spec.weight = np.ascontiguousarray(kernel)
            if bias is not None:
                spec.bias = np.ascontiguousarray(bias)

        def norm(spec, layer: str, path: str = "") -> None:
            prefix = f"{path}/" if path else ""
            spec.gamma, spec.beta = weight(layer, prefix + "gamma"), weight(layer, prefix + "beta")

        def attention(spec, layer: str, path: str, itself: bool) -> None:
            parts = []
            for which in ("query", "key", "value"):
                kernel = weight(layer, f"{path}/{which}/kernel")
                size, part = kernel.shape[0], common_spec.LinearSpec()
                bias = None if which == "key" else weight(layer, f"{path}/{which}/bias").reshape(size)
                dense(part, kernel.reshape(size, size).T, bias)
                parts.append(part)
            if itself:
                utils.fuse_linear(spec.linear[0], parts)
            else:
                utils.fuse_linear(spec.linear[0], parts[:1])
                utils.fuse_linear(spec.linear[1], parts[1:])
            kernel = weight(layer, f"{path}/attention_output/kernel")
            size = kernel.shape[-1]
            dense(spec.linear[-1], kernel.reshape(size, size).T, weight(layer, f"{path}/attention_output/bias"))

        def feed_forward(spec, layer: str, norm_path: str) -> None:
            dense(spec.linear_0, weight(layer, "dense/kernel").T, weight(layer, "dense/bias"))
            dense(spec.linear_1, weight(layer, "dense_1/kernel").T, weight(layer, "dense_1/bias"))
            norm(spec.layer_norm, layer, norm_path)

        layers = len([key for key in store if key.startswith("transformer_encoder_layer_")])
        first = store["transformer_encoder_layer_0/transformer_encoder_layer_0"]
        encoder_attention = next(key for key in first if "attention" in key)
        heads = first[f"{encoder_attention}/query/bias:0"].shape[0]
        spec = whisper_spec.WhisperSpec(layers, heads, layers, heads)

        for index, conv in ((1, spec.encoder.conv1), (2, spec.encoder.conv2)):
            layer = f"encoder_token_embedding_conv_layer_{index}"
            conv.weight = np.ascontiguousarray(weight(layer, "kernel").transpose(2, 1, 0))
            conv.bias = weight(layer, "bias")
        spec.encoder.position_encodings.encodings = weight("encoder_position_embedding", "embeddings")
        norm(spec.encoder.layer_norm, "encoder_layer_norm")
        norm(spec.decoder.layer_norm, "decoder_layer_norm")
        embedding = "decoder_token_and_position_embedding"
        tokens = weight(embedding, "token_embedding1/embeddings")
        spec.decoder.embeddings.weight = tokens
        spec.decoder.projection.weight = tokens
        spec.decoder.position_encodings.encodings = weight(embedding, "position_embedding1/embeddings")
        for index in range(layers):
            layer, block = f"transformer_encoder_layer_{index}", spec.encoder.layer[index]
            attention(block.self_attention, layer, encoder_attention, True)
            norm(block.self_attention.layer_norm, layer, "layer_normalization")
            feed_forward(block.ffn, layer, "layer_normalization_1")
            layer, block = f"transformer_decoder_layer_{index}", spec.decoder.layer[index]
            attention(block.self_attention, layer, "cached_multi_head_attention", True)
            norm(block.self_attention.layer_norm, layer, "layer_normalization")
            attention(block.attention, layer, "cached_multi_head_attention_1", False)
            norm(block.attention.layer_norm, layer, "layer_normalization_1")
            feed_forward(block.ffn, layer, "layer_normalization_2")

    tokenizer, vocabulary, end_of_text = _tokenizer(source, tokens.shape[0])
    spec.register_vocabulary(vocabulary)
    spec.config.alignment_heads = [list(head) for head in ALIGNMENT_HEADS[f"openai/whisper-{name}"]]
    spec.config.suppress_ids_begin = [220, end_of_text]
    spec.config.suppress_ids = []
    spec.config.lang_ids = list(range(end_of_text + 2, end_of_text + 2 + len(LANGUAGES)))
    spec.validate()
    spec.optimize(quantization="float16")
    out.mkdir(parents=True, exist_ok=True)
    spec.save(str(out))
    tokenizer.save(str(out / "tokenizer.json"))


def _tokenizer(source: Path, size: int):
    from tokenizers import AddedToken, Tokenizer, decoders, models, pre_tokenizers

    end_of_text = 50256 if size == 51864 else 50257
    vocab = json.loads((source / "vocab.json").read_text(encoding="utf-8"))
    vocab = {token: index for token, index in vocab.items() if index < end_of_text}
    lines = (source / "merges.txt").read_text(encoding="utf-8").splitlines()
    merges = [tuple(line.split(" ")) for line in lines if line and not line.startswith("#version")]
    special = ["<|endoftext|>", "<|startoftranscript|>", *[f"<|{code}|>" for code in LANGUAGES], "<|translate|>",
               "<|transcribe|>", "<|startoflm|>", "<|startofprev|>", "<|nospeech|>", "<|notimestamps|>"]
    tokenizer = Tokenizer(models.BPE(vocab={**vocab, "<|endoftext|>": end_of_text}, merges=merges))
    tokenizer.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False)
    tokenizer.decoder = decoders.ByteLevel()
    tokenizer.add_special_tokens([AddedToken(token, special=True, normalized=False) for token in special])

    names = [""] * size
    for token, index in vocab.items():
        names[index] = token
    for offset, token in enumerate(special):
        if tokenizer.token_to_id(token) != end_of_text + offset:
            raise RuntimeError(f"tokenizer placed {token} wrongly")
        names[end_of_text + offset] = token
    first_time = end_of_text + len(special)
    for index in range(first_time, size):
        names[index] = "<|%.2f|>" % ((index - first_time) * 0.02)
    if "" in names:
        raise RuntimeError("the vocabulary has gaps")
    return tokenizer, names, end_of_text
