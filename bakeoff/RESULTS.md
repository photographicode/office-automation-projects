# Bake-off results (synthetic data)

| Model | Task | Docs | Parse fails | Field accuracy | Docs fully right | Error detection | Detect misses | Avg time |
|---|---|---|---|---|---|---|---|---|
| nvidia_nemotron-3.5-lightning-30b-a3b | eob | 100 | 1 | 97.4% | 69% | 95/99 | 1 missed, 3 false alarms | 4.4s |
| nvidia_nemotron-3.5-lightning-30b-a3b | plan | 50 | 0 | 100.0% | 100% | - | - | 2.5s |
| nvidia_nemotron-3.5-super-vl-120b-a12b | eob | 100 | 0 | 99.9% | 98% | 100/100 | 0 missed, 0 false alarms | 3.6s |
| nvidia_nemotron-3.5-super-vl-120b-a12b | plan | 40 | 0 | 100.0% | 100% | - | - | 1.7s |
| qwen3-8b | eob | 100 | 0 | 95.4% | 40% | 70/100 | 0 missed, 30 false alarms | 83.5s |
| qwen3-8b | plan | 150 | 0 | 97.4% | 74% | - | - | 21.6s |
| qwen3.5-2b | eob | 60 | 2 | 79.9% | 0% | 18/58 | 0 missed, 40 false alarms | 62.2s |
| qwen3.5-2b | plan | 150 | 0 | 88.2% | 43% | - | - | 11.8s |
| qwen3.5-35b-a3b | eob | 30 | 0 | 98.6% | 80% | 30/30 | 0 missed, 0 false alarms | 33.9s |
| qwen3.5-35b-a3b | plan | 30 | 0 | 100.0% | 100% | - | - | 14.2s |
