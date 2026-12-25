# 第一弾から第三弾の関係を比較する

OTL の固定事例を `examples/sibling_format.py` で `otl-tol-graph/1` に写し、TOO の分類表で関係を選び、TOL の CLI で分類ごとの構造を調べる。循環検出は TOL が ONTO の `knowledgegraph.py` を呼ぶ。OTL は辺の本数だけを同じ規則で数え、TOL の `edges` と `unclassified_edges` に一致することを確かめる。CLI の文書にはツールの版、入力の sha256、次数、弱連結成分、独立閉路、深さが入る。それらのキーが増えても辺数の照合は壊さず、無いときは Pages の表で「—」にする。

## 現行の main 追従検査

[CI と同じ手順](../.github/workflows/wave-relations.yml)では、OTL のルート配下に TOO (TaxOntOy) を `too/`、TOL (TopOntoLogy) を `tol/`、ONTO を `onto/` として、それぞれの main を checkout する。新しい作業ディレクトリで実行し、既存の checkout がある場合は内容・版を確認してから使う。現行の分類表は `too/otl-relations.toon`（`taxontoy-relations/3`）で、TOO/TOL を通す入力は `/2` と `/3` に対応する。旧 `/1` は OTL の過去資料の読取り用であり、現行 TOO の入力とはしない。

```sh
git clone --depth 1 --branch main https://github.com/myon-bioinformatics/TaxOntOy too
git clone --depth 1 --branch main https://github.com/myon-bioinformatics/TopOntoLogy tol
git clone --depth 1 --branch main https://github.com/myon-bioinformatics/ONTO onto
git rev-parse HEAD
git -C too rev-parse HEAD
git -C tol rev-parse HEAD
git -C onto rev-parse HEAD
ONTO_ROOT=onto OTL_ROOT=. python3 -S scripts/ci_checks.py build-wave-report --input too/otl-relations.toon --output report.json
```

この入口は3弾の投影を作成し、既存の照合を行う。下の個別出力は内容を観察するための例であり、報告生成の前提ではない。出力先 `report.json` は必要に応じて別名にできる。既存 checkout を削除して作り直す再生成手順とは区別する。

```sh
python3 -S examples/sibling_format.py export audit examples/audit-20261114.json -o audit.json
python3 -S examples/sibling_format.py export concepts examples/concepts.jsonl#concepts-20261115 -o concepts.json
python3 -S examples/sibling_format.py export cases examples/concepts.jsonl#concepts-20261115 -o cases.json
```

## 報告の照合と凍結記録

`export` は監査グラフの `relation` を `kind` にそろえ、`source`・`target`・`kind` 以外の属性を落とします。向きは保存されたグラフのままで、`edges_of` の反転はかけません。`wave_relations.py` は投影を `examples/tol-export/` に書き、`too/taxontoy.py coverage --strict` と `tol/topontology.py` に渡します。`check_wave_report.py` は、両方の CLI 文書に版と sha256 があること、被覆が閉じていること、TOL の新しい構造キーがあること、そして得られた集計が `examples/wave-profiles.json` およびそこに固定した辺数と一致することを見ます。Pages の構造集計はこの JSON を表にしたものです。引数 `--live-onto-source` を明示した main 追従検査に限り、実際に checkout した ONTO のソースを SHA-256 で検証し、その値だけを比較時の期待値に反映します。他の来歴・集計・分類は従来どおり完全照合し、公開済み JSON は書き換えません。引数なしの `python3 -S examples/check_wave_report.py report.json` は来歴も含めて凍結報告と完全照合する。過去の完全再現には、その報告に対応する OTL・TOO・TOL・ONTO の記録済みリビジョンを用いる。現在の main を取得する手順は、過去の固定入力を再現することとは異なる。

第一弾は 2026-11-14 の監査記録の dependsOn を集計する。第二弾は上位から下位への narrower と双方向の similarTo を別々に調べる。第三弾の判定は OTL の cases が計算し、TOL は候補、判断、肯定・否定、未登録要素それぞれの辺を集計する。分類対象外の辺数は unclassified_edges で確認できる。
