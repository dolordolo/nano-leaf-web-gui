"""A music light show for Nanoleaf Matter Wi-Fi lights, driven by Windows audio."""
import os

# numpy would reserve about 30 MB for every processor core, for big matrix maths that nothing here does.
# This has to be set before numpy is loaded.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
