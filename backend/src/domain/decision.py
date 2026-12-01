"""Handoff criterion for 珠饰色卡代表色选取."""


RULE = {"metric": 'holdout_p90_distance', "operator": '<=', "threshold": 0.65,
        "success_action": 'publish_physical_bead_exemplars', "fallback_action": 'reserve_new_bead_card'}


def handoff(result):
    value = result["metrics"][RULE["metric"]]
    eligible = value <= RULE["threshold"]
    return {
        **RULE, "observed": value, "eligible": eligible,
        "action": RULE["success_action"] if eligible else RULE["fallback_action"],
        "review_ids": [row["id"] for row in result["records"] if row["review"]],
    }
