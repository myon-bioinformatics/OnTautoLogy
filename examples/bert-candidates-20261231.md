# 🤖 BERT型多言語モデルの実測（#182、2026-12-31）

外部スクリプト `examples/bert_candidates.py` で実モデルを実行し、`candidate-json/1` を
`tools/tautology.py candidates` に通した記録です。本体は標準ライブラリのみのままで、
候補は `basis: hypothesis` のまま自動統合していません。

## 条件

- モデル: `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`
  revision `e8f8c211226b894fcb81acc59f3b34ba3efd5f42`、`onnx/model_quint8_avx2.onnx`（約118MB）
- 実行環境: onnxruntime 1.32.0 / tokenizers 0.21.4 / numpy 2.6.0（CPU、モデル依存は本体に入れない）
- 概念の表現: 概念名のみ（43概念）。score は cosine 類似度を [0, 1] に切り取った値で、確率ではない
- 候補: 上位3件、threshold 0.5（fixture と同じ値）
- 入力: `examples/concepts.jsonl`（SHA-256 は各候補JSONの `source.corpus_sha256`）

## 結果1: 鮭の多言語・表記揺れ（salmon / シャケ / Lachs）

候補JSON: `examples/bert-salmon-candidates-20261231.json`（終了コード 2）

| 方式 | games | reached | accuracy | mean_questions | false_merges |
|---|---:|---:|---:|---:|---:|
| model | 3 | 1 | 0.3333 | 0 | 6 |
| wobble | 3 | 2 | 0.6667 | 0 | 0 |
| guess（正直シーン） | 1 | 1 | 1.0 | 3.0 | 0 |

`salmon` は鮭（0.9327）で当たったが、`シャケ` の上位はカクテル（0.8657）・ワルイージ・ライチュウ、
`Lachs` の上位もカクテル（0.684）で、どちらも鮭は上位3件に入らなかった。

## 結果2: seeds 11語（各 seed の英名を query に）

候補JSON: `examples/bert-seeds-candidates-20261231.json`（終了コード 2）

| 方式 | games | reached | accuracy | mean_questions | max_questions | false_merges |
|---|---:|---:|---:|---:|---:|---:|
| model | 11 | 9 | 0.8182 | 0 | 0 | 10 |
| wobble | 11 | 11 | 1.0 | 0 | 0 | 0 |
| guess（正直シーン） | 11 | 11 | 1.0 | 3.18 | 5 | 0 |

外したのは `Luigi`（上位ワリオ・マリオ・パチリス、ルイージは上位3件外）と
`incident`（上位 状況報告・原因調査、インシデントは3位 0.568）。
false_merges が多いのは、上位3件のうち threshold 0.5 を超えた別概念をすべて数える契約のため。

## 読み方と限界

- この条件（概念名のみ・短い query）では、従来方式（wobble）が両方でモデルを上回った。
  モデルが効くのは名前の表記が手がかりにならない言い換えで、今回の query は英名・表記揺れが中心。
- 概念の表現を要素（elements）の文に広げる、threshold を上げる、などの条件変更は未測定。
- 量子化モデル（quint8）の数値で、fp32 モデルとは一致しない可能性がある。

## 再現

```sh
pip install onnxruntime "tokenizers==0.21.4" numpy
# Hugging Face から上記 revision の onnx/model_quint8_avx2.onnx と tokenizer.json を model/ へ
python examples/bert_candidates.py examples/concepts.jsonl --model-dir model --queries salmon > salmon.json
python examples/bert_candidates.py examples/concepts.jsonl --model-dir model --queries seeds > seeds.json
python tools/tautology.py candidates 'examples/concepts.jsonl#concepts-20261115' salmon.json
python tools/tautology.py candidates 'examples/concepts.jsonl#concepts-20261115' seeds.json
```
