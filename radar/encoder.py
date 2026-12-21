"""Frozen public MiniLM encoder. Only public launch titles go into the model."""
import base64
import hashlib
from pathlib import Path
from urllib.request import urlopen

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

MODEL = "sentence-transformers/paraphrase-MiniLM-L3-v2"
REV = "4ca70771034acceecb2e72475f72050fcdde4ddc"
FILES = {
    "tokenizer.json": "a9576e4dadfe7f78f071a1c00ba6902cc83ec6ed7e9b590ee974950bd4d54393",
    "onnx/model_quint8_avx2.onnx": "7b411e18f5974428b388be5667cf76d57c2a52968e1d6b0153a30a8ccfb34204",
}


def weights(directory, name):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / Path(name).name
    if not path.is_file():
        with urlopen(f"https://huggingface.co/{MODEL}/resolve/{REV}/{name}", timeout=90) as res:
            data = res.read(20_000_000)
        if hashlib.sha256(data).hexdigest() != FILES[name]:
            raise ValueError("Model download failed verification")
        path.write_bytes(data)
    if hashlib.sha256(path.read_bytes()).hexdigest() != FILES[name]:
        raise ValueError("Unexpected model file")
    return str(path)


class Encoder:
    def __init__(self, directory=Path.home() / ".cache" / "amiradar"):
        self.tokenizer = Tokenizer.from_file(weights(directory, "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=48)
        self.tokenizer.enable_padding()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        self.session = ort.InferenceSession(
            weights(directory, "onnx/model_quint8_avx2.onnx"), options, providers=["CPUExecutionProvider"]
        )

    def encode(self, texts):
        # Mean pool only non-padding tokens, then normalize for cosine similarity.
        batches = []
        for start in range(0, len(texts), 32):
            enc = self.tokenizer.encode_batch(texts[start:start + 32])
            ids = np.asarray([t.ids for t in enc], dtype=np.int64)
            mask = np.asarray([t.attention_mask for t in enc], dtype=np.int64)
            args = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
            out = self.session.run(None, {i.name: args[i.name] for i in self.session.get_inputs()})[0]
            pooled = (out * mask[:, :, None]).sum(axis=1)
            batches.append(pooled / np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-9))
        return np.vstack(batches)


def pack(vector):
    # The browser normalizes again. Per-vector scaling keeps small components.
    scale = 127 / max(1e-9, np.max(np.abs(vector)))
    return base64.b64encode(np.rint(vector * scale).astype("int8").tobytes()).decode("ascii")
