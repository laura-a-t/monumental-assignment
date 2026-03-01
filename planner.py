from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

# Wall
WALL_W: float = 2300.0
WALL_H: float = 2000.0

# Bricks
FULL_L: float = 210.0
HALF_L: float = 100.0
BRICK_H: float = 50.0

# Mortar joints
HEAD_JOINT: float = 10.0
BED_JOINT: float = 12.5
COURSE_H: float = BRICK_H + BED_JOINT

# Robot reach envelope (window size)
STRIDE_W: float = 800.0
STRIDE_H: float = 1300.0

# Numerical tolerance for float comparisons
EPS: float = 1e-9


@dataclass
class Brick:
    """A brick footprint in the wall grid."""
    course: int
    index: int
    x_left: float
    x_right: float
    laid: bool = False

    def __hash__(self) -> int:
        return hash((self.course, self.index))

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Brick) and (self.course, self.index) == (other.course, other.index)

    def overlaps(self, other: Brick) -> bool:
        """True if horizontal spans overlap (strict overlap, not just touching)."""
        return max(self.x_left, other.x_left) < min(self.x_right, other.x_right)

    def can_be_laid(self, simulated_laid: set[Brick], brick_grid: list[list[Brick]]) -> bool:
        """
        Support rule:
          - Course 0 bricks are always supported.
          - Otherwise, every brick in the course below that overlaps this brick
            must be laid already (global) or be in `simulated_laid`.
        """
        if self.course == 0:
            return True

        for lower in brick_grid[self.course - 1]:
            if self.overlaps(lower) and not (lower.laid or lower in simulated_laid):
                return False

        return True


@dataclass(frozen=True)
class Station:
    """Robot station reach window in wall coordinates (mm)."""
    x_left: float
    y_lower: float

    @property
    def x_right(self) -> float:
        return self.x_left + STRIDE_W

    @property
    def y_upper(self) -> float:
        return self.y_lower + STRIDE_H

    @property
    def center_mm(self) -> tuple[float, float]:
        return (self.x_left + STRIDE_W / 2, self.y_lower + STRIDE_H / 2)

    def contains_course(self, course: int) -> bool:
        """True if the full vertical band of a course is within this station window."""
        course_y_lower = course * COURSE_H
        course_y_upper = course_y_lower + COURSE_H
        return self.y_lower <= course_y_lower + EPS and course_y_upper <= self.y_upper + EPS

    def contains_brick(self, brick: Brick) -> bool:
        """True if the entire brick footprint is within this station window."""
        return (
            self.contains_course(brick.course)
            and self.x_left <= brick.x_left + EPS
            and brick.x_right <= self.x_right + EPS
        )


class WallPlanner:
    def __init__(self) -> None:
        self.no_courses = int(round(WALL_H / COURSE_H))

        self.brick_grid: list[list[Brick]] = self._build_brick_grid()
        self.bricks: list[Brick] = [b for row in self.brick_grid for b in row]

    def _build_brick_grid(self) -> list[list[Brick]]:
        grid: list[list[Brick]] = []

        for course in range(self.no_courses):
            row: list[Brick] = []
            index = 0

            x_left = 0.0
            if course % 2 == 1:
                x_right = x_left + FULL_L
            else:
                x_right = x_left + HALF_L

            while x_right <= WALL_W + EPS:
                row.append(Brick(course, index, x_left, x_right))
                index += 1

                x_left = x_right + HEAD_JOINT
                x_right = x_left + FULL_L
                if x_right > WALL_W + EPS:
                    x_right = x_left + HALF_L

            grid.append(row)

        return grid

    def wall_complete(self) -> bool:
        return all(brick.laid for brick in self.bricks)

    def lay_bricks(self, simulated_laid: Iterable[Brick]) -> None:
        for brick in simulated_laid:
            brick.laid = True

    def simulate_laying_bricks(self, station: Station) -> set[Brick]:
        """
        Return the set of bricks that can be laid *right now* from this station,
        using a single bottom-up pass (course 0 -> top).
        """
        simulated_laid: set[Brick] = set()

        for course in range(self.no_courses):
            if not station.contains_course(course):
                continue

            for brick in self.brick_grid[course]:
                if brick.laid or brick in simulated_laid:
                    continue
                if not station.contains_brick(brick):
                    continue
                if brick.can_be_laid(simulated_laid, self.brick_grid):
                    simulated_laid.add(brick)

        return simulated_laid

    def plan_robot_positions(self) -> list[dict]:
        plan: list[dict] = []

        while not self.wall_complete():
            station, simulated_laid_bricks = self.choose_next_station()
            if station is None:
                raise RuntimeError("No station can make progress; check geometry/coverage/support logic.")

            self.lay_bricks(simulated_laid_bricks)

            plan.append(
                {
                    "station_center_mm": station.center_mm,
                    "station_window_mm": (station.x_left, station.y_lower, station.x_right, station.y_upper),
                    "bricks_laid_here": len(simulated_laid_bricks),
                }
            )

        return plan

    def choose_next_station(self) -> tuple[Station | None, set[Brick]]:
        """
        Simple greedy station selection:
          1) Find the lowest course that still has unlaid bricks.
          2) In that course, find groups of consecutive unlaid bricks.
          3) From each group, take the longest consecutive sub-group that fits within STRIDE_W.
          4) Choose the longest such base; tie-break by top_gain on next course.
          5) Create a station centered on that base midpoint, clamped so base is fully inside.
        """
        base_course = self._lowest_incomplete_course()
        if base_course is None:
            return None, set()

        unlaid_groups = self._consecutive_unlaid_groups(self.brick_grid[base_course])
        if not unlaid_groups:
            return None, set()

        best_base: list[Brick] = []
        best_top_gain = -1

        for group in unlaid_groups:
            candidate = self._longest_subgroup_within_stride(group)
            if not candidate:
                continue

            if len(candidate) > len(best_base):
                best_base = candidate
                best_top_gain = self._top_gain_if_base_is_laid(candidate)
            elif len(candidate) == len(best_base):
                gain = self._top_gain_if_base_is_laid(candidate)
                if gain > best_top_gain:
                    best_base = candidate
                    best_top_gain = gain

        if not best_base:
            return None, set()

        station = self._station_centered_on_base(best_base)
        simulated_laid = self.simulate_laying_bricks(station)
        return station, simulated_laid

    def _lowest_incomplete_course(self) -> int | None:
        for course_index, row in enumerate(self.brick_grid):
            if any(not brick.laid for brick in row):
                return course_index
        return None

    def _consecutive_unlaid_groups(self, row: list[Brick]) -> list[list[Brick]]:
        groups: list[list[Brick]] = []
        current: list[Brick] = []

        for brick in row:
            if not brick.laid:
                current.append(brick)
            elif current:
                groups.append(current)
                current = []

        if current:
            groups.append(current)

        return groups

    def _longest_subgroup_within_stride(self, group: list[Brick]) -> list[Brick]:
        """
        Return the longest consecutive sub-group whose total span <= STRIDE_W.
        Simple two-pointer scan (still very small: ~11 bricks/course).
        """
        best_start = 0
        best_len = 0

        left = 0
        for right in range(len(group)):
            while left <= right and (group[right].x_right - group[left].x_left) > STRIDE_W + EPS:
                left += 1

            length = right - left + 1
            if length > best_len:
                best_len = length
                best_start = left

        return group[best_start : best_start + best_len]

    def _top_gain_if_base_is_laid(self, base: list[Brick]) -> int:
        if not base:
            return 0

        base_course = base[0].course
        next_course = base_course + 1
        if next_course >= len(self.brick_grid):
            return 0

        simulated = set(base)  # pretend base is laid
        return sum(
            1
            for upper in self.brick_grid[next_course]
            if (not upper.laid) and upper.can_be_laid(simulated, self.brick_grid)
        )

    def _station_centered_on_base(self, base: list[Brick]) -> Station:
        """
        Center the window on the base midpoint, but clamp so that:
          - the base is fully inside the station window
          - the station stays inside wall x/y bounds
        """
        base_course = base[0].course

        # y aligned to the base course bottom, clamped to wall bounds
        desired_y = base_course * COURSE_H
        y_lower = max(0.0, min(desired_y, WALL_H - STRIDE_H))

        base_left = base[0].x_left
        base_right = base[-1].x_right
        base_mid = (base_left + base_right) / 2.0

        desired_x = base_mid - STRIDE_W / 2.0

        # Clamp x so base is fully inside window
        min_x_for_base = base_right - STRIDE_W
        max_x_for_base = base_left
        x_left = max(min_x_for_base, min(desired_x, max_x_for_base))

        # Clamp to wall bounds
        x_left = max(0.0, min(x_left, WALL_W - STRIDE_W))

        return Station(x_left=x_left, y_lower=y_lower)
