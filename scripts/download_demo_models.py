"""Explicit download of the pinned public demo ASR and embedding weights."""
from pathlib import Path

from huggingface_hub import snapshot_download


def main():
    root = Path(__file__).resolve().parents[1] / ".models"
    whisper = root / "faster-whisper-small"
    e5 = root / "multilingual-e5-small"
    snapshot_download(repo_id="Systran/faster-whisper-small",
                      revision="536b0662742c02347bc0e980a01041f333bce120", local_dir=whisper,
                      allow_patterns=["config.json", "model.bin", "tokenizer.json", "vocabulary.*", "preprocessor_config.json"])
    snapshot_download(repo_id="intfloat/multilingual-e5-small",
                      revision="614241f622f53c4eeff9890bdc4f31cfecc418b3", local_dir=e5,
                      allow_patterns=["tokenizer.json", "onnx/model_qint8_avx512_vnni.onnx"])
    for file in (whisper / "model.bin", whisper / "tokenizer.json", e5 / "tokenizer.json", e5 / "onnx/model_qint8_avx512_vnni.onnx"):
        if not file.is_file():
            raise RuntimeError(f"Missing required model file: {file}")
    print(f"ASR_MODEL_PATH={whisper}")
    print(f"AI_E5_MODEL_PATH={e5}")


if __name__ == "__main__":
    main()
