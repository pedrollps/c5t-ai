# c5t paging

Memory notes as pages with stable addresses (`p000042`), cached in the working context (L1).

- `addresses.py`: the page table (address, note id, file, page, hash, size), never renumbered.
- `cache.py`: L1 as a page cache with a token budget, pinned slots (capped share), hits and faults.
- `policies.py`: which page leaves: LRU, ARC (Megiddo and Modha, FAST 2003) or heat (MemoryOS, arXiv 2506.06326).
- `tuning.py`: self-tuning heat weights from refaults (ARC's ghost-list idea), clamped, decaying, logged.
- `adaptive_k.py`: how many search results to page in (Adaptive-k, arXiv 2506.08479).
- `prefetch.py`: co-used pages and the next page of a file, prefetched into free room only.
- `router.py`: code shortcuts first, then one tev1 call returning `{route, page_in_queries}` under a JSON schema.
- `turn.py`: one turn: route, page in, serve the main model (MemGPT-style calls, arXiv 2310.08560), log;
  L1 laid out best match first (Lost in the Middle, arXiv 2307.03172).
- `workload.py`, `replay.py`: a repeatable made-up session and the setups it scores.

The main model asks for a page by address; in L1 it's a hit, otherwise a fault that copies it in.
Every turn writes one JSON line: what came in or left and why, what was used, any weight change.

Measured results (cloud, real plans): /mnt/project-files/c5t-paging-2026-12-26/RESULTS.md
