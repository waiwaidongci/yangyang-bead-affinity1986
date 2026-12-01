"""Pick real inventory beads as exemplars with message-passing affinity propagation."""
import warnings

import numpy as np
from scipy.spatial.distance import cdist
from sklearn.cluster import AffinityPropagation
from sklearn.exceptions import ConvergenceWarning
from sklearn.preprocessing import RobustScaler

from src.domain.numeric import matrix, number


SIGNALS = ("chroma", "red_green_ratio", "blue_green_ratio")
REFERENCE_LIMIT = 450


def evaluate(rows, params):
    signals = matrix(rows, SIGNALS)
    # Reserve a deterministic random holdout so color-card order cannot select an entire color.
    ordered = np.array(sorted(range(len(rows)), key=lambda i: rows[i]["id"]))
    shuffled = np.random.default_rng(75).permutation(ordered)
    heldout = shuffled[::5]
    training = np.delete(shuffled, np.s_[::5])
    # Affinity propagation builds dense pairwise messages. Bound the fit
    # sample while retaining assignments for all measured inventory beads.
    reference = training[:REFERENCE_LIMIT]
    if len(np.unique(signals[reference], axis=0)) < 5:
        raise ValueError("Select at least five distinct reference signatures for the color card.")
    normalized = RobustScaler().fit(signals[reference]).transform(signals)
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
    }
