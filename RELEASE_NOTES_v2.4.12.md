# 2.4.12 — Media Semantic Integrity (development candidate)

First correction for live incident #2544: eliminate fabricated article-title evidence in Playwright recovery; independently verify provider identity and title relevance; revalidate external player and downloaded bytes before send. Fail closed on unknown. Exact Telegram provenance unchanged. Lexical heuristic only; image and frame semantic checks, real-site acceptance and Windows regression remain open. Not an accepted release. No operator Data, Tools, private corpus or settings changes.

Static HTML recovery also no longer fabricates title metadata. Independently validate selected external player URLs before any download or footer attachment; transport test fixtures explicitly model the independent evidence step.
