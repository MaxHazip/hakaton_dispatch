import time

import ctranslate2
import numpy as np

from faster_whisper import WhisperModel
from backend.app.core.config import settings


def main():
    print("=" * 50)
    print("ASR GPU DIAGNOSTICS")
    print("=" * 50)

    print("CTranslate2:", ctranslate2.__version__)
    print("CUDA devices:", ctranslate2.get_cuda_device_count())

    print(
        "Supported compute types:",
        ctranslate2.get_supported_compute_types("cuda"),
    )

    print("Model:", settings.ASR_MODEL_PATH)
    print("Device:", settings.ASR_DEVICE)
    print("Compute type:", settings.ASR_COMPUTE_TYPE)

    if settings.ASR_MODEL_PATH is None:
        raise RuntimeError("ASR_MODEL_PATH is not configured")

    started = time.perf_counter()

    model = WhisperModel(
        str(settings.ASR_MODEL_PATH.resolve()),
        device=settings.ASR_DEVICE,
        compute_type=settings.ASR_COMPUTE_TYPE,
        local_files_only=True,
    )

    print(
        f"Model loaded in "
        f"{time.perf_counter() - started:.2f}s"
    )

    # Синтетический сигнал только для проверки CUDA.
    sample_rate = 16000
    duration = 3

    t = np.arange(
        sample_rate * duration,
        dtype=np.float32,
    ) / sample_rate

    audio = (
        0.05 * np.sin(2 * np.pi * 440 * t)
    ).astype(np.float32)

    for attempt in range(5):
        started = time.perf_counter()

        segments, _ = model.transcribe(
            audio,
            language="ru",
            beam_size=1,
            temperature=0.0,
            vad_filter=False,
            condition_on_previous_text=False,
        )

        list(segments)

        elapsed = time.perf_counter() - started

        print(
            f"Attempt {attempt + 1}: "
            f"{elapsed:.3f}s | "
            f"RTF: {elapsed / duration:.3f}"
        )

    print("GPU inference successful")


if __name__ == "__main__":
    main()