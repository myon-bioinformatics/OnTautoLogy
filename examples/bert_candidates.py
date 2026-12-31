"""🤖 External BERT-type candidate producer for OnTautoLogy #182 (candidate-json/1).

The model stays outside the stdlib core: this script is run by hand with
onnxruntime + tokenizers + numpy installed, embeds every concept name and
each query with a multilingual sentence model (BERT-type, ONNX), and writes
the top candidates as hypothesis-only JSON for `tautology.py candidates`.
Score is cosine similarity clipped to [0, 1]; it is not a probability.
"""
import argparse, hashlib, json, sys
from pathlib import Path

MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
MODEL_REVISION = "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
SALMON_QUERIES = [("salmon", "鮭"), ("シャケ", "鮭"), ("Lachs", "鮭")]

def load_corpus(path):
    text = Path(path).read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.strip():
            doc = json.loads(line)
            return doc.get("document", doc)
    raise ValueError("empty corpus")

def seed_queries(corpus):
    names = corpus.get("names", {})
    out = []
    for seed in corpus["seeds"]:
        english = [n.split(":", 1)[1] for n in names.get(seed, []) if n.startswith("英名:")]
        if english:
            out.append((english[0], seed))
    return out

def embed(texts, model_dir):
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(str(Path(model_dir) / "tokenizer.json"))
    tok.enable_padding()
    tok.enable_truncation(max_length=128)
    enc = tok.encode_batch(texts)
    feeds = {
        "input_ids": np.array([e.ids for e in enc], dtype=np.int64),
        "attention_mask": np.array([e.attention_mask for e in enc], dtype=np.int64),
        "token_type_ids": np.array([e.type_ids for e in enc], dtype=np.int64),
    }
    session = ort.InferenceSession(str(Path(model_dir) / "model_quint8_avx2.onnx"),
                                   providers=["CPUExecutionProvider"])
    wanted = {i.name for i in session.get_inputs()}
    hidden = session.run(None, {k: v for k, v in feeds.items() if k in wanted})[0]
    mask = feeds["attention_mask"][..., None].astype(np.float32)
    pooled = (hidden * mask).sum(axis=1) / np.clip(mask.sum(axis=1), 1e-9, None)
    return pooled / np.clip(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-9, None)

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus")
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--queries", choices=("salmon", "seeds"), default="salmon")
    parser.add_argument("--threshold", type=float, default=0.5)
    parser.add_argument("--top", type=int, default=3)
    args = parser.parse_args(argv)
    corpus = load_corpus(args.corpus)
    concepts = corpus["concepts"]
    names = sorted(concepts)
    queries = SALMON_QUERIES if args.queries == "salmon" else seed_queries(corpus)
    vectors = embed(names + [q for q, _ in queries], args.model_dir)
    concept_vecs, query_vecs = vectors[:len(names)], vectors[len(names):]
    rows = []
    for (query, expected), vec in zip(queries, query_vecs):
        scores = concept_vecs @ vec
        ranked = sorted(zip(names, scores), key=lambda pair: -pair[1])[:args.top]
        rows.append({"query": query, "expected": expected, "candidates": [
            {"concept": name, "id": (concepts[name].get("id", name) if isinstance(concepts[name], dict) else name), "basis": "hypothesis",
             "score": round(float(min(1.0, max(0.0, score))), 4)} for name, score in ranked]})
    corpus_sha = hashlib.sha256(Path(args.corpus).read_bytes()).hexdigest()
    doc = {"schema": "candidate-json/1",
           "model": {"name": MODEL_NAME, "version": MODEL_REVISION + " onnx/model_quint8_avx2.onnx"},
           "threshold": args.threshold,
           "source": {"corpus": args.corpus, "corpus_sha256": corpus_sha,
                      "concept_representation": "concept name only", "top": args.top,
                      "score": "cosine similarity clipped to [0,1]"},
           "queries": rows}
    json.dump(doc, sys.stdout, ensure_ascii=False, indent=2)
    print()
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
