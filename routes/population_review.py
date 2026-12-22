"""Inspection-only summary of existing package and board-mask evidence."""
import math


def population_review(population, components):
    diagnostics = (components or {}).get("diagnostics") or {}
    coverage = diagnostics.get("mask_coverage_pct")
    valid = (isinstance(coverage, (int, float)) and not isinstance(coverage, bool)
             and math.isfinite(coverage) and 2.5 <= coverage <= 100)
    image_density = population.get("density")
    normalized = None
    if valid and isinstance(image_density, (int, float)) and 0 <= image_density <= 1:
        estimate = image_density / (coverage / 100)
        if estimate <= 1:
            normalized = round(estimate, 4)

    def count(key):
        value = diagnostics.get(key)
        return value if type(value) is int and value >= 0 else None

    return {
        "mode": "inspection_only",
        "supported_package_candidates": population.get("count", 0),
        "image_relative_box_coverage": image_density,
        "estimated_board_mask_coverage_pct": coverage if valid else None,
        "estimated_board_relative_box_coverage": normalized,
        "coverage_basis": "Approximate, using the detected board mask and package bounding boxes.",
        "geometry_candidates": count("edge_geometry_candidates"),
        "outside_board": count("outside_board"),
        "body_rejected": count("body_rejected"),
        "pin_rejected": count("pin_rejected"),
        "face_rejected": count("face_rejected"),
        "body_and_pins_supported": count("body_and_pins_supported"),
        "human_grade_verified": False,
        "decision_effect": "none",
        "review_note": "Inspect package markings, board condition and buyer criteria before assigning a grade. Coverage does not establish material content or payout.",
    }
