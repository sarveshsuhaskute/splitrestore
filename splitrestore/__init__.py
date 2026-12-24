import os

# The risk model scores many tiny batches. One thread is faster than many threads waiting for each other,
# and experiments already run several seeds in parallel. Must be set before scikit-learn is imported.
os.environ.setdefault("OMP_NUM_THREADS", "1")
