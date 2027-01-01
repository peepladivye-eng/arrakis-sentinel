"""Arrakis Sentinel - world service: world, threat risk, water, harvest, rescue and sensors."""
import os

# Inference runs on small batches every few ticks; one OpenMP thread is much faster
# than spinning up a pool each call. Training scripts raise the limit explicitly.
os.environ.setdefault("OMP_NUM_THREADS", "1")
