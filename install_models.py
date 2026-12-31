"""Install pinned translation packs. Only this installer requires internet access."""
import argparse
from pathlib import Path
import json
import zipfile
import subprocess
import tempfile
import shutil
import hashlib
import concurrent.futures
import uuid

ROOT = Path(__file__).resolve().parent
MODELS = ROOT / "models"
PAIRS = {"en_zh":"1_9", "zh_en":"1_9", "en_fr":"1_9", "fr_en":"1_9", "en_de":"1_3", "de_en":"1_3",
         "en_ja":"1_1", "ja_en":"1_1", "en_ko":"1_1", "ko_en":"1_1", "en_es":"1_0", "es_en":"1_9"}

def installed(pair):
    dest = MODELS / pair
    tokenizer = "bpe.model" if pair == "es_en" else "sentencepiece.model"
    return all(p.is_file() and p.stat().st_size for p in (dest / "model/model.bin", dest / tokenizer)) and any(
        (dest / "model").glob("*vocabulary.*"))


def complete():
    return all(installed(pair) for pair in PAIRS)


def install(pair, cache=None):
    if pair not in PAIRS:
        raise ValueError("Unknown language pair")
    dest = MODELS / pair
    tokenizer = "bpe.model" if pair == "es_en" else "sentencepiece.model"
    if installed(pair):
        return
    MODELS.mkdir(exist_ok=True)
    url = f"https://argos-net.com/v1/translate-{pair}-{PAIRS[pair]}.argosmodel"
    with tempfile.TemporaryDirectory(dir=MODELS) as tmp:
        path = Path(cache) / (pair + ".zip") if cache else Path(tmp) / "model.zip"
        if not cache:
            subprocess.run(["curl.exe","-fsSL","--retry","3","--connect-timeout","30","--max-time","600",
                            "--proto","=https",url,"-o",str(path)], check=True)
        hashes = ROOT / "model_hashes.json"
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != json.loads(hashes.read_text())[pair]:
                raise RuntimeError(f"Invalid download: {pair}")
        out = Path(tmp) / "pack"
        out.mkdir()
        with zipfile.ZipFile(path) as archive:
            allowed = {"metadata.json", tokenizer, "README.md", "LICENSE", "model/model.bin",
                       "model/config.json", "model/shared_vocabulary.json", "model/shared_vocabulary.txt",
                       "model/source_vocabulary.txt", "model/target_vocabulary.txt"}
            for entry in archive.infolist():
                name = entry.filename.partition("/")[2]
                if name not in allowed or entry.file_size > 450_000_000:
                    continue
                (out / name).parent.mkdir(exist_ok=True)
                with archive.open(entry) as src, (out / name).open("wb") as dst:
                    shutil.copyfileobj(src, dst)
        meta = json.loads((out / "metadata.json").read_text(encoding="utf-8"))
        if pair != meta["from_code"] + "_" + meta["to_code"] or not (out / "model/model.bin").is_file() or not (out / tokenizer).is_file():
            raise RuntimeError(f"Unsupported package: {pair}")
        if dest.exists():
            dest.rename(MODELS / (pair + ".incomplete-" + uuid.uuid4().hex))
        out.rename(dest)
        print("Ready:", pair, flush=True)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path)
    parser.add_argument("pairs", nargs="*")
    args = parser.parse_args()
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        for task in [pool.submit(install, pair, args.cache) for pair in args.pairs or PAIRS]:
            task.result()
