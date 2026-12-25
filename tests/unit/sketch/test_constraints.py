"""nx_create_sketch_constraints and nx_create_sketch_dimensions on the fake kit."""

import pytest

from tests.kit import NXException, run
from tests.unit.sketch.fakes import CT, Constraint, sketch_nx


def _constrain(nx, sk, *items):
    return run(nx, "nx_create_sketch_constraints", sketch=sk.ref, constraints=list(items))


def _dimension(nx, sk, *items):
    return run(nx, "nx_create_sketch_dimensions", sketch=sk.ref, dimensions=list(items))


def test_horizontal_is_solved_by_a_drag_and_checked():
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    line = nx.line(sk, (0, 30, 0), (10, 32, 0))
    ok = _constrain(nx, sk, {"type": "horizontal", "curves": [nx.cref(line)]})
    assert ok.ok, ok
    row = ok.data["constraints"][0]
    assert row["type"] == "horizontal" and row["residual"] == 0 and row["drag_status"] == "Updated"
    assert line.StartPoint.Y == 32 and len(row["constraints"]) == 1
    assert nx.last("DragGeometryBuilder").destroyed and ok.data["status"]["state"]


def test_constraints_the_drawing_already_meets_take_no_drag():
    """A profile drawn square: horizontal, vertical and point-on-curve items are created
    without a drag each (live: the drag and two updates were most of 0.7-0.9 s per item)."""
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    a = nx.line(sk, (0, 0, 0), (10, 0, 0))
    b = nx.line(sk, (10, 0, 0), (10, 20, 0))
    c = nx.line(sk, (0, 20, 0), (0, 0, 0))
    ok = _constrain(
        nx,
        sk,
        {"type": "horizontal", "curves": [nx.cref(a)]},
        {"type": "vertical", "curves": [nx.cref(b)]},
        {"type": "point_on_curve", "points": [{"curve": nx.cref(c), "point": "end"}],
         "curves": [nx.cref(a)]},
    )  # fmt: skip
    assert ok.ok, ok
    assert [len(r["constraints"]) for r in ok.data["constraints"]] == [1, 1, 1]
    assert all(r["residual"] == 0 for r in ok.data["constraints"])
    assert not [b for b in nx.builders if b.kind == "DragGeometryBuilder"]


def test_unsolved_constraint_rolls_back_as_solver_failed():
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    line = nx.line(sk, (0, 0, 0), (10, 2, 0))
    sk.solve = lambda: None  # the drag did not satisfy it
    nx.drag_status = 5
    bad = _constrain(nx, sk, {"type": "vertical", "curves": [nx.cref(line)]})
    assert bad.error["category"] == "solver_failed" and bad.error["field"] == "/constraints/0"
    assert bad.mutation_outcome == "rolled_back" and sk.constraints == []


def test_a_drag_without_a_solver_status_is_checked_on_the_geometry():
    """NX 2306 has the drag builder but no GetSolverStatus: the residual still decides."""
    nx = sketch_nx()
    nx.lacks("DragGeometryBuilder", "GetSolverStatus")
    sk = nx.sketch(active=True)
    line = nx.line(sk, (0, 30, 0), (10, 32, 0))
    ok = _constrain(nx, sk, {"type": "horizontal", "curves": [nx.cref(line)]})
    assert ok.ok, ok
    row = ok.data["constraints"][0]
    assert row["residual"] == 0 and row["drag_status"] == "NotReported"

    other = nx.line(sk, (0, 0, 0), (10, 2, 0))
    count = len(sk.constraints)
    sk.solve = lambda: None  # the drag did not satisfy it
    bad = _constrain(nx, sk, {"type": "vertical", "curves": [nx.cref(other)]})
    assert bad.error["category"] == "solver_failed" and bad.error["field"] == "/constraints/0"
    assert bad.mutation_outcome == "rolled_back" and len(sk.constraints) == count


def _coincident(nx, a, wa, b, wb):
    return {"type": "coincident", "points": [
        {"curve": nx.cref(a), "point": wa}, {"curve": nx.cref(b), "point": wb}]}  # fmt: skip


def _corner(nx):
    """Two lines whose ends touch, on an NX whose Make Coincident then makes nothing."""
    nx.on_commit("SketchMakeCoincidentBuilder", lambda b: None)
    sk = nx.sketch(active=True)
    return sk, nx.line(sk, (0, 0, 0), (40, 0, 0)), nx.line(sk, (40, 0, 0), (40, 20, 0))


def test_touching_ends_get_the_coincident_constraint_nx_2306_leaves_out():
    nx = sketch_nx()
    sk, a, b = _corner(nx)
    ok = _constrain(nx, sk, _coincident(nx, a, "end", b, "start"))
    assert ok.ok, ok
    row = ok.data["constraints"][0]
    assert len(row["constraints"]) == 1 and "already_existed" not in row
    assert [c.ConstraintType for c in sk.constraints] == [CT.Coincident]


def test_newer_nx_keeps_its_own_answer_for_touching_ends():
    nx = sketch_nx()
    nx.nx.SketchDragGeometryBuilder.GetSolverStatus = lambda self: 4
    sk, a, b = _corner(nx)
    ok = _constrain(nx, sk, _coincident(nx, a, "end", b, "start"))
    assert ok.ok and ok.data["constraints"][0]["already_existed"] is True, ok
    assert sk.constraints == []


def test_ends_joined_through_another_curve_get_no_redundant_constraint():
    nx = sketch_nx()
    sk, a, b = _corner(nx)
    c = nx.line(sk, (40, 0, 0), (60, 30, 0))
    ok = _constrain(
        nx,
        sk,
        _coincident(nx, a, "end", b, "start"),
        _coincident(nx, b, "start", c, "start"),
        _coincident(nx, a, "end", c, "start"),
    )
    assert ok.ok, ok
    assert len(sk.constraints) == 2 and ok.data["constraints"][2]["already_existed"] is True


def test_a_coincident_constraint_that_overconstrains_is_dropped_again():
    nx = sketch_nx()
    sk, a, b = _corner(nx)
    make = sk.CreateCoincidentConstraint

    def refused(*args):
        made = make(*args)
        sk.over = True
        return made

    delete = sk.DeleteObjects

    def relieve(objs):
        sk.over = False
        return delete(objs)

    sk.CreateCoincidentConstraint, sk.DeleteObjects = refused, relieve
    ok = _constrain(nx, sk, _coincident(nx, a, "end", b, "start"))
    assert ok.ok and ok.data["constraints"][0]["already_existed"] is True, ok
    assert sk.constraints == []


def test_a_dimension_takes_a_russian_name():
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    line = nx.line(sk, (0, 0, 0), (40, 0, 0))
    ok = _dimension(
        nx, sk, {"kind": "length", "first": nx.cref(line), "value": 50, "name": "Длина_плиты"}
    )
    assert ok.ok, ok
    assert ok.data["dimensions"][0]["expression"]["name"] == "Длина_плиты"
    bad = _dimension(
        nx, sk, {"kind": "length", "first": nx.cref(line), "value": 50, "name": "Длина плиты"}
    )
    assert bad.error["category"] == "invalid_argument"
    assert "letters, digits" in bad.error["message"] and "А-Я" not in bad.error["message"]


def test_relations_move_the_second_curve():
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    a = nx.line(sk, (0, 5, 0), (10, 5, 0))
    b = nx.line(sk, (0, 10, 0), (10, 12, 0))
    c = nx.line(sk, (20, 0, 0), (26, 0, 0))
    r1, r2 = nx.arc(sk, (40, 0, 0), 3, 0, 360), nx.arc(sk, (50, 0, 0), 2, 0, 360)
    d = nx.line(sk, (12, 7, 0), (15, 9, 0))
    ok = _constrain(
        nx,
        sk,
        {"type": "parallel", "curves": [nx.cref(a), nx.cref(b)]},
        {"type": "equal_length", "curves": [nx.cref(a), nx.cref(c)]},
        {"type": "equal_radius", "curves": [nx.cref(r1), nx.cref(r2)]},
        {"type": "concentric", "curves": [nx.cref(r1), nx.cref(r2)]},
        {"type": "coincident", "points": [
            {"curve": nx.cref(a), "point": "end"}, {"curve": nx.cref(d), "point": "start"}]},
    )  # fmt: skip
    assert ok.ok, ok
    assert pytest.approx(10) == b.EndPoint.Y and c.GetLength() == pytest.approx(10)
    assert r2.Radius == 3 and (r2.CenterPoint.X, r2.CenterPoint.Y) == (40, 0)
    assert (d.StartPoint.X, d.StartPoint.Y) == (10, 5)
    assert [r["type"] for r in ok.data["constraints"]] == [
        "parallel", "equal_length", "equal_radius", "concentric", "coincident",
    ]  # fmt: skip


def test_tangent_line_and_circle():
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    line = nx.line(sk, (-10, 0, 0), (10, 0, 0))
    circle = nx.arc(sk, (0, 3, 0), 2, 0, 360)
    ok = _constrain(nx, sk, {"type": "tangent", "curves": [nx.cref(line), nx.cref(circle)]})
    assert ok.ok, ok
    assert pytest.approx(2) == circle.CenterPoint.Y


def test_fixed_curve_uses_fully_fixed_and_point_fix_uses_the_vertex():
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    line = nx.line(sk, (0, 0, 0), (10, 0, 0))
    other = nx.line(sk, (0, 5, 0), (10, 5, 0))
    ok = _constrain(
        nx,
        sk,
        {"type": "fixed", "curves": [nx.cref(line)]},
        {"type": "fixed", "points": [{"curve": nx.cref(other), "point": "start"}]},
    )
    assert ok.ok, ok
    assert len(ok.data["constraints"][0]["constraints"]) == 2  # curve and its points
    fixed = [c for c in sk.constraints if c.ConstraintType == CT.Fixed]
    assert fixed[-1].geometry == [(other, "StartVertex")]
    both = _constrain(
        nx,
        sk,
        {"type": "fixed", "curves": [nx.cref(line)], "points": [
            {"curve": nx.cref(line), "point": "end"}]},
    )  # fmt: skip
    assert both.error["field"] == "/constraints/0/curves"


def test_fixed_line_does_not_move_when_dimensioned():
    """The reported bug: a fixed line still moved when a later dimension was added."""
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    line = nx.line(sk, (0, 0, 0), (10, 0, 0))
    ok = _constrain(nx, sk, {"type": "fixed", "curves": [nx.cref(line)]})
    assert ok.ok, ok
    bad = _dimension(nx, sk, {"kind": "length", "first": nx.cref(line), "value": 20})
    assert bad.error["category"] == "solver_failed", bad
    assert bad.mutation_outcome == "rolled_back"
    assert (line.EndPoint.X, line.EndPoint.Y) == (10, 0)


def test_a_plain_fixed_line_that_slides_is_caught_by_the_guard():
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    line = nx.line(sk, (0, 0, 0), (10, 0, 0))
    # A plain NX Fixed (e.g. made in NX), not the tool's CreateFullyFixedConstraints.
    sk.constraints.append(Constraint(CT.Fixed, [(line, "NotSet")], sk))
    bad = _dimension(nx, sk, {"kind": "length", "first": nx.cref(line), "value": 20})
    assert bad.error["code"] == "NX_CONSTRAINT_UNSATISFIED", bad
    assert bad.error["details"]["fixed_curves_moved"][0]["curve"] == nx.cref(line)


def test_midpoint_and_point_on_curve_are_dragged_into_place():
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    target = nx.line(sk, (0, 0, 0), (40, 0, 0))
    circle = nx.arc(sk, (5, 7, 0), 2, 0, 360)
    free = nx.line(sk, (30, 9, 0), (35, 12, 0))
    ok = _constrain(
        nx,
        sk,
        {"type": "midpoint", "points": [{"curve": nx.cref(circle), "point": "center"}],
         "curves": [nx.cref(target)]},
        {"type": "point_on_curve", "points": [{"curve": nx.cref(free), "point": "start"}],
         "curves": [nx.cref(target)]},
    )  # fmt: skip
    assert ok.ok, ok
    assert (circle.CenterPoint.X, circle.CenterPoint.Y) == (20, 0)
    assert pytest.approx(0) == free.StartPoint.Y
    kinds = [c.ConstraintType for c in sk.constraints]
    assert kinds.count(CT.Midpoint) == 1 and kinds.count(CT.PointOnCurve) == 2


def test_constraint_argument_rules():
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    line = nx.line(sk, (0, 0, 0), (10, 0, 0))
    arc = nx.arc(sk, (0, 0, 0), 5, 0, 360)
    cases = [
        ({"type": "parallel", "curves": [nx.cref(line)]}, "/constraints/0/curves"),
        ({"type": "horizontal", "curves": [nx.cref(arc)]}, "/constraints/0/curves/0"),
        ({"type": "equal_radius", "curves": [nx.cref(line), nx.cref(arc)]},
         "/constraints/0/curves/0"),
        ({"type": "coincident", "points": [{"curve": nx.cref(arc), "point": "start"},
                                           {"curve": nx.cref(line), "point": "end"}]},
         "/constraints/0/points/0/point"),
        ({"type": "tangent", "curves": [nx.cref(line), nx.cref(line)]}, "/constraints/0/curves"),
        ({"type": "symmetric", "curves": [nx.cref(line), nx.cref(line)]},
         "/constraints/0/centerline"),
    ]  # fmt: skip
    for item, field in cases:
        bad = _constrain(nx, sk, item)
        assert bad.error["field"] == field, (item, bad.error)
        assert bad.mutation_outcome in ("not_started", "rolled_back")
    assert sk.constraints == []


def test_native_duplicate_relation_is_solver_failed():
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    line = nx.line(sk, (0, 0, 0), (10, 0, 0))
    sk.refuse = NXException(910023, "Persistent relation already exists")
    bad = _constrain(nx, sk, {"type": "horizontal", "curves": [nx.cref(line)]})
    assert bad.error["code"] == "NX_SKETCH_OVERCONSTRAINED" and bad.error["nx_code"] == 910023


def test_dimensions_of_one_call_solve_the_sketch_once():
    """One LocalUpdate and Update per call, not per dimension (0.1 s each, live NX 2512)."""
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    lines = [nx.line(sk, (0, y, 0), (10, y, 0)) for y in (0, 20, 40)]
    sk.updates.clear()
    ok = _dimension(
        nx, sk, *({"kind": "length", "first": nx.cref(c), "value": 30 + i} for i, c in enumerate(lines))
    )  # fmt: skip
    assert ok.ok, ok
    assert [r["measured"] for r in ok.data["dimensions"]] == [30, 31, 32]
    assert sk.updates.count("LocalUpdate") == 1, sk.updates


def test_a_refused_relation_names_what_already_holds_the_curve():
    """Live NX 2512: horizontal on a vertical line is refused at once; the message names
    the vertical constraint that is in the way."""
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    line = nx.line(sk, (0, 0, 0), (0, 10, 0))
    assert _constrain(nx, sk, {"type": "vertical", "curves": [nx.cref(line)]}).ok
    sk.refuse = NXException(1, "Unable to create the constraint")
    bad = _constrain(nx, sk, {"type": "horizontal", "curves": [nx.cref(line)]})
    assert bad.error["code"] == "NX_SKETCH_OVERCONSTRAINED", bad.error
    assert "vertical" in bad.error["message"], bad.error


def test_a_dimension_nx_cannot_build_is_solver_failed():
    """Live NX 2512: a second length on a dimensioned line fails NX's build; that is a
    conflict with the sketch (solver_failed), not a geometry failure."""
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    line = nx.line(sk, (0, 0, 0), (10, 0, 0))
    sk.refuse = NXException(1, "Unable to build the dimension")
    bad = _dimension(nx, sk, {"kind": "length", "first": nx.cref(line), "value": 30})
    assert bad.error["code"] == "NX_SKETCH_OVERCONSTRAINED", bad.error
    assert bad.error["category"] == "solver_failed" and bad.error["nx_code"] == 1
    assert bad.mutation_outcome == "rolled_back"


def test_dimensions_drive_and_return_expressions():
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    line = nx.line(sk, (0, 0, 0), (10, 0, 0))
    arc = nx.arc(sk, (30, 0, 0), 5, 0, 360)
    ok = _dimension(
        nx,
        sk,
        {"kind": "length", "first": nx.cref(line), "value": 40},
        {"kind": "radius", "first": nx.cref(arc), "value": 8},
        {"kind": "diameter", "first": nx.cref(arc), "reference": True},
    )
    assert ok.ok, ok
    rows = ok.data["dimensions"]
    assert rows[0]["value_before"] == 10 and rows[0]["measured"] == pytest.approx(40)
    assert rows[0]["expression"]["value"] == 40 and rows[0]["expression"]["name"].startswith("p")
    assert rows[1]["measured"] == 8 and pytest.approx(40) == line.EndPoint.X
    assert rows[2]["reference"] is True and rows[2]["measured"] == 16
    assert "expression" not in rows[2]  # NX 2406: reference dimensions have no expression
    assert "LocalUpdate" in sk.updates  # the active sketch is solved now (NX 2406)


def test_point_dimensions_measure_and_keep_without_a_value():
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    a = nx.line(sk, (0, 0, 0), (10, 0, 0))
    b = nx.line(sk, (25, 5, 0), (30, 5, 0))
    ok = _dimension(
        nx,
        sk,
        {"kind": "horizontal", "first": {"curve": nx.cref(a), "point": "end"},
         "second": {"curve": nx.cref(b), "point": "start"}},
        {"kind": "perpendicular_distance", "first": nx.cref(a),
         "second": {"curve": nx.cref(b), "point": "start"}, "value": 12},
    )  # fmt: skip
    assert ok.ok, ok
    assert ok.data["dimensions"][0]["measured"] == 15
    assert ok.data["dimensions"][1]["measured"] == pytest.approx(12)


@pytest.mark.parametrize(
    ("item", "field"),
    [
        ({"kind": "angle", "first": "LINE", "second": "OTHER", "value": 180},
         "/dimensions/0/value"),
        ({"kind": "length", "first": "LINE", "value": 0}, "/dimensions/0/value"),
        ({"kind": "radius", "first": "LINE", "value": 3}, "/dimensions/0/first"),
        ({"kind": "distance", "first": "LINE"}, "/dimensions/0/first"),
        ({"kind": "length", "first": "LINE", "second": "LINE"}, "/dimensions/0/second"),
        ({"kind": "parallel_distance", "first": "LINE", "second": "OTHER"},
         "/dimensions/0/second"),
        ({"kind": "length", "first": "LINE", "value": 25, "reference": True},
         "/dimensions/0/value"),
    ],
)  # fmt: skip
def test_dimension_argument_rules(item, field):
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    line = nx.line(sk, (0, 0, 0), (10, 0, 0))
    other = nx.line(sk, (0, 5, 0), (10, 9, 0))
    names = {"LINE": nx.cref(line), "OTHER": nx.cref(other)}
    item = {k: names.get(v, v) if isinstance(v, str) else v for k, v in item.items()}
    bad = _dimension(nx, sk, item)
    assert bad.error["field"] == field, bad.error
    assert sk.constraints == []


def test_unreachable_value_rolls_back():
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    line = nx.line(sk, (0, 0, 0), (10, 0, 0))
    sk.over = True  # NX cannot reach any value: OverConstrained, geometry kept
    bad = _dimension(nx, sk, {"kind": "length", "first": nx.cref(line), "value": 25})
    assert bad.error["category"] == "solver_failed" and bad.mutation_outcome == "rolled_back"


# ---- natural arguments and clearer errors ------------------------------------------


def test_constraint_types_take_natural_spellings_and_aliases():
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    line = nx.line(sk, (0, 30, 0), (10, 32, 0))
    r1, r2 = nx.arc(sk, (40, 0, 0), 3, 0, 360), nx.arc(sk, (50, 0, 0), 2, 0, 360)
    other = nx.line(sk, (0, 0, 0), (10, 0, 0))
    ok = _constrain(
        nx,
        sk,
        {"type": "Horizontal", "curves": [nx.cref(line)]},
        {"type": "Equal Radius", "curves": [nx.cref(r1), nx.cref(r2)]},
        {"type": "fix", "curves": [nx.cref(other)]},
    )
    assert ok.ok, ok
    assert [r["type"] for r in ok.data["constraints"]] == ["horizontal", "equal_radius", "fixed"]


def test_unknown_type_and_wrong_fields_say_what_to_send():
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    a, b = nx.line(sk, (0, 0, 0), (0, 10, 0)), nx.line(sk, (5, 0, 0), (5, 10, 0))
    axis = nx.line(sk, (2, 0, 0), (2, 10, 0))
    typo = _constrain(nx, sk, {"type": "paralel", "curves": [nx.cref(a), nx.cref(b)]})
    assert typo.error["field"] == "/constraints/0/type", typo
    assert "'parallel'" in typo.error["message"] and "point_on_curve" in typo.error["hint"]
    points = [{"curve": nx.cref(a), "point": "start"}, {"curve": nx.cref(b), "point": "start"}]
    wrong = _constrain(nx, sk, {"type": "symmetric", "points": points, "centerline": nx.cref(axis)})
    assert wrong.error["field"] == "/constraints/0/points", wrong
    assert wrong.error["hint"].startswith("symmetric takes curves, centerline (required)")
    one = _constrain(nx, sk, {"type": "equal_radius", "curves": [nx.cref(a)]})
    assert "equal_radius takes curves (required)" in one.error["hint"], one
    mid = _constrain(
        nx, sk, {"type": "midpoint", "points": [{"curve": nx.cref(a), "point": "mid"}],
                 "curves": [nx.cref(b)]},
    )  # fmt: skip
    assert mid.error["field"] == "/constraints/0/points/0/point", mid
    assert "'center'" in mid.error["message"] and "'mid'" not in mid.error["message"]


def test_a_constraint_nx_does_not_create_names_the_one_in_the_way():
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    line = nx.line(sk, (0, 0, 0), (0, 10, 0))
    held = Constraint(CT.Vertical, [(line, "NotSet")], sk)
    sk.constraints.append(held)
    sk.CreateHorizontalConstraint = lambda g: None  # NX makes nothing
    bad = _constrain(nx, sk, {"type": "horizontal", "curves": [nx.cref(line)]})
    assert bad.error["category"] == "solver_failed" and bad.mutation_outcome == "rolled_back"
    held_ref = nx.ref_of(held, "sketch_constraint")
    assert "constrained vertical" in bad.error["message"], bad
    assert held_ref in bad.error["message"] and "delete" in bad.error["hint"]
    assert bad.error["details"]["existing"][0]["type"] == "vertical"
    existing = Constraint(CT.Horizontal, [(line, "NotSet")], sk)
    sk.constraints[:] = [existing]
    again = _constrain(nx, sk, {"type": "horizontal", "curves": [nx.cref(line)]})
    assert again.ok and again.data["constraints"][0]["already_existed"] is True, again
    assert again.data["constraints"][0]["constraints"][0]["id"] == nx.ref_of(
        existing, "sketch_constraint"
    )
    assert sk.constraints == [existing]


def test_a_fixed_point_holds_only_that_point():
    """The tester's case: a point fix made the whole line immovable for a later dimension."""
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    line = nx.line(sk, (0, 0, 0), (10, 0, 0))
    ok = _constrain(
        nx, sk, {"type": "fixed", "points": [{"curve": nx.cref(line), "point": "start"}]}
    )
    assert ok.ok, ok
    sized = _dimension(nx, sk, {"kind": "length", "first": nx.cref(line), "value": 25})
    assert sized.ok, sized
    assert line.StartPoint.X == 0 and pytest.approx(25) == line.EndPoint.X


def test_a_moved_fixed_point_names_the_item_and_the_fixed_constraint():
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    line = nx.line(sk, (0, 0, 0), (10, 0, 0))
    ok = _constrain(nx, sk, {"type": "fixed", "points": [{"curve": nx.cref(line), "point": "end"}]})
    assert ok.ok, ok
    bad = _dimension(
        nx, sk, {"kind": "radius", "first": nx.cref(nx.arc(sk, (30, 0, 0), 2, 0, 360))},
        {"kind": "length", "first": nx.cref(line), "value": 25},
    )  # fmt: skip
    assert (
        bad.error["code"] == "NX_CONSTRAINT_UNSATISFIED" and bad.error["field"] == "/dimensions/1"
    )
    moved = bad.error["details"]["fixed_curves_moved"][0]
    assert moved["fixed"] == ["end"] and moved["fixed_by"] == [
        ok.data["constraints"][0]["constraints"][0]["id"]
    ]
    assert "(end)" in bad.error["message"] and "delete" in bad.error["hint"]


def test_dimension_kinds_and_values_take_natural_spellings_and_units():
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    line = nx.line(sk, (0, 0, 0), (10, 0, 0))
    arc = nx.arc(sk, (30, 0, 0), 5, 0, 360)
    ok = _dimension(
        nx,
        sk,
        {"kind": "Length", "first": nx.cref(line), "value": "1 in"},
        {"kind": "diametral", "first": nx.cref(arc), "value": "16 mm"},
        {"kind": "radial", "first": nx.cref(arc), "reference": True},
    )
    assert ok.ok, ok
    assert [r["kind"] for r in ok.data["dimensions"]] == ["length", "diameter", "radius"]
    assert ok.data["dimensions"][0]["measured"] == pytest.approx(25.4)
    assert arc.Radius == pytest.approx(8)
    bad = _dimension(nx, sk, {"kind": "length", "first": nx.cref(line), "value": "40 furlongs"})
    assert bad.error["field"] == "/dimensions/0/value" and "'40 mm'" in bad.error["message"], bad


def test_distance_from_a_point_to_a_line_is_a_perpendicular_distance():
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    a = nx.line(sk, (0, 0, 0), (10, 0, 0))
    b = nx.line(sk, (25, 5, 0), (30, 5, 0))
    ok = _dimension(
        nx, sk, {"kind": "distance", "first": {"curve": nx.cref(b), "point": "start"},
                 "second": nx.cref(a), "value": 12},
    )  # fmt: skip
    assert ok.ok, ok
    assert ok.data["dimensions"][0]["kind"] == "perpendicular_distance"
    assert ok.data["dimensions"][0]["measured"] == pytest.approx(12)
    two = _dimension(nx, sk, {"kind": "distance", "first": nx.cref(a), "second": nx.cref(b)})
    assert two.error["field"] == "/dimensions/0/first", two
    assert "{curve, point}" in two.error["message"] and "parallel_distance" in two.error["hint"]


def test_point_constraints_echo_where_the_named_points_ended():
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    line = nx.line(sk, (80, -40, 0), (80, -21, 0))
    target = nx.line(sk, (60, -20, 0), (100, -20, 0))
    ok = _constrain(nx, sk, {"type": "point_on_curve", "curves": [nx.cref(target)],
                             "points": [{"curve": nx.cref(line), "point": "end"}]})  # fmt: skip
    assert ok.ok, ok
    assert ok.data["constraints"][0]["at"] == [pytest.approx([80, -20])]
    assert sk.constraints[0].geometry[0] == (line, "EndVertex")


def test_a_formula_may_name_a_dimension_made_earlier_in_the_call():
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    a = nx.arc(sk, (0, 0, 0), 5, 0, 360)
    b = nx.arc(sk, (40, 0, 0), 5, 0, 360)
    ok = _dimension(nx, sk, {"kind": "diameter", "first": nx.cref(a), "value": 20, "name": "hole_d"},
                    {"kind": "radius", "first": nx.cref(b), "value": "hole_d"})  # fmt: skip
    assert ok.ok, ok
    assert a.Radius == pytest.approx(10) and b.Radius == pytest.approx(20)


def test_the_geometry_is_checked_before_the_value():
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    line = nx.line(sk, (0, 0, 0), (10, 0, 0))
    bad = _dimension(nx, sk, {"kind": "radius", "first": nx.cref(line), "value": -5})
    assert bad.error["code"] == "NX_WRONG_GEOMETRY", bad


def test_an_angle_far_from_the_drawn_one_is_refused_before_nx():
    """Live 2026-12-24: lines drawn at 45 deg, 135 asked; the shape flipped silently and
    the build failed two features later (180 s lost). Now the call refuses at once."""
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    a = nx.line(sk, (0, 0, 0), (10, 0, 0))
    b = nx.line(sk, (0, 0, 0), (10, 10, 0))
    bad = _dimension(nx, sk, {"kind": "angle", "first": nx.cref(a), "second": nx.cref(b),
                              "value": 135})  # fmt: skip
    assert bad.error["code"] == "NX_INVALID_ARGUMENT", bad.error
    assert bad.error["field"] == "/dimensions/0/value" and "ask for 45" in bad.error["hint"]
    assert bad.error["details"]["drawn"] == pytest.approx(45)
    assert bad.mutation_outcome in ("not_started", "rolled_back") and sk.constraints == []


def test_a_constraint_the_geometry_already_holds_is_a_note_not_a_rollback(monkeypatch):
    """Live: a tangent the slot's arcs held already ("NX created no tangent constraint")
    rolled a whole script back; an implied item is kept with a note, a contradiction fails."""
    from types import SimpleNamespace as NS

    from nx_mcp.core.errors import NXError
    from nx_mcp.domains.sketch import constraints as mod

    warned = []
    tx = NS(warn=lambda code, text: warned.append(text))
    objs = {"curves": [], "points": []}
    monkeypatch.setattr(mod, "_holds", lambda *a: True)
    assert mod._not_created(tx, None, "tangent", objs, "/constraints/3") is None
    assert warned and "no tangent constraint added" in warned[0] and "/constraints/3" in warned[0]
    monkeypatch.setattr(mod, "_holds", lambda *a: False)
    with pytest.raises(NXError) as error:
        mod._not_created(tx, None, "tangent", objs, "/constraints/3")
    assert error.value.code == "NX_CONSTRAINT_UNSATISFIED"


def test_a_free_curve_the_solve_moved_is_named_with_old_and_new_points():
    """Live: a line drawn parallel to one made horizontal moved too; the call stands and a
    note says where the unconstrained curve was and is now."""
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    held = nx.line(sk, (0, 30, 0), (10, 32, 0))
    free = nx.line(sk, (50, 30, 0), (60, 32, 0))
    from nx_mcp.domains.sketch import common
    from nx_mcp.domains.sketch import constraints as mod

    real = common.report_moved

    def moved_too(tx, sk_, before, named=()):
        free.StartPoint.Y = free.EndPoint.Y = 31.0  # what NX did live
        return real(tx, sk_, before, named)

    mod.common.report_moved = moved_too
    try:
        ok = _constrain(nx, sk, {"type": "horizontal", "curves": [nx.cref(held)]})
    finally:
        mod.common.report_moved = real
    assert ok.ok, ok
    assert nx.cref(free) in ok.data["moved"]
    (note,) = [
        w["message"] for w in ok.warnings if "has no constraint but NX moved it" in w["message"]
    ]
    assert "[[50.0, 30.0], [60.0, 32.0]]" in note and "[[50.0, 31.0], [60.0, 31.0]]" in note


def test_a_second_tangent_on_a_slot_end_is_refused_before_nx():
    """NX 2512 opened its blocking "Update Sketch" dialog for a second tangent on a slot
    end; the first tangent goes through."""
    nx = sketch_nx()
    sk = nx.sketch(active=True)
    ok = run(nx, "nx_create_sketch_curves", sketch=sk.ref,
             curves=[{"type": "slot", "center": [0, 0], "width": 30, "height": 10}])  # fmt: skip
    assert ok.ok, ok
    low, right, top, _left = (r["curve"]["id"] for r in ok.data["curves"])
    first = _constrain(nx, sk, {"type": "tangent", "curves": [low, right]})
    assert first.ok, first
    second = _constrain(nx, sk, {"type": "tangent", "curves": [top, right]})
    assert second.error["code"] == "NX_SKETCH_OVERCONSTRAINED", second
    assert second.mutation_outcome == "rolled_back" and "Update Sketch" in second.error["message"]
