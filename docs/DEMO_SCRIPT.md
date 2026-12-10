# Daylight demo and video script (≤ 2:00)

Framing rules for anything recorded or published: neutral wording only ("declared DIRECT; the exchange lists the
account as INTERMEDIARY"), no fraud/MFA/misinformation labels, and **intermediaries shown anonymised**
("Company A, B, C…") in the video and README. Publishers appear only as positive or neutral examples.
Exact names stay available through the tools, with evidence, for anyone who runs them. For on-screen CLI output and HTML
views use `--anonymise` (e.g. `daylight top-causes --anonymise`, `daylight viz bbc.co.uk --anonymise`); for live agent
calls, keep the terminal cropped to the summary fields or ask the agent to refer to companies by letter.

## Live agent prompts (Claude Code with `.mcp.json`)

1. **Money map (`explain_domain`)**
   > Using Daylight, inspect bbc.co.uk. How many DIRECT lines would a naive validator flag, how many are explained by OWNERDOMAIN/MANAGERDOMAIN, and what remains?
2. **Supply-path check (`verify_path`)**
   > Verify this schain for cnn.com: `[{"asi": "<site's own exchange>", "sid": "<site's id>", "hp": 1}, {"asi": "<exchange 2>", "sid": "<id paid to exchange 1's operator>", "hp": 1}]`
   (spec order: node 0 is the site's own account; build it from a 1-hop trail in `daylight chains cnn.com` before recording)
3. **Money trails (`resale_chain`)**
   > For cnn.com, which of the businesses that exchanges pay for its lines pay CNN back through their own exchange?
4. **Root causes (`top_root_causes`)**
   > Which paid businesses sit behind most vendor_declared_direct and unexplained DIRECT lines across all sites?

## Video (≈1:55)

Numbers in [brackets] must be copied from `daylight stats` / `daylight top-causes` on the final build.

| Time | On screen | Voice-over |
|---|---|---|
| 0:00–0:12 | A site's `ads.txt` lines, printed from the committed snapshot in the terminal (no third-party web pages or images) | "When a brand buys an ad on a news site, who actually gets paid?" |
| 0:12–0:28 | ads.txt ↔ sellers.json graphic | "Two public files are meant to answer that. But a large share of records don't line up, and today's validators can't say why." |
| 0:28–0:55 | Claude Code calling `explain_domain("bbc.co.uk")`, then the HTML money map | "Daylight puts 2.56 million declarations from 2,516 sites into one Relate file and classifies every DIRECT line with its evidence. Here, none of the 83 DIRECT lines is paid to the site itself, and 35 trace to its declared owner — a naive validator would flag them all." |
| 0:55–1:20 | `top_root_causes` (companies shown as Company A, B, …), then the shared missing-ID list | "Across all sites, one query rolls the mismatches up to who is paid: outside Google's documented Open Bidding, it's a long tail. And one seller ID missing from its exchange's sellers.json is declared DIRECT by 384 different sites." |
| 1:20–1:40 | `resale_chain` trail (anonymised hops) | "And it follows the money back: the exchange pays a vendor, the vendor's own exchange pays the site. Across all sites, 91% of Google's Open Bidding lines trace back this way; for other vendors' 'DIRECT' lines, only one in five do." |
| 1:40–1:55 | README, tests, the single `.rl` file | "One portable file, no server, no API key. Checked against a 120-line stratified sample, labelled from the raw files by two AI models working blind. Open source, MIT." |
