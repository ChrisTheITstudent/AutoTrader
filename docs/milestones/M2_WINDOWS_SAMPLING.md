# M2 Windows sampling investigation - 21 December 2026

## Owner evidence

The owner run on the release merged in #14 reached 136, 271, 405, 540 and 674 polls at the first five checkpoints. With at most 150 more two-second polls, the previous loop could not reach the unchanged 855 minimum. All 674 observations showed usable AUD quotes and trade-based conversions. The first ten simulated reference drills passed. The saved Windows result confirmed 808 polls in 1,801.27 seconds, 47 below the minimum. The independent evaluator reproduced sampling, sampling_coverage_passed, passed and operational_passed failures. The runner also reported process_exit. All 12 recovery drills and both archives passed. Combined quote and trade availability were each 808/808. Independent Reserve supplied 18 quote selections. Depth was healthy on 803 polls, with one resynchronisation and zero sequence gaps. That run failed. The [subsequent Windows run](M2_ACCEPTANCE.md) passed with 900 polls after #16.

A depleted known depth region is a safety signal. When fewer than 20 known price levels remain on either side, the depth worker rejects the book and attempts resynchronisation. Review depth health, resyncs, sequence gaps and replay before drawing conclusions. The existing TestClient deprecation warning does not terminate collection.

## Change and validation

The original loop slept two seconds after every full collection and journal write. Roughly 227 ms extra per iteration reproduces the observed shortfall. This is a model of total overhead, not a measurement of any one Windows component.

Schedule starts against a monotonic two-second grid. Skip missed deadlines without generating substitute samples. Wait to the end of the requested duration even after the last scheduled poll. Keep all public feed intervals, warmup, error handling and thresholds unchanged. The 30-minute owner check requires 855 to 900 real observations. The report now includes scheduled_polls, missed_slots and max_collection_seconds. The last metric measures collection work only. The wrapper prints failed gate names to standard error and retains JSON on standard output.

Using the final mean overhead of 229.3 ms reproduced all six observed window counts (135, 135, 134, 135, 134, 135). The revised schedule produced 150 per window in simulation. The 120-second Linux smoke test recorded 60/60 observations and zero missed slots. It cannot establish a Windows pass.

Deterministic tests cover jitter, slow collection, suspend/resume and a host too slow to qualify. The previous Windows report remains evidence for the earlier release only. After review and merge use the new main revision for any fresh acceptance run. A prior pinned revision must not be used to verify this change. No execution or trading settings changed.
