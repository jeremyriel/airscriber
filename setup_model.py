"""One-time: download an ATC fine-tuned Whisper large-v3 and convert it to CTranslate2 for faster-whisper.

Usage:  .venv\\Scripts\\python.exe setup_model.py [hf_model_id]
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "models" / "whisper-atc-ct2"
CANDIDATES = [
    "jacktol/whisper-large-v3-finetuned-for-ATC",   # large-v3 fine-tuned on ATC-ASR (ATCO2 + ATCOSIM)
    "jlvdoorn/whisper-large-v3-atco2-asr",          # large-v3 fine-tuned on ATCO2
]


def pip(*args):
    subprocess.check_call([sys.executable, "-m", "pip", "install", *args])


def main():
    if (OUT / "model.bin").exists() and "--force" not in sys.argv:
        print(f"Model already present at {OUT}. Use --force to rebuild.")
        return
    ids = [a for a in sys.argv[1:] if not a.startswith("--")] or CANDIDATES
    print("Installing conversion tools (CPU torch + transformers)…")
    pip("--quiet", "torch", "--index-url", "https://download.pytorch.org/whl/cpu")
    pip("--quiet", "transformers>=4.40", "huggingface_hub", "safetensors")

    from ctranslate2.converters import TransformersConverter
    from huggingface_hub import hf_hub_download

    tmp = OUT.with_name(OUT.name + ".tmp")
    for model_id in ids:
        try:
            print(f"Converting {model_id} → {OUT} (int8_float32). This downloads ~3 GB and can take a while…")
            shutil.rmtree(tmp, ignore_errors=True)
            TransformersConverter(model_id, low_cpu_mem_usage=True).convert(
                str(tmp), quantization="int8_float32", force=True)
            for fname in ("tokenizer.json", "preprocessor_config.json"):
                for repo in (model_id, "openai/whisper-large-v3"):
                    try:
                        shutil.copy(hf_hub_download(repo, fname), tmp / fname)
                        break
                    except Exception:  # noqa: BLE001
                        continue
            (tmp / "SOURCE.txt").write_text(model_id + "\n")
            shutil.rmtree(OUT, ignore_errors=True)
            tmp.rename(OUT)
            print(f"\nDone. Model {model_id} installed at {OUT}")
            return
        except Exception as e:  # noqa: BLE001
            print(f"  ✕ {model_id} failed: {e}")
    print("All candidates failed. AirScriber will keep using the fallback model (large-v3-turbo).")
    sys.exit(1)


if __name__ == "__main__":
    main()
