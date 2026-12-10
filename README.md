# Daylight

**Follow the ad money: an ownership-aware graph of the programmatic ad supply chain, built on [Relate](https://github.com/relatedb/relate).**

> When a brand buys an ad on a website, who actually gets paid — and is that explained by who owns or manages the site?

## Use case

Two public IAB Tech Lab files describe who may sell a website's ads. The site publishes `ads.txt` / `app-ads.txt` ("these exchange accounts may sell my inventory; `DIRECT` ones are me"), and each ad exchange publishes `sellers.json` ("this account belongs to — and is paid to — this business"). Independent studies find that a quarter to a third of `DIRECT` seller IDs can't be matched across the two files, and existing validators stop at *"does the ID exist?"*.

That flags many legitimate lines (a site paid through its parent company or its declared sales house) and misses the questions buyers actually ask: **who is paid, why, and which few companies sit behind most of the mismatches?** Those are connection questions, so Daylight answers them on a graph:

- **Money map per site** — every `DIRECT` line gets a class (`clean`, `owner_explained`, `manager_explained`, `known_pattern`, `vendor_declared_direct`, `id_missing`, `unexplained`, `cant_check`) with the graph path that justifies it.
- **Root-cause roll-up** — non-clean lines grouped by the business that is actually paid, across all sites.
- **Money trails** — when an exchange pays an intermediary for a site's line, find how that intermediary pays the site (or its owner) through its own exchange, 1–2 hops (Cypher 25 quantified path patterns).
- **Reverse claims** — exchange accounts that say they pay a site, but that the site's own `ads.txt` doesn't list.
- **Agent tools** — the same answers as MCP tools, so an AI agent can check a supply path (OpenRTB `schain`) before it bids or reports.

Daylight reports what public records say on the snapshot date, with evidence. It does not label any company as fraudulent.

## How it uses Relate

| | |
|---|---|
| **Mode** | **Single file** — `data/daylight.rl` (49 MB), committed to this repo, plus a 4 MB demo store `data/daylight-demo.rl` cut from the same snapshot |
| **Why this mode** | Judges and users clone and query immediately: no server, ports, credentials or API key. The whole evidence graph is one portable artifact that every surface (CLI, HTML view, MCP server) opens **read-only**, so an agent can't alter the evidence. |
| **Relate features used** | `relate import` (bulk CSV build: 2.56M relationships), embedded Python API (`relate-db==1.5.0`, read-only connections), Cypher 25 incl. quantified path patterns and `EXISTS {}` subqueries, indexes, write-back enrichment, `relate clone` (compaction), Relate's built-in MCP server alongside ours |
| **What the graph models** | Websites, their declared owners and managers, exchange seller accounts, the businesses those accounts pay, and which paid businesses run exchanges themselves |

```mermaid
flowchart LR
  P["(:Domain:Publisher {name, reg, rank})"] -->|"DECLARES {relationship, file, class, pattern}"| A["(:Account {key, listed, seller_type})"]
  A -->|ON| S["(:AdSystem {name, available})"]
  A -->|PAID_TO| D["(:Domain {name, reg})"]
  P -->|OWNED_BY| D
  P -->|"MANAGED_BY {country}"| D
  D -->|RUNS| S
```

| Graph (snapshot 2026-12-08) | Count |
|---|---|
| Websites (`:Publisher`) with an `ads.txt` / `app-ads.txt` | 2,516 |
| `:Domain` nodes (sites, owners, managers, paid businesses) | 11,091 |
| `:AdSystem` nodes / of which `sellers.json` probed | 2,969 / 120 |
| `:Account` nodes (exchange + seller ID) | 235,235 |
| `DECLARES` relationships (554,126 `DIRECT`, 2,005,058 `RESELLER`) | 2,559,184 |
| `PAID_TO` / `OWNED_BY` / `MANAGED_BY` / `RUNS` | 79,977 / 730 / 1,462 / 1,802 |

Example — one site's money map in one query:

```cypher
MATCH (p:Publisher {name: 'bbc.co.uk'})-[d:DECLARES {relationship: 'DIRECT'}]->()
RETURN d.class AS class, count(*) AS lines ORDER BY lines DESC
```

Money trails, walking back from the site to the businesses its exchanges pay (1–2 hops):

```cypher
MATCH (p:Publisher {name: $site})-[:DECLARES]->(a0:Account)-[:PAID_TO]->(d0:Domain)
WHERE a0.seller_type IN ['INTERMEDIARY', 'BOTH'] AND d0.reg <> p.reg
WITH p, collect(DISTINCT d0.name) AS firsts
MATCH (t:Domain {reg: p.reg})
MATCH path = (t)((y:Domain)<-[:PAID_TO]-(a:Account)-[:ON]->(:AdSystem)<-[:RUNS]-(x:Domain)
             WHERE x.reg <> y.reg){1,2}(src:Domain)
WHERE src.name IN firsts
RETURN [n IN reverse(nodes(path)) | coalesce(n.name, n.key)] AS trail LIMIT 10
```

The pattern is anchored at the site and walks backwards; walking forwards from the paid business through a large exchange's accounts does not finish. The tool also accepts the site's declared owner and manager as trail ends. On the largest sites, enumerating every 2-hop path exceeds Relate's 256 MB expression limit, so the counts are computed as two aggregated hops (sets of businesses, same result where both run) and those sites show 1-hop example trails.

## Setup and run

Requires Python 3.10+ (on Debian/Ubuntu also `python3-venv`). **No API key is needed for anything below.**

**Look first, with nothing to clone.** With the `relate` CLI 1.5.0 ([install](https://relatedb.ai)), query the demo store straight from GitHub (it downloads 4 MB into memory):

```bash
relate query --mode table --load https://raw.githubusercontent.com/deepakj111/daylight-adgraph/main/data/daylight-demo.rl \
  "MATCH (p:Publisher {name: 'bbc.co.uk'})-[d:DECLARES {relationship: 'DIRECT'}]->() RETURN d.class AS class, count(*) AS lines ORDER BY lines DESC"
```

Pre-built money maps, with intermediaries shown as Company A, B, …: [`examples/bbc-money-map.html`](examples/bbc-money-map.html) and [`examples/cnn-money-map.html`](examples/cnn-money-map.html) (download and open in a browser; they are self-contained).

**Quick try (demo store, about 10 seconds).** `data/daylight-demo.rl` (4 MB) holds 73 sites cut from the same snapshot: bbc.co.uk, cnn.com, a few other large news sites, and the validation-sample sites, so every class appears. It opens in under half a second with about 400 MB of RAM. Per-site answers (`explain`, `verify`, `chains`, `viz`) are identical to the full store for these sites, because they depend only on the site's own records and the exchanges' `sellers.json`; `stats`, `top-causes` and `reverse-claims` cover only the 73 sites.

```bash
git clone https://github.com/deepakj111/daylight-adgraph && cd daylight-adgraph
python3 -m venv .venv && .venv/bin/pip install -e .
export DAYLIGHT_DB=data/daylight-demo.rl      # use the demo store for every command below
.venv/bin/daylight explain bbc.co.uk          # one site's money map with evidence paths
.venv/bin/daylight chains cnn.com             # money trails back to the site
.venv/bin/daylight verify cnn.com '[{"asi":"152media.info","sid":"152M644","hp":1},{"asi":"teads.tv","sid":"21627","hp":1}]'
```

On Windows (PowerShell), use `py -m venv .venv`, `.venv\Scripts\pip install -e .`, `$env:DAYLIGHT_DB = "data/daylight-demo.rl"` and `.venv\Scripts\daylight ...`; for MCP, change the command in `.mcp.json` to `.venv\\Scripts\\daylight.exe`. Run commands from the repo folder, or pass `--db` with the store's path.

**Full store (all 2,516 sites, the numbers in this README).** Needs about 2 GB of free RAM: Relate loads the whole graph into memory when it opens the store, which takes 5–10 s per command on a laptop (longer if the machine is swapping). Per-site queries then answer in well under a second; whole-graph roll-ups (`stats`, `top-causes`) take 10–20 s. The MCP server opens the store once, so only its first call pays the load time.

```bash
unset DAYLIGHT_DB                             # back to the default, data/daylight.rl
.venv/bin/daylight stats                      # coverage + class counts for the whole graph
.venv/bin/daylight explain bbc.co.uk          # one site's money map with evidence paths
.venv/bin/daylight top-causes                 # root-cause roll-up
.venv/bin/daylight chains cnn.com             # money trails back to the site
.venv/bin/daylight viz bbc.co.uk --out bbc.html   # self-contained HTML view (no external scripts)
.venv/bin/daylight top-causes --anonymise      # companies shown as Company A, B, ... (used for the video)
```

**Use it from an AI agent (MCP).** Open this folder in Claude Code: [`.mcp.json`](.mcp.json) registers the read-only `daylight` MCP server (`daylight serve-mcp`) on the full store; on a machine with little free RAM, change `data/daylight.rl` to `data/daylight-demo.rl` in that file. Tools:

| Tool | What it answers |
|---|---|
| `explain_domain(site)` | The site's money map, with an evidence path for each line |
| `verify_path(site, schain)` | Checks an OpenRTB `schain` (`[{asi, sid, hp}]`, spec order) hop by hop: node 0 must be the site's declared account, each later account must pay the operator of the previous exchange |
| `top_root_causes()` | Which paid businesses sit behind most non-clean `DIRECT` lines |
| `resale_chain(site)` | Money trails from the businesses paid for the site's lines back to the site, 1–2 hops |
| `reverse_claims(site)` | Exchange accounts paying the site that its `ads.txt` doesn't list |
| `graph_stats()` | Coverage and class counts |

For ad-hoc Cypher you can also run Relate's own MCP server on the same file (tools `read_cypher` and `get_schema`; needs the `relate` CLI): `relate serve -d data/daylight.rl --mcp stdio --read-only`. The agent (Claude Code, or any MCP client) uses its own model and key; Daylight itself calls no LLM.

**Rebuild from the snapshot (optional, offline):** needs the `relate` CLI 1.5.0 ([install](https://relatedb.ai)). `daylight build` imports the snapshot, classifies every `DIRECT` line, and compacts the store (about 16 minutes and 4.5 GB RAM on a laptop). The demo store rebuilds in about 5 seconds: `python scripts/make_demo_snapshot.py && daylight build --snapshot data/demo/snapshot/2026-12-08 --db data/daylight-demo.rl --work data/build/demo`. **Re-crawl (optional, online):** `daylight crawl` fetches fresh files (~20 minutes) into a new dated snapshot.

```bash
.venv/bin/pip install -e '.[dev]' && .venv/bin/python -m pytest -q   # tests build a small golden graph (needs the relate CLI)
```

## Where the data lives

| Path | Contents |
|---|---|
| `data/daylight.rl` | The Relate store (single file, read-only in use) |
| `data/daylight-demo.rl` | Demo store: 73 sites from the same snapshot (4 MB), for a quick try |
| `data/snapshot/2026-12-08/` | Normalised crawl snapshot the store is built from (gzipped JSONL + `manifest.json` with list ID, user agent and counts) |
| `data/demo/snapshot/2026-12-08/` | The demo store's subset of that snapshot (`scripts/make_demo_snapshot.py`; the manifest lists its sites) |
| `rules/known_patterns.yaml` | Documented platform patterns, each with the primary-source quote that justifies it |
| `validation/` | The stratified validation sample, both labellers' labels and the score report |
| `examples/` | Anonymised HTML money maps for `bbc.co.uk` and `cnn.com` (`daylight viz --anonymise`) |
| `results/money_trails.json` | Money-trail coverage per site and in total (`scripts/trail_coverage.py`, ~5 min) |
| `src/daylight/` | Crawler, parsers, builder, classifier, queries, MCP server, HTML view |

## What it finds (snapshot 2026-12-08)

Every one of the 554,126 `DIRECT` lines is classified, with its evidence path (`daylight stats`):

| Class | What the records say | `DIRECT` lines | Share |
|---|---|---:|---:|
| `clean` | Seller ID is listed, and the account is paid to the site itself | 14,500 | 2.6% |
| `owner_explained` | Paid to the site's declared `OWNERDOMAIN` | 19,741 | 3.6% |
| `manager_explained` | Paid to the site's declared `MANAGERDOMAIN` | 16,749 | 3.0% |
| `known_pattern` | Google Open Bidding seat (documented, see `rules/`) | 20,743 | 3.7% |
| `vendor_declared_direct` | Declared `DIRECT`; the exchange lists the account as `INTERMEDIARY`/`BOTH`, paid to another business | 88,775 | 16.0% |
| `id_missing` | Seller ID not in the exchange's `sellers.json` (82,463 of them are Google `pub-` IDs, 68,936 from one site; see below) | 164,562 | 29.7% |
| `unexplained` | Listed as `PUBLISHER`, but paid to a different, undeclared domain | 32,396 | 5.8% |
| `cant_check` | Exchange not probed (145k), probed but unavailable (43k), or seller confidential / no domain (9k) | 196,660 | 35.5% |

What the graph shows:

1. **Ownership explains part of the mismatch.** Of the 357,466 checkable lines, only 14,500 are paid straight to the site, so a validator that expects the paid domain to equal the site would flag the rest. 36,490 of those lines are paid to the site's declared owner or manager: 10.6% of everything such a validator flags, and 20.5% of the lines whose paid business is known. Example: `bbc.co.uk` has 83 `DIRECT` lines; none is paid to `bbc.co.uk` itself, 35 are paid to its declared owner, 8 are Open Bidding seats, 4 IDs are not listed, and 36 are on exchanges outside the probe.
2. **Missing seller IDs: 46.0% of checkable `DIRECT` lines, or 31.2% excluding Google.** One site skews the overall figure: `exblog.jp`, a blog host, declares 70,975 `DIRECT` lines (12.8% of all), and 68,936 of them are Google `pub-` IDs not in Google's `sellers.json`, which is 84% of all missing Google IDs. Without `exblog.jp` the rate is 33.2% (95,523 of 287,865 checkable lines), and the median site with any missing ID has 10 of them. The non-Google rate barely moves (31.2%), in line with the quarter-to-a-third reported by earlier studies.
3. **One missing ID, hundreds of sites.** The most widely shared missing ID is declared `DIRECT` by 384 different sites, and 15 such IDs each appear on 166 or more sites. That pattern (probably one sales house's account, copied into many files) is invisible to a per-file validator and is a single aggregation in the graph. As with every number here, "missing" means absent from the file the exchange published on 2026-12-08; for the top ID, that is the file the exchange's `sellers.json` URL redirects to on its own CDN.
4. **Root causes are a long tail.** 109,518 lines are declared `DIRECT` but paid to an intermediary. The 15 largest paid businesses account for 42.1% of them, but Google Open Bidding alone is 18.9%; the next 14 businesses together are 23.2%. Outside Google, no single company explains much of the problem. `daylight top-causes` lists them with publisher and exchange counts.
5. **Money trails back to the site.** For each intermediary-paid `DIRECT` line, Daylight checks whether the paid business pays the site (or its declared owner/manager) back through its own exchange, within two hops (`scripts/trail_coverage.py`, results in `results/money_trails.json`). 91.4% of Google Open Bidding lines close the loop (Google's own account pays the site), which the graph shows independently of the documented rule. For `vendor_declared_direct` lines it is 19.9% (17,682 lines: 11,778 in one hop, 5,904 in two): for those, the records show a route by which the money can reach the site; for the other 80%, they show none. 1,107 of the 1,722 sites with `vendor_declared_direct` lines have at least one such line with a closed trail. A trail is a route the public records allow, not an observed transaction.

### Validation

`scripts/validate_sample.py sample` draws a stratified sample of 120 `DIRECT` lines, 15 per predicted class, with a fixed seed. Each row in `validation/sample_blind.json` carries only the raw evidence: the site's `ads.txt` lines with its `OWNERDOMAIN`/`MANAGERDOMAIN`, and the matching `sellers.json` entry. Labels were assigned from that evidence without seeing Daylight's prediction.

**Who labelled:** the first-pass labels were made by an AI assistant (Google Antigravity / Gemini), blind to the predictions. When the Google rule was narrowed (see `rules/known_patterns.yaml`), the author relabelled the 12 affected Google rows from `known_pattern` to `id_missing`; that relabel was not blind, and the notes in the file say so. Because the labels are not independent human judgements, read the result as a consistency check of the rules against the raw records, not as ground truth.

| | Result (`validation/score_report.json`) |
|---|---|
| Agreement | **116 / 120 = 96.7%** (Wilson 95% CI 91.7–98.7%) |
| Per-class precision | 100% for every class except `unexplained`: 11 / 15 |
| Disagreements | All 4 are lines Daylight calls `unexplained` where the labeller recognised a sister company that the site does not declare as owner or manager (e.g. a publisher group's `.com` vs `.es` domain) |

**Second, independent labeller.** A Claude Code sub-agent (Claude Opus 5.5) relabelled all 120 rows from a copy of the evidence with Gemini's labels, the notes and Daylight's predictions removed. It was not allowed to open the repository. It was given the eight class definitions in rule order, and asked to give the literal-rule label plus an optional `alt_label` where a human might judge differently (`validation/labels_second_pass.json`, compared by `scripts/compare_labellers.py`):

| | Result |
|---|---|
| Second pass vs Gemini | 116 / 120 (Cohen's κ = 0.96) |
| Second pass vs Daylight | 120 / 120 |
| Where the labellers differ | The same 4 sister-company rows. The second pass labelled them `unexplained` by the literal rule and set `alt_label` to Gemini's owner/manager label |

This shows that the code applies the written rules as a reader would on this sample. It does not show that the rules are right: both labellers are AI models, and the second one was given the same rules that Daylight implements. The open question is the sister-company call, which the Limitations below describe.

The sample is stratified, so 96.7% is not a population accuracy. Weighted by each class's share of all `DIRECT` lines, the same per-class results give about 98%, but with 15 rows per class that estimate is rough. `known_pattern` has only 3 rows after the relabel, too few to measure.

## Limitations

- **One day's snapshot.** `ads.txt` files change constantly; every number is dated 2026-12-08.
- **Coverage.** The sample is the Tranco top 12,000 sites, so the long tail is not represented. Only 120 exchanges were probed for `sellers.json`: the 80 most-declared, plus 40 that intermediaries in those files run themselves (a second pass, for money trails); lines on the other 2,849 ad systems (145k `DIRECT` lines) are `cant_check`. 16 of the 120 exchanges probed had no usable `sellers.json` (blocked, missing, or redirected to another company's file); their lines are `cant_check`, never `id_missing`.
- **Ownership is only what sites declare.** Sister brands not listed in `OWNERDOMAIN`/`MANAGERDOMAIN` stay `unexplained` (this caused most validation disagreements). For example, `cnn.com` lines paid to `warnermedia.com` or `discovery.com`, and `theguardian.com` lines paid to `guardian.co.uk`, are `unexplained` because the sites don't declare those domains.
- **Seller IDs are matched exactly, including case.** About 1% of `id_missing` lines (1,727) would match if case were ignored.
- **Known patterns are deliberately narrow.** A rule changes a line's class only when the platform's own documentation describes the mechanism. Google's sellers.json omissions are *annotated* (`google_not_listed`) but stay `id_missing`, because Google states AdSense, AdMob and Ad Manager publishers are included.
- **Redirected sellers.json files** are accepted only for an allow-list of same-ID-space mirrors, checked against the data (e.g. 87% of `sovrn.com` IDs are found on `lijit.com`); others (e.g. `criteo.com` → `themediagrid.com`, 0.9% overlap) are rejected.

## Data sources, licences and ethics

- **Public IAB files:** `ads.txt`, `app-ads.txt` and `sellers.json`, fetched from their standard public locations with an identifiable user agent, timeouts, and a few requests per host.
- **Site list:** Tranco list [`648YX`](https://tranco-list.eu/list/648YX) (Le Pochat et al., NDSS 2019).
- **Public Suffix List** (bundled in `src/daylight/data/`, Mozilla Public License 2.0, unmodified) for registrable domains.
- **Privacy:** `CONTACT` lines are dropped when parsing; email addresses in any free-text field are reduced to `[redacted]@domain`; seller names are kept only for intermediaries (businesses), never for `PUBLISHER` entries, which may be individuals.
- **Data terms:** the MIT licence covers the code. Files under `data/` hold third-party public records (`ads.txt`, `sellers.json`) and Tranco ranks, which stay under their owners' terms; they are included so results can be reproduced.
- **Neutral reporting:** outputs state what the records say ("declared DIRECT; the exchange lists the account as INTERMEDIARY, paid to X") with the date and evidence path, never an accusation.

## Third-party tools

[`relate-db`](https://github.com/relatedb/relate) 1.5.0 and the `relate` CLI (Apache-2.0), the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) 2.3.0 (MIT), PyYAML 6.0.4 (MIT), pytest (dev).

## AI tools used

Built during the Relate by Neo4j Hackathon with substantial AI assistance, disclosed here as the rules require:

- **Claude Code (Claude Opus 5.5)** — research and idea review, crawler, parsers, graph builder, review and correction of the classification rules, documentation.
- **Google Antigravity (Gemini)** — implementation of the classifier, query layer, MCP server, HTML view and tests, from the project plan; first draft of this README; first-pass validation labels (see Validation).
- **Claude Code sub-agents (Claude Opus 5.5)** — independent second-pass validation labels, made blind to the first-pass labels and to Daylight's predictions (see Validation); an independent pre-submission review of the code, numbers and rules compliance, whose fixes are in v1.1.

Every number in this README is produced by code in this repository from the committed snapshot (`daylight stats`, `daylight top-causes`, `scripts/validate_sample.py score`).

## License

MIT — see [`LICENSE`](LICENSE).
