# Data pipeline

Every exposure is written as `raw/<date>/<number>.fits`. `reduce.py` corrects it with the dark frames of the same night and writes the result to `reduced/`.

Raw files are kept for ever. Reduced files are deleted after 3 years, because they can be made again.

Exit codes of `reduce.py`: 0 is success, 3 means that there are no dark frames, 4 means that the disk is full.
