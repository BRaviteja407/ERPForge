"""
Pre-download the retrieval models so the pipeline runs without live network.

WHY THIS EXISTS
---------------
ERPForge's advanced retrieval uses two Hugging Face models:
    * BAAI/bge-small-en-v1.5   (dense embeddings)
    * BAAI/bge-reranker-base   (cross-encoder re-ranker)

By default sentence-transformers downloads these the first time they are used.
On a restricted corporate network that download can fail, which previously made
the pipeline silently fall back to weaker retrieval. ERPForge now runs in STRICT
mode and refuses to do that — so the models must be present locally.

Run this ONCE on a network that can reach huggingface.co (or with your usual
proxy configured). It downloads both models into the local Hugging Face cache.
After that, every run uses the cached copies and needs no network.

USAGE
-----
    python -m backend.evaluation.download_models

If your machine needs a proxy for outbound HTTPS, set it first, e.g. (Windows):
    set HTTPS_PROXY=http://your-proxy:port
    set HTTP_PROXY=http://your-proxy:port
    python -m backend.evaluation.download_models

To verify afterwards without re-downloading:
    python -m backend.evaluation.download_models --verify
"""

from __future__ import annotations

import argparse
import sys

try:
    from ..config import settings
    EMBED = settings.embedding_model
    RERANK = settings.reranker_model
except Exception:
    EMBED = "BAAI/bge-small-en-v1.5"
    RERANK = "BAAI/bge-reranker-base"


def _download_embed(local_only: bool) -> None:
    from sentence_transformers import SentenceTransformer

    print(f"[embed]   loading {EMBED} ...")
    model = SentenceTransformer(EMBED, local_files_only=local_only)
    # exercise it so weights are actually materialised
    vec = model.encode(["company code for the posting"], normalize_embeddings=True)
    print(f"[embed]   OK  (dim={len(vec[0])})")


def _download_reranker(local_only: bool) -> None:
    from sentence_transformers import CrossEncoder

    print(f"[reranker] loading {RERANK} ...")
    ce = CrossEncoder(RERANK, local_files_only=local_only)
    score = ce.predict([["vendor account", "SLT field VENDOR_ID maps to ACDOCA.LIFNR"]])
    print(f"[reranker] OK  (sample score={float(score[0]):.4f})")


def main() -> int:
    parser = argparse.ArgumentParser(description="Pre-download ERPForge retrieval models.")
    parser.add_argument("--verify", action="store_true",
                        help="Only check the models are cached locally; do not download.")
    args = parser.parse_args()

    local_only = args.verify
    mode = "VERIFY (local cache only)" if local_only else "DOWNLOAD"
    print(f"ERPForge model fetch - mode: {mode}")
    print(f"  embedding model: {EMBED}")
    print(f"  reranker model : {RERANK}")
    print()

    try:
        _download_embed(local_only)
        _download_reranker(local_only)
    except Exception as exc:  # noqa: BLE001
        print()
        print(f"FAILED: {type(exc).__name__}: {exc}")
        if local_only:
            print("The models are NOT cached locally. Run without --verify on a "
                  "network that can reach huggingface.co (set HTTPS_PROXY if needed).")
        else:
            print("Download failed. If you are on a restricted network, set your "
                  "proxy (HTTPS_PROXY / HTTP_PROXY) and try again, or run this "
                  "script on a machine with open internet and copy the Hugging "
                  "Face cache folder over.")
        return 1

    print()
    print("SUCCESS - both models are available locally. Retrieval will now run "
          "in full hybrid+rerank mode offline.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
