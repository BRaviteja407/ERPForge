"""
Retrieval quality evaluation (SPEC Section 15, extended).

This harness quantifies *how much the re-ranker and hybrid retrieval actually
help*, instead of asserting it. It compares four configurations on the same
labelled query set:

    keyword   — the old ERPForge behaviour (token overlap only)
    bm25      — sparse retrieval only
    hybrid    — BM25 + dense, fused with RRF
    rerank    — hybrid + cross-encoder re-ranking (the full proposal)

Metrics (standard IR):
    Recall@k  — did the correct SLT field appear in the top-k?
    MRR       — 1/rank of the first correct hit (higher = correct hit ranked sooner)
    nDCG@k    — rank-discounted gain, rewards putting the right hit at the top

The gold set is derived automatically from the authoritative SLT registry: for
a sample of SLT fields we synthesise a natural-language query from the field's
description and mark that field's id as the single relevant document. This is a
weak-supervision gold set — honest about its construction — and is sufficient to
show *relative* ordering quality across configurations.

Usage:
    python -m backend.evaluation.retrieval_eval --module AP --k 5
"""

from __future__ import annotations

import argparse
import json
import math
import random
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from ..modules.retrieval.corpus import CorpusBuilder, Passage
from ..modules.retrieval.retriever import HybridRetriever, RetrievalConfig


# --------------------------------------------------------------------------- gold set
@dataclass
class GoldQuery:
    query: str
    relevant_passage_id: str
    slt_field: str


def build_gold_set(passages: List[Passage], sample: int = 40, seed: int = 13) -> List[GoldQuery]:
    """
    Synthesise (query, relevant field) pairs from SLT passages.

    IMPORTANT (evaluation validity): the query must NOT simply echo the passage's
    own description text, or BM25/keyword wins trivially and the test is
    meaningless. We instead phrase a realistic consultant-style question from the
    *business meaning*, deliberately using paraphrase and synonyms so the query
    and the target passage share few surface tokens. This forces the retriever to
    bridge intent -> field semantically, which is the real task and the setting
    where dense retrieval + cross-encoder re-ranking are expected to help.
    """
    import re as _re
    rng = random.Random(seed)
    slt = [p for p in passages if p.source == "slt" and p.meta.get("slt_description")]
    rng.shuffle(slt)

    # Light paraphrase map: rewrite common description tokens into how a
    # consultant would actually ask, reducing lexical overlap with the passage.
    SYN = {
        "company code": "which legal entity the posting belongs to",
        "posting date": "the date the accounting entry is recognised",
        "document date": "the date printed on the source document",
        "amount": "the monetary value of the line",
        "currency": "the currency the transaction is denominated in",
        "vendor": "the supplier being paid",
        "customer": "the buyer being billed",
        "account": "the general ledger account affected",
        "cost center": "the responsibility unit charged",
        "tax": "the tax component of the line",
        "invoice": "the billing document reference",
        "voucher": "the accounting document reference",
        "quantity": "how many units are involved",
        "profit center": "the profitability unit for the posting",
        "reference": "the external identifier for the record",
    }

    def paraphrase(desc: str) -> str:
        d = desc.lower().strip()
        for k, v in SYN.items():
            if k in d:
                return v
        # Generic fallback: ask by intent without repeating the description verbatim
        # (drop the leading noun so the query is not a substring of the passage).
        words = _re.findall(r"[a-z]+", d)
        tail = " ".join(words[1:]) if len(words) > 1 else d
        return f"the field that records {tail}" if tail else f"the field for {d}"

    gold: List[GoldQuery] = []
    for p in slt[:sample]:
        desc = p.meta.get("slt_description", "").strip()
        if not desc:
            continue
        query = paraphrase(desc)
        gold.append(GoldQuery(query=query, relevant_passage_id=p.passage_id, slt_field=p.meta.get("slt_field", "")))
    return gold


# --------------------------------------------------------------------------- metrics
def _dcg(rels: List[int]) -> float:
    return sum(rel / math.log2(i + 2) for i, rel in enumerate(rels))


def evaluate_config(
    retriever: HybridRetriever, gold: List[GoldQuery], k: int
) -> Dict[str, float]:
    recall_hits = 0
    rr_sum = 0.0
    ndcg_sum = 0.0

    for g in gold:
        hits = retriever.search(g.query, k=k)
        ids = [h.passage.passage_id for h in hits]
        rels = [1 if pid == g.relevant_passage_id else 0 for pid in ids]

        if any(rels):
            recall_hits += 1
            first = rels.index(1)
            rr_sum += 1.0 / (first + 1)
            ideal = sorted(rels, reverse=True)
            denom = _dcg(ideal) or 1.0
            ndcg_sum += _dcg(rels) / denom

    n = max(1, len(gold))
    return {
        f"recall@{k}": round(recall_hits / n, 4),
        "mrr": round(rr_sum / n, 4),
        f"ndcg@{k}": round(ndcg_sum / n, 4),
        "n_queries": len(gold),
    }


# --------------------------------------------------------------------------- runner
def _make_retriever(passages, *, use_dense: bool, use_reranker: bool) -> HybridRetriever:
    # strict=False in the EVAL harness only: the benchmark deliberately measures
    # weaker configurations (including the keyword-overlap baseline). Strict mode
    # is a production guarantee against silent degradation; here degradation is
    # the very thing under measurement, so it must be allowed.
    cfg = RetrievalConfig(use_dense=use_dense, use_reranker=use_reranker,
                          final_k=10, candidate_k=20, strict=False)
    return HybridRetriever.from_corpus(passages, cfg)


def run_retrieval_eval(module: str, k: int = 5, sample: int = 40) -> Dict:
    passages = CorpusBuilder(module=module).build()
    gold = build_gold_set(passages, sample=sample)

    configs: List[Tuple[str, dict]] = [
        ("keyword", dict(use_dense=False, use_reranker=False)),   # forced no-bm25 handled below
        ("bm25", dict(use_dense=False, use_reranker=False)),
        ("hybrid", dict(use_dense=True, use_reranker=False)),
        ("rerank", dict(use_dense=True, use_reranker=True)),
    ]

    results: Dict[str, dict] = {}
    for name, kwargs in configs:
        t0 = time.monotonic()
        retriever = _make_retriever(passages, **kwargs)

        # For the "keyword" row, neutralise BM25 so we measure the pure
        # token-overlap fallback (the old behaviour).
        if name == "keyword":
            retriever._bm25 = None

        active = retriever.active_mode
        metrics = evaluate_config(retriever, gold, k=k)
        metrics["mode_active"] = active
        metrics["build_and_eval_seconds"] = round(time.monotonic() - t0, 3)
        results[name] = metrics

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "module": module,
        "corpus_size": len(passages),
        "gold_queries": len(gold),
        "k": k,
        "note": (
            "Gold set is weak-supervision: queries synthesised from SLT field "
            "descriptions, the field itself marked relevant. Measures RELATIVE "
            "ordering quality across configs, not absolute accuracy."
        ),
        "results": results,
    }
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="ERPForge retrieval quality eval.")
    parser.add_argument("--module", default="AP")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--sample", type=int, default=40)
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    report = run_retrieval_eval(args.module.upper(), k=args.k, sample=args.sample)

    print(f"\nRetrieval evaluation — module {report['module']}, "
          f"corpus={report['corpus_size']} passages, {report['gold_queries']} gold queries\n")
    header = f"{'config':<10} {'mode':<16} {'recall@'+str(args.k):<12} {'MRR':<8} {'nDCG@'+str(args.k):<10} {'sec':<7}"
    print(header)
    print("-" * len(header))
    for name, m in report["results"].items():
        print(f"{name:<10} {m['mode_active']:<16} "
              f"{m.get('recall@'+str(args.k), 0):<12} {m['mrr']:<8} "
              f"{m.get('ndcg@'+str(args.k), 0):<10} {m['build_and_eval_seconds']:<7}")
    print()

    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
        print("Wrote", args.out)


if __name__ == "__main__":
    main()