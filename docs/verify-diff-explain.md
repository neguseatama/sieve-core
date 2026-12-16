# Reading result documents back: verify, diff and explain

`run` writes a result document: the engine name and version, the facts,
the settings (`params`), the input record (`input_items`,
`input_sha256`) and the `stats`. Three commands read that document back
without writing any file. All three print to standard output only, all
three keep the input and the record byte for byte, and item content
never reaches their streams. Each command also exists as a module
function with the same name: `verify(input_text, recorded_text)`,
`diff(record_a, record_b)` and `explain(record, input_text, fact_id)`.

## verify: run it again and compare

```bash
sieve-core verify INPUT.jsonl RESULT.json
```

`verify` re-runs the input with the `params` recorded in the result
document and compares the rebuilt document with the record byte for
byte. The outcome is one line:

```text
verify: reproduced
```

when the bytes match (exit 0), or

```text
verify: changed
input_changed
facts_changed
```

when they do not (exit 1). The cause words name what moved, every cause
that applies, without duplicates, in this order:

- `input_changed` — the input's fingerprint differs from the
  `input_sha256` the record carries.
- `engine_version_changed` — the record's `engine.version` differs from
  the version reading it.
- `facts_changed` — the re-run facts differ from the recorded ones (a
  rebuild that cannot complete counts here too).

A document that version 1.3.0 or 1.4.0 wrote from non-default options
verifies as `changed` with `engine_version_changed` and `facts_changed`:
those versions recorded the default thresholds in `params` instead of
the values they used.

A record that cannot serve as a result document (not the document
shape, or `params` the engine would reject) exits 2 with `bad_record`;
an unreadable file exits 2 with `sieve-core: cannot read …`.

## diff: line two documents up

```bash
sieve-core diff A.json B.json
```

`diff` compares two result documents and prints the report as JSON,
keys ascending, exit 1 when anything differs and exit 0 when nothing
does. Facts match by their `item_ids` sets — the same items are the
same fact, whatever `fact_id` each side gave it — and the report never
carries item content. For the bundled seven-item sample, `A.json` from
a plain `run` and `B.json` from `run --sync-window 10 --sigmoid-k0 2.0`
report:

```json
{
  "changed": [
    {
      "confidence_score": {"a": 0.989, "b": 0.9526},
      "item_ids": ["a1", "a2", "a3", "c1", "m1"],
      "synchrony": {"a": null, "b": {"first": 1000, "last": 9000,
                                     "span": 8000, "timestamped": 5,
                                     "window": 10, "window_count": 3,
                                     "window_roles": 1,
                                     "window_start": 1000}}
    },
    {
      "confidence_score": {"a": 0.8176, "b": 0.5},
      "item_ids": ["z1", "z2"],
      "synchrony": {"a": null, "b": {"first": 2000, "last": 2060,
                                     "span": 60, "timestamped": 2,
                                     "window": 10, "window_count": 1,
                                     "window_roles": 1,
                                     "window_start": 2000}}
    }
  ],
  "facts": {"changed": 2, "only_a": 0, "only_b": 0, "same": 0},
  "input_same": true,
  "params": {"sigmoid_k0": {"a": 1.5, "b": 2.0},
             "sync_window": {"a": null, "b": 10}}
}
```

The `changed` entries are ordered by `item_ids` ascending and carry both
values of every differing field among `independent_sources_count`,
`confidence_score`, `cycles` and `synchrony`. Facts that exist on one
side only are counted in `only_a` and `only_b`; `params` carries both
values of every differing setting; `input_same` says whether the two
records were built from the same input bytes.

## explain: how one confidence was reached

```bash
sieve-core explain RESULT.json FACT_ID --input INPUT.jsonl
```

`explain` shows, as JSON, how the confidence of one fact was decided.
The input must be the one the record was built from: the input's
fingerprint has to match the record's `input_sha256`, otherwise the
command exits 1 with the word `input_changed` and no report. For the
bundled sample and `FACT-001`:

```json
{
  "confidence_score": 0.989,
  "confidence_score_raw": 0.9890130573694068,
  "exponent": 4.5,
  "fact_id": "FACT-001",
  "independent_sources_count": 3,
  "independent_sources_unit": "author_roles",
  "items": [
    {"author_id": "bot_1", "author_role": "bot",
     "density": 0.5666666666666667, "item_id": "a1"},
    {"author_id": "bot_2", "author_role": "bot",
     "density": 0.5714285714285714, "item_id": "a2"},
    {"author_id": "bot_3", "author_role": "bot",
     "density": 0.5483870967741935, "item_id": "a3"},
    {"author_id": "cit_1", "author_role": "citizen",
     "density": 0.4, "item_id": "c1"},
    {"author_id": "media_1", "author_role": "media",
     "density": 0.5277777777777778, "item_id": "m1"}
  ],
  "params": {"sigmoid_alpha": 3.0, "sigmoid_k0": 1.5}
}
```

The report carries each of the fact's items with its `item_id`,
`author_id`, `author_role` and the default density of the content (the
unique-character ratio the engine filters with); the independent source
count with the unit it was counted in; the sigmoid inputs and the
exponent `alpha*(k-k0)`; and the score before rounding
(`confidence_score_raw`) and as the record holds it
(`confidence_score`). `confidence_score_raw` is the value of
`1/(1+exp(-alpha*(k-k0)))` on the machine that runs `explain`, so its
last digits can differ between platforms; the recorded value is the
rounded one and stays the same.

An unknown FACT_ID exits 1 with `fact_not_found`. When the recomputed
score disagrees with the recorded `confidence_score`, the record does
not match its inputs: nothing is printed and the word is
`record_mismatch` (exit 1).

## How k is counted

The engine counts each distinct `author_role` value among the fact's
items once. The count `k` behind `independent_sources_count` is the
number of different roles — not the number of items and not the number
of authors. Two items that share a role count as one independent
source; five items from three roles count as three. The bundled sample
shows it: the pier-road fact holds five items from the roles `bot`,
`citizen` and `media`, so `k` is 3 and the confidence is
`1/(1+exp(-3.0*(3-1.5)))`, which rounds to `0.989`.

`explain` recounts `k` from the input you hand it, exactly the way the
engine counted it when the record was written, and reports the unit as
`author_roles`. The recomputed score then has to agree with the
recorded one, which is what ties the report to the record.

## Words and exit codes

| command | 0 | 1 | 2 |
|---|---|---|---|
| `verify` | `reproduced` | `changed` + cause words | usage, `bad_record`, unreadable |
| `diff` | no difference | difference | usage, `bad_record`, unreadable |
| `explain` | the report | `input_changed`, `fact_not_found`, `record_mismatch` | usage, `bad_record`, unreadable |

The cause words are `input_changed`, `engine_version_changed`,
`facts_changed`; the record error words are `record_mismatch`,
`fact_not_found`, `bad_record`. All six are closed words of the command
surface, listed in the READMEs in the same order the module constants
(`CAUSE_WORDS`, `RECORD_ERROR_WORDS`) hold.

---

# 結果文書を読み返す: verify・diff・explain

`run` は結果文書を書きます: エンジン名と版、事実、設定（`params`）、入力の記録（`input_items` と `input_sha256`）、そして `stats`。3 つのコマンドは、その文書を何も書かずに読み返します。どれも標準出力にだけ書き、入力と記録をバイト単位で保ち、項目の本文はどの出力ストリームにも現れません。各コマンドには同名のモジュール関数もあります: `verify(input_text, recorded_text)`、`diff(record_a, record_b)`、`explain(record, input_text, fact_id)`。

## verify: 実行し直して比べる

```bash
sieve-core verify INPUT.jsonl RESULT.json
```

`verify` は、結果文書が記録した `params` で入力を実行し直し、組み立てた文書を記録とバイト単位で比べます。結果は 1 行です。バイトが一致すれば `verify: reproduced`（終了コード 0）、一致しなければ `verify: changed`（終了コード 1）に続いて原因語が並びます。原因語は、動いたものを全て、重複なくこの順で名指します:

- `input_changed` — 入力の指紋が、記録が持つ `input_sha256` と違う。
- `engine_version_changed` — 記録の `engine.version` が、読んでいる今の版と違う。
- `facts_changed` — 実行し直した事実が、記録された事実と違う（組み立てが完了しない場合もここに数える）。

1.3.0 または 1.4.0 が既定以外のオプションで書いた結果文書は、`changed` に `engine_version_changed` と `facts_changed` を添えて報告されます: それらの版は、使った値ではなく既定のしきい値を `params` に記録していたためです。

結果文書として使えない記録（文書の形でない、エンジンが受け付けない `params`）は `bad_record` とともに終了コード 2、読めないファイルは `sieve-core: cannot read …` で終了コード 2 です。

## diff: 2 つの文書を並べる

```bash
sieve-core diff A.json B.json
```

`diff` は 2 つの結果文書を比べ、報告を JSON で出します。キーは昇順。何かが違えば終了コード 1、何も違わなければ 0 です。事実は `item_ids` の集合で一致を見ます — 同じ項目なら、両側が付けた `fact_id` が違っても同じ事実です — そして報告は項目の本文を運びません。同梱の 7 項目サンプルについて、plain な `run` の `A.json` と `run --sync-window 10 --sigmoid-k0 2.0` の `B.json` は、上の英語の節に示した報告になります。

`changed` の項目は `item_ids` の昇順で並び、`independent_sources_count`・`confidence_score`・`cycles`・`synchrony` のうち違う項目の両方の値を運びます。片側にしかない事実は `only_a` と `only_b` に数えられ、`params` は違う設定の両方の値を運び、`input_same` は 2 つの記録が同じ入力バイトから作られたかを示します。

## explain: 確信度がどう決まったか

```bash
sieve-core explain RESULT.json FACT_ID --input INPUT.jsonl
```

`explain` は、1 つの事実の確信度がどう決まったかを JSON で見せます。入力は記録を作ったときの入力でなければなりません: 入力の指紋が記録の `input_sha256` と一致しなければ、報告を出さずに `input_changed` の 1 語で終了コード 1 です。同梱サンプルと `FACT-001` では、上の英語の節に示した報告になります。各項目は `item_id`・`author_id`・`author_role` と、内容の既定の密度（エンジンがふるいに使う文字種の比率）を運び、独立な出どころの数と数えた単位、シグモイドの入力と指数 `alpha*(k-k0)`、丸め前の得点（`confidence_score_raw`）と記録が持つ得点（`confidence_score`）が並びます。`confidence_score_raw` は `explain` を実行する機械が計算した `1/(1+exp(-alpha*(k-k0)))` の値なので、末尾の桁は環境で変わることがあります。記録される値は丸めた値で、同じままです。

記録にない FACT_ID は `fact_not_found` で終了コード 1。再計算した得点が記録の `confidence_score` と違うときは、記録が入力と一致していないということです: 何も出さずに `record_mismatch`（終了コード 1）。

## k の数え方

エンジンは、事実に入る項目の `author_role` の値ごとに 1 つずつ数えます。`independent_sources_count` の背後にある数 `k` は、異なる役割の数です — 項目の数でも、著者の数でもありません。同じ役割を共有する 2 項目は独立な出どころとして 1 つに数えられ、3 つの役割から来る 5 項目は 3 になります。同梱サンプルが示します: 道路の事実は `bot`・`citizen`・`media` の 3 つの役割から来る 5 項目を持ち、`k` は 3、確信度は `1/(1+exp(-3.0*(3-1.5)))` で、丸めると `0.989` です。

`explain` は、渡された入力から、記録が作られたときにエンジンが数えたのと同じ数え方で `k` を数え直し、単位を `author_roles` として報告します。そして再計算した得点が記録の得点と一致しなければならず、これが報告を記録に結び付けます。

## 語と終了コード

| コマンド | 0 | 1 | 2 |
|---|---|---|---|
| `verify` | `reproduced` | `changed` + 原因語 | 使い方、`bad_record`、読めない |
| `diff` | 差なし | 差あり | 使い方、`bad_record`、読めない |
| `explain` | 報告 | `input_changed`、`fact_not_found`、`record_mismatch` | 使い方、`bad_record`、読めない |

原因語は `input_changed`・`engine_version_changed`・`facts_changed`、記録の誤り語は `record_mismatch`・`fact_not_found`・`bad_record`。6 つの語はすべてコマンド表面の閉じた語で、README にはモジュールの定数（`CAUSE_WORDS`、`RECORD_ERROR_WORDS`）と同じ順で並んでいます。
