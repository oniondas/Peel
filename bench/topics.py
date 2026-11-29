"""Research goals used by the benchmark. Each gets a frozen arXiv corpus
(bench/data/corpora/<slug>.json) so every variant and seed sees the same
literature."""

TOPICS = [
    {"slug": "sae-absorption", "field": "ML interpretability",
     "goal": "Reduce feature absorption in sparse autoencoders trained on language model activations",
     "query": 'abs:"sparse autoencoder" AND abs:feature'},
    {"slug": "reward-hacking", "field": "ML alignment",
     "goal": "Detect and prevent reward hacking in language models trained with reinforcement learning",
     "query": 'abs:"reward hacking"'},
    {"slug": "kv-cache", "field": "ML systems",
     "goal": "Compress the KV cache of long-context language models without losing accuracy",
     "query": 'abs:"KV cache" AND abs:compression'},
    {"slug": "diffusion-memorization", "field": "Generative models",
     "goal": "Reduce training-data memorization in text-to-image diffusion models without hurting image quality",
     "query": 'abs:memorization AND abs:diffusion'},
    {"slug": "protein-fitness", "field": "Computational biology",
     "goal": "Improve how well protein fitness predictors generalise to mutations far from the training data",
     "query": 'abs:protein AND abs:fitness AND abs:prediction'},
    {"slug": "battery-degradation", "field": "Materials / energy",
     "goal": "Predict lithium-ion battery degradation early from the first few charge cycles",
     "query": 'abs:battery AND abs:degradation AND abs:prediction'},
]
BY_SLUG = {t["slug"]: t for t in TOPICS}
