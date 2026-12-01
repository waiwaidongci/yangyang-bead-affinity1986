"""Sample observations for the documented workflow."""
import numpy as np


def observation(i, rng):
    swatches = ((18, 0.79, 0.61), (29, 1.52, 0.67), (41, 0.52, 1.74),
                (57, 1.77, 1.45), (72, 2.32, 0.90))
    chroma, red_green, blue_green = np.array(swatches[i % 5]) + rng.normal(0, [1.65, 0.075, 0.069])
    if i % 32 == 0:
        chroma += 6.5
        blue_green += 0.31
    return {"chroma": chroma, "red_green_ratio": red_green, "blue_green_ratio": blue_green}


def sample_rows():
    rng = np.random.default_rng(767)
    rows = []
    for i in range(180):
        fields = observation(i, rng)
        values = {key: value.item() if isinstance(value, np.generic) else value for key, value in fields.items()}
        rows.append({"id": f"bead-affin-{i + 1:03d}", **values})
    return rows
