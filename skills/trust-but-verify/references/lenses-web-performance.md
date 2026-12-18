# Web performance

## `web-performance` · Loading, responsiveness and visual stability

Identify the page, action, device class, time window and claim under review. For a source review, trace the changed path and report risks. For a measured claim, use the supplied measurements and their collection conditions. Keep the review read-only.

| Evidence | What it can establish |
| --- | --- |
| Source or patch | A reachable cause or risk. Cite the resource or code path and the measurement that would test it. |
| Lab run or browser trace | What happened in that run. Record network, CPU, cache and interaction conditions when available. A load without interaction leaves INP unknown. |
| Real user monitoring or CrUX | The distribution for the measured population. Keep page data separate from origin aggregates and mobile separate from desktop. |

For a [Core Web Vitals](https://web.dev/articles/vitals) pass claim, check the 75th percentile of each field metric for the same population. A single miss refutes the claim. A pass requires all three. Otherwise identify the missing evidence.

| Metric | Good | Where to trace a regression |
| --- | --- | --- |
| Largest Contentful Paint (LCP) | ≤ 2.5 s | Identify the actual element. Trace server response, resource discovery, priority, transfer and render delay. |
| Interaction to Next Paint (INP) | ≤ 200 ms | Identify the interaction. Separate input delay, handler work and presentation delay. Check competing main-thread work. |
| Cumulative Layout Shift (CLS) | ≤ 0.1 | Locate the unexpected shift and its cause. Check space reserved for media, fonts and late content. |

Inspect caching, bundles and third-party work only where they affect the path. Compare before and after under equivalent conditions. Separate observed regressions from suspected causes. A new lab run cannot confirm a change in field data.

**Exit criterion**. Give the scope, evidence type, value with units where applicable, source locator and verdict for each requested check. For an unsupported verdict, mark the check `Uncovered` and name the decisive measurement. For source-only requests, finish with the traced path, risk or clearance, and a verification method. Keep hypotheses out of confirmed defect totals.
