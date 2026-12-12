"""Order planner steps by their dependencies."""

from heapq import heapify, heappop, heappush


class CycleError(ValueError):
    """Dependencies include a cycle, so a complete order is impossible."""


def topo_order(steps: list[dict]) -> list[str]:
    """Return step IDs, choosing the earliest input step among ready steps.

    Steps provide a unique `step_id` and a `depends_on` list. Unknown or
    duplicate IDs raise ValueError. A dependency cycle raises CycleError.
    """
    positions = {}
    for index, step in enumerate(steps):
        step_id = step["step_id"]
        if step_id in positions:
            raise ValueError(f"Duplicate step_id: {step_id!r}")
        positions[step_id] = index

    remaining = [len(step["depends_on"]) for step in steps]
    dependents: list[list[int]] = [[] for _ in steps]
    for index, step in enumerate(steps):
        for dependency in step["depends_on"]:
            if dependency not in positions:
                raise ValueError(
                    f"Step {step['step_id']!r} depends on unknown step {dependency!r}"
                )
            dependents[positions[dependency]].append(index)

    ready = [index for index, count in enumerate(remaining) if count == 0]
    heapify(ready)

    order = []
    while ready:
        index = heappop(ready)
        order.append(steps[index]["step_id"])
        for dependent in dependents[index]:
            remaining[dependent] -= 1
            if remaining[dependent] == 0:
                heappush(ready, dependent)

    if len(order) != len(steps):
        blocked = [step["step_id"] for step, count in zip(steps, remaining) if count]
        raise CycleError(f"Dependency cycle blocks steps: {', '.join(blocked)}")

    return order
