# Application performance

Debian 13 x86-64 Cloud guest, 2 CPU quota, 8 GiB cgroup. Fresh sequential processes, one BLAS thread, default 256-dimensional lexical hash, 400 bytes of repetitious synthetic station text per workspace document, one chunk each. No competing benchmark. [Raw observations](scale.json) contain both repeats at 100 and 1,000. Timings below are the first trial at each size. The first search per mode starts with a new query after indexing. OS caches were not dropped. Warm median and nearest-rank p95 use 40 calls per mode. Four concurrent searches share one process.

|Files|Index s / CPU s|Keyword first / median / p95 ms|Hybrid first / median / p95 ms|Four hybrid ms|Backup / restore s|Peak KiB|
|---:|---|---|---|---:|---|---:|
|100|0.330 / 0.315|5.816 / 0.761 / 2.514|4.139 / 3.198 / 6.507|10.35|0.108 / 0.094|80920|
|1000|2.586 / 2.395|2.942 / 0.985 / 4.203|13.06 / 5.122 / 9.695|17.75|0.280 / 0.523|80540|
|10000|46.538 / 40.544|4.716 / 5.925 / 11.779|135.759 / 44.635 / 81.501|71.91|3.717 / 5.129|108124|

Repeats took 0.433 and 3.447 s to index. Warm hybrid medians were 3.048 and 4.946 ms. Largest run indexed about 215 files/s. DB plus sidecars reached 29,302,840 bytes and archive 3,221,635 bytes for 4 MB input. Compression is unusually favorable. Context startup took 160–484 ms plus imports 363–569 ms. Idle RSS about 46 MiB, one-second idle CPU 0–0.08 s. After the largest search workload 93.69 MiB became 93.80 after ten echoes. Echo medians 247–265 ms include simulation pacing. These are in-process services, excluding HTTP, large parsers, model and sandbox. Real smoke sampled app peak 105.9 MiB and 3.51 s startup. No inference peak inferred.

No claim of a leak or thermal endurance. Disk headroom below 1 GiB, 50k workspace walk ceiling and two-core quota made 100k and larger constrained matrices inappropriate here. No multi-hour sustained load, temp peak measurement, physical CPU or battery validation. The 56-minute test suite is not a soak. Repeat on target with separate RSS for inference and container cgroups, record disk high water during snapshot and plot after-idle memory daily.
