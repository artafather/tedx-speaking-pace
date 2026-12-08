# Maintaining the published data

Layout assumed by `publish_update.sh` (it lives in the staging folder, next to this repository):

```
tedx-pace-publish/
  publish_update.sh      <- the one command
  repo/                  <- this git repository (remote: github.com/artafather/tedx-speaking-pace)
  kaggle_dataset/        <- Kaggle dataset package (generated)
  kernel/                <- Kaggle notebook package (generated)
  venv/                  <- python venv with kaggle, pandas, numpy, matplotlib, nbformat, pytest
```

Prerequisites: `gh` logged in as `artafather`, Kaggle credentials for `artafather` in `$KAGGLE_CONFIG_DIR/kaggle.json` (chmod 600).

```bash
# after the 10k run has finished and wrote summary_top10k.json, talks_top10k.csv, bins_top10k*.csv, tedx_pace_top10k*.png, wpm_matrix_top10k.npy:
./publish_update.sh /workspace/tedx-pace            # directory that holds the *_top10k outputs
```

It (1) checks that all `*_top10k` outputs exist and that the run is complete, (2) runs `export_derived.py` into `repo/results/top10k/`, (3) rebuilds the dictionary, Kaggle package (description now includes both runs), cover image and notebook, (4) runs the unit tests, (5) commits and pushes to GitHub, (6) creates a new Kaggle dataset version, updates its metadata (cover, update frequency, provenance), re-pushes the notebook and prints the usability rating from `kaggle datasets list -m`.
Use `DRY_RUN=1 ./publish_update.sh DIR` to build everything without pushing.
Afterwards edit the "Results" section of the README by hand (numbers/plots for 10k).
