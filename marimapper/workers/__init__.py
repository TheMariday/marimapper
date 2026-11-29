"""The parts of capture that run on their own: two threads and one process.

The camera and the LED backend are threads. Each owns a device that cannot
be opened twice, and every blocking call they make -- OpenCV, serial, the
network -- gives up the GIL while it waits, so an interpreter each would buy
nothing.

The reconstruction is a process, because colmap is not worth taking the UI
down with, and because it is the one part that is genuinely CPU-bound.
"""
