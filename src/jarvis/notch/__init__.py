"""The notch: a small dark panel at the top of the screen that shows what Jarvis is doing.

`model.py` turns events into what to show. `stage.py` decides where everything is and how it moves,
with the springs in `motion.py`, the dots in `orb.py`, and their pictures in `icons.py`. `gpu.py`
draws it on the graphics chip, or `draw.py` with Pillow. `presence.py` joins them to a running
Jarvis and to the window (ADR-110, ADR-160 to ADR-162).
"""
