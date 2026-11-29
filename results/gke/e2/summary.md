# E1 versus E2a cold start on GKE

E1 (stock Ollama image, model pulled at start): 5 passed runs in `results/gke/e1`.
E2a (model baked into the image): 5 passed runs in `results/gke/e2/baked`.
Every value comes from the `outcome.json` of a passed run. Failed runs are excluded.

| Phase | E1 median (ms) | E1 max (ms) | E2a median (ms) | E2a max (ms) | Median change E2a vs E1 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Node provisioning | 64000 | 67000 | 64000 | 81000 | 0 (+0.0%) |
| Image pull | 94352 | 99164 | 100631 | 114433 | 6279 (+6.7%) |
| Model load | 15917 | 19867 | 7415 | 8822 | -8502 (-53.4%) |
| Total (enqueue to first token) | 194981 | 197584 | 186156 | 211441 | -8825 (-4.5%) |

E1 runs (ms, node provisioning / image pull / model load / total):

- `20261129T201907Z-7a371bea`: 64000 / 95288 / 19278 / 194981
- `20261129T202343Z-990d29d0`: 65000 / 93383 / 15917 / 185675
- `20261129T202808Z-13148c9a`: 61000 / 99164 / 19867 / 197584
- `20261129T203251Z-a6a99044`: 62000 / 89896 / 15364 / 183216
- `20261129T203718Z-f58c0564`: 67000 / 94352 / 13446 / 195694

E2a runs (ms, node provisioning / image pull / model load / total):

- `20261129T204200Z-ac05e175`: 63000 / 101917 / 7415 / 183527
- `20261129T204634Z-d9131a05`: 64000 / 100631 / 8822 / 186156
- `20261129T205109Z-1ff33daf`: 63000 / 97237 / 4883 / 185986
- `20261129T205542Z-9105ca99`: 67000 / 95891 / 7570 / 192158
- `20261129T210019Z-b067301c`: 81000 / 114433 / 5600 / 211441
