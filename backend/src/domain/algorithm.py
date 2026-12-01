"""Pick real inventory beads as exemplars with message-passing affinity propagation."""
import warnings

import numpy as np
from scipy.spatial.distance import cdist
from sklearn.cluster import AffinityPropagation
from sklearn.exceptions import ConvergenceWarning
from sklearn.preprocessing import RobustScaler

from src.domain.numeric import matrix, number
from src.domain.split import split_indices


SIGNALS = ("chroma", "red_green_ratio", "blue_green_ratio")
REFERENCE_LIMIT = 450


def evaluate(rows, params):
    signals = matrix(rows, SIGNALS)
    # Reserve a deterministic random holdout so color-card order cannot select an entire color.
    training, heldout = split_indices([row["id"] for row in rows])
    # Affinity propagation builds dense pairwise messages. Bound the fit
    # sample while retaining assignments for all measured inventory beads.
    reference = training[:REFERENCE_LIMIT]
    if len(np.unique(signals[reference], axis=0)) < 5:
        raise ValueError("Select at least five distinct reference signatures for the color card.")
    scaler = RobustScaler().fit(signals[reference])
    normalized = scaler.transform(signals)
    similarity = -cdist(normalized[reference], normalized[reference], metric="sqeuclidean")
    preference = float(np.quantile(similarity[np.triu_indices(len(reference), k=1)], params.preference_rank))
    estimator = AffinityPropagation(affinity="precomputed", damping=0.85,
                                    preference=preference, max_iter=600, random_state=27)
    with warnings.catch_warnings():
        warnings.simplefilter("error", ConvergenceWarning)
        try:
            estimator.fit(similarity)
        except ConvergenceWarning as error:
            raise ValueError("Exemplar assignments did not stabilize. Check swatch coverage or preference.") from error
    exemplars = reference[estimator.cluster_centers_indices_]
    if len(exemplars) < 2:
        raise ValueError("This preference resolved fewer than two swatches. Increase the preference percentile.")
    distances = cdist(normalized, normalized[exemplars])
    assigned = distances.argmin(axis=1)
    nearest = distances.min(axis=1)
    limit = max(0.25, 1.6 * np.quantile(nearest[reference], 0.95))
    counts = np.bincount(assigned, minlength=len(exemplars))
    return {
        "metrics": {
            "holdout_p90_distance": number(np.quantile(nearest[heldout], 0.9)),
            "exemplar_count": len(exemplars),
            "holdout_uncovered_share": number(np.mean(nearest[heldout] > limit)),
        },
        "diagnostics": {
            "preference": number(preference),
            "iterations": estimator.n_iter_,
            "reference_count": len(reference),
            "training_count": len(training),
            "reserve_new_card_at": number(limit),
            "swatches": [
                {"id": rows[index]["id"], "matched_count": int(count),
                 **dict(zip(SIGNALS, map(number, signals[index])))}
                for index, count in zip(exemplars, counts)
            ],
        },
        "records": [
            {"id": row["id"], "exemplar_id": rows[exemplars[label]]["id"],
             "swatch_distance": number(distance), "is_exemplar": index == int(exemplars[label]),
             "review": bool(distance > limit)}
            for index, (row, label, distance) in enumerate(zip(rows, assigned, nearest))
        ],
        # Exact fit context so a later blind re-check can reuse the *original*
        # representative beads and distance ruler instead of refitting.
        "fit": {
            "center": [float(value) for value in np.ravel(scaler.center_)],
            "scale": [float(value) for value in np.ravel(scaler.scale_)],
            "exemplars": [
                {"id": rows[index]["id"],
                 **dict(zip(SIGNALS, (float(value) for value in signals[index])))}
                for index in exemplars
            ],
            "heldout_ids": [rows[index]["id"] for index in heldout],
            "tolerance": float(limit),
        },
    }


def score_against_fit(fit, rows):
    """Score late readings on an existing fit's exemplars and ruler.

    Uses the original center/scale, representative beads and coverage line,
    so a blind re-check cannot drift by refitting.  Returns records shaped like
    ``evaluate``'s ``records`` but without ``is_exemplar`` noise.
    """
    if not rows:
        return []
    center = np.asarray(fit["center"], dtype=float)
    scale = np.asarray(fit["scale"], dtype=float)
    exemplar_rows = [
        [exemplar[field] for field in SIGNALS] for exemplar in fit["exemplars"]
    ]
    exemplar_ids = [exemplar["id"] for exemplar in fit["exemplars"]]
    signals = matrix(rows, SIGNALS)
    normalized = (signals - center) / scale
    normalized_exemplars = (np.asarray(exemplar_rows, dtype=float) - center) / scale
    distances = cdist(normalized, normalized_exemplars)
    label = distances.argmin(axis=1)
    nearest = distances.min(axis=1)
    tolerance = float(fit["tolerance"])
    return [
        {"id": row["id"], "exemplar_id": exemplar_ids[int(index)],
         "swatch_distance": number(distance), "review": bool(distance > tolerance)}
        for row, index, distance in zip(rows, label, nearest)
    ]
