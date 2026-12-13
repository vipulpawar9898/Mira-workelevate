# Benchmarks

Machine: Apple M1, 8 GB RAM, Darwin 27.2.0, Python 3.12.1

Same machine, same inputs and same questions for every row. Entry rows are the median of 3 fresh runs; the slow shuttle baseline is run once.

## Main challenge: Will Mira catch her bus?

| People | Approach | Total seconds | Peak memory in MiB | Time after one update | Checker points |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1,000 | Baseline | 6.58 | 35 | 0.281 s | 20.00/20 |
| 1,000 | Entry | 0.08 | 33 | 0.5 ms (first: 23 ms) | 20.00/20 |
| 10,000 | Baseline | 609.33 | 204 | 3.374 s | 20.00/20 |
| 10,000 | Entry | 0.49 | 89 | 5.3 ms (first: 291 ms) | 20.00/20 |

- 1,000 people: one new marshal row for R017 changes 47 of 1113 answers. The entry re-answers only 54 affected questions; replaying the same row changes 0 answers (0.00 ms).
- 10,000 people: one new marshal row for R017 changes 53 of 11125 answers. The entry re-answers only 60 affected questions; replaying the same row changes 0 answers (0.00 ms).
- Entry update cost: the first update builds a record-id map once by re-reading the input files, so normal runs pay nothing for it; every later update touches only the changed trip.
- Baseline update cost: it keeps no index, so each affected question is answered again by scanning every record list.

## Practice 01-03

| Track | People | Approach | Load or index ms | Total seconds | Peak memory MiB | Warm p95 lookup µs |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| people | 1,000 | Baseline | 2.1 | 0.04 | 17 | 93.0 |
| people | 1,000 | Entry | 2.5 | 0.04 | 18 | 0.8 |
| people | 10,000 | Baseline | 11.4 | 0.74 | 24 | 785.5 |
| people | 10,000 | Entry | 18.0 | 0.06 | 26 | 0.8 |
| memory | 1,000 | Baseline | 2.2 | 0.12 | 18 | 74.1 |
| memory | 1,000 | Entry | 2.1 | 0.04 | 18 | 0.8 |
| memory | 10,000 | Baseline | 14.9 | 7.51 | 32 | 762.2 |
| memory | 10,000 | Entry | 30.8 | 0.08 | 31 | 1.0 |
| context | 1,000 | Baseline | 2.9 | 0.04 | 18 | 93.2 |
| context | 1,000 | Entry | 1.9 | 0.04 | 18 | 1.6 |
| context | 10,000 | Baseline | 17.6 | 0.22 | 27 | 928.7 |
| context | 10,000 | Entry | 18.3 | 0.05 | 25 | 1.5 |

## Practice 04 rush

| People | Workers | Approach | Full briefs | Simulated p95 ms | Last finish ms | Real seconds | Peak memory MiB |
| ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 24 | Baseline | 196 (20.0%) | 18400 | 18900 | 0.04 | 17 |
| 1,000 | 24 | Entry | 980 (100.0%) | 47600 | 50000 | 0.04 | 17 |
| 10,000 | 24 | Baseline | 1960 (20.0%) | 182850 | 187900 | 0.07 | 27 |
| 10,000 | 24 | Entry | 4793 (48.9%) | 295000 | 300000 | 0.07 | 26 |
| 10,000 | 20 | Baseline | misses a deadline | - | - | - | - |
| 10,000 | 20 | Entry | 3530 (36.0%) | 293950 | 300000 | 0.09 | 28 |

