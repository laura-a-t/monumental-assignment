from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Tuple

from flask import Flask, jsonify, render_template, request

# -----------------------------------------------------------------------------
# Import YOUR optimizer (unchanged). Put your WallPlanner code into planner.py.
# Expected:
#   - WallPlanner.brick_grid: list[list[Brick]]
#   - WallPlanner.wall_complete() -> bool
#   - WallPlanner.choose_next_station() -> (Station|None, set[Brick])
#   - WallPlanner.lay_bricks(iterable_of_bricks) -> None
# Bricks are expected to have: course, index, x_left, x_right
# Stations are expected to have: x_left, y_lower, x_right, y_upper, center_mm
# -----------------------------------------------------------------------------
from planner import WallPlanner  # type: ignore

try:
    from planner import COURSE_H, WALL_W, WALL_H  # type: ignore
except Exception:
    COURSE_H = 62.5
    WALL_W = 2300.0
    WALL_H = 2000.0


@dataclass(frozen=True)
class UiBrick:
    id: str
    course: int
    index: int
    x_left: float
    x_right: float
    y_bottom: float
    y_top: float
    stride_id: int


@dataclass(frozen=True)
class UiStride:
    stride_id: int
    x_left: float
    y_lower: float
    x_right: float
    y_upper: float
    center_x: float
    center_y: float
    brick_ids: list[str]


def _brick_id(brick) -> str:
    return f"{brick.course}:{brick.index}"


def compute_stride_plan() -> tuple[dict[str, Any], list[UiBrick], list[UiStride], list[str]]:
    """
    Run your planner once and record:
      - brick geometry (for drawing)
      - stride windows (station envelopes)
      - brick build order (one brick per ENTER), grouped by stride
    """
    planner = WallPlanner()

    # Build geometry table (design)
    brick_geom: dict[str, UiBrick] = {}
    all_bricks = [b for row in planner.brick_grid for b in row]
    for b in all_bricks:
        bid = _brick_id(b)
        y0 = b.course * float(COURSE_H)
        y1 = y0 + float(COURSE_H)
        brick_geom[bid] = UiBrick(
            id=bid,
            course=b.course,
            index=b.index,
            x_left=float(b.x_left),
            x_right=float(b.x_right),
            y_bottom=y0,
            y_top=y1,
            stride_id=-1,  # filled when assigned
        )

    strides: list[UiStride] = []
    build_order: list[str] = []

    stride_id = 0
    while not planner.wall_complete():
        station, simulated = planner.choose_next_station()
        if station is None or not simulated:
            raise RuntimeError("Planner produced no-progress station. Cannot visualize.")

        # Deterministic within-stride order: bottom->top, left->right
        stride_bricks = sorted(simulated, key=lambda br: (br.course, br.x_left, br.index))
        stride_ids = [_brick_id(br) for br in stride_bricks]

        # Assign stride_id to bricks for coloring
        for bid in stride_ids:
            b = brick_geom[bid]
            brick_geom[bid] = UiBrick(**{**b.__dict__, "stride_id": stride_id})

        strides.append(
            UiStride(
                stride_id=stride_id,
                x_left=float(station.x_left),
                y_lower=float(station.y_lower),
                x_right=float(station.x_right),
                y_upper=float(station.y_upper),
                center_x=float(station.center_mm[0]),
                center_y=float(station.center_mm[1]),
                brick_ids=stride_ids,
            )
        )

        build_order.extend(stride_ids)

        # Advance planner state using your existing method
        planner.lay_bricks(stride_bricks)
        stride_id += 1

    meta = {
        "wall": {"width_mm": float(WALL_W), "height_mm": float(WALL_H)},
        "course_h_mm": float(COURSE_H),
        "total_bricks": len(build_order),
        "total_strides": len(strides),
    }

    return meta, list(brick_geom.values()), strides, build_order


app = Flask(__name__)

# Precompute plan once at startup (fast + stable)
META, UI_BRICKS, UI_STRIDES, BUILD_ORDER = compute_stride_plan()

# In-memory state: how many bricks have been "built" so far
BUILT_INDEX = 0


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/plan")
def api_plan():
    return jsonify(
        {
            "meta": META,
            "bricks": [b.__dict__ for b in UI_BRICKS],
            "strides": [s.__dict__ for s in UI_STRIDES],
            "build_order": BUILD_ORDER,
        }
    )


@app.get("/api/state")
def api_state():
    built_ids = BUILD_ORDER[:BUILT_INDEX]
    return jsonify(
        {
            "built_index": BUILT_INDEX,
            "built_count": len(built_ids),
            "total_bricks": len(BUILD_ORDER),
            "built_ids": built_ids,
            "done": BUILT_INDEX >= len(BUILD_ORDER),
        }
    )


@app.post("/api/step")
def api_step():
    global BUILT_INDEX
    if BUILT_INDEX < len(BUILD_ORDER):
        BUILT_INDEX += 1
    return api_state()


@app.post("/api/reset")
def api_reset():
    global BUILT_INDEX
    BUILT_INDEX = 0
    return api_state()


if __name__ == "__main__":
    # Use: python app.py
    app.run(debug=True, port=5000)