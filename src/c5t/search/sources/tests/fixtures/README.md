# Test fixtures

Hand-made, not recorded. The cloud session that wrote this pack could not reach the
arXiv, Crossref, OpenAlex or Semantic Scholar APIs, so each file follows the public
response format of its API with made-up records (titles, names and DOIs under the
Crossref test prefix 10.5555 are fake). No real paper, eCVT, Baja or third-party data.

Before relying on them, record one real response per API on the PC (see the pack README,
"What the PC session must check") and confirm the field names match.

| File | Format |
|---|---|
| arxiv_feed.xml | arXiv export API Atom feed (`/api/query`) |
| crossref_works.json | Crossref REST `/works?query=` reply |
| openalex_works.json | OpenAlex `/works?search=` reply |
| s2_search.json | Semantic Scholar Graph `/paper/search` reply |
| sources.toml | stand-in for the paper pack's locked sources file |
