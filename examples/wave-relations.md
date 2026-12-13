# 第一弾から第三弾の関係を比較する

OTL の固定事例を `examples/sibling_format.py` で `otl-tol-graph/1` に写し、TOO の分類表で関係を選び、TOL の CLI で分類ごとの構造を調べる。循環検出は TOL が ONTO の `knowledgegraph.py` を呼ぶ。OTL は辺の本数だけを同じ規則で数え、TOL の `edges` と `unclassified_edges` に一致することを確かめる。CLI の文書にはツールの版、入力の sha256、次数、弱連結成分、独立閉路、深さが入る。それらのキーが増えても辺数の照合は壊さず、無いときは Pages の表で「—」にする。

想定する版は TOO の固定コミット `9cb231880486815666b9eea0098c5301b8cfcdb0`（版 0.6.0）の `taxontoy.py` と、TOL main `ac4a8ca98296278140eea911a1a998ea5616e380`（版 0.9.0）の `topontology.py` です。表は `taxontoy-relations/3` で、`properties` に `transitive`・`symmetric`・`inverse_of`・`acyclic`・`disjoint_with` を宣言します。`taxontoy-relations/1` も読めます。TOO/TOL は正規 CLI のみを使います。形式が変わったらこの手順と `sibling_format.py` だけを直します。

OTL のルートから実行する。`too` と `tol` は CI の `wave-relations.yml` に記載したコミットを checkout したディレクトリです。

```sh
python3 -S examples/sibling_format.py export audit examples/audit-20261114.json -o audit.json
python3 -S examples/sibling_format.py export concepts examples/concepts.jsonl#concepts-20261115 -o concepts.json
python3 -S examples/sibling_format.py export cases examples/concepts.jsonl#concepts-20261115 -o cases.json
ONTO_ROOT=ontautology_shared/_onto OTL_ROOT=. python3 -S examples/wave_relations.py too/otl-relations.json > report.json
python3 -S examples/check_wave_report.py report.json --live-onto-source onto/ontolib/graph_algorithms.py
```

`export` は監査グラフの `relation` を `kind` にそろえ、`source`・`target`・`kind` 以外の属性を落とします。向きは保存されたグラフのままで、`edges_of` の反転はかけません。`wave_relations.py` は投影を `examples/tol-export/` に書き、`too/taxontoy.py coverage --strict` と `tol/topontology.py` に渡します。`check_wave_report.py` は、両方の CLI 文書に版と sha256 があること、被覆が閉じていること、TOL の新しい構造キーがあること、そして得られた集計が `examples/wave-profiles.json` およびそこに固定した辺数と一致することを見ます。Pages の構造集計はこの JSON を表にしたものです。引数 `--live-onto-source` を明示した main 追従検査に限り、実際に checkout した ONTO のソースを SHA-256 で検証し、その値だけを比較時の期待値に反映します。他の来歴・集計・分類は従来どおり完全照合し、公開済み JSON は書き換えません。引数なしでは来歴も含めて凍結報告と完全照合します。

第一弾は 2026-11-14 の監査記録の dependsOn を集計する。第二弾は上位から下位への narrower と双方向の similarTo を別々に調べる。第三弾の判定は OTL の cases が計算し、TOL は候補、判断、肯定・否定、未登録要素それぞれの辺を集計する。分類対象外の辺数は unclassified_edges で確認できる。
