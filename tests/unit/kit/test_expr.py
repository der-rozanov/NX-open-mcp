from types import SimpleNamespace as NS

import pytest

from nx_mcp.core.errors import NXError
from nx_mcp.kit import expr
from tests.kit import NXException, fake_nx


def _code(call, *a, **k):
    with pytest.raises(NXError) as error:
        call(*a, **k)
    return error.value


def test_create_validates_and_maps_formula_errors():
    nx = fake_nx()
    exp = expr.create(nx.tx, "height", "10", "mm")
    assert exp.Name == "height" and exp.Units.Name == "MilliMeter"
    assert _code(expr.create, nx.tx, "height", "5").code == "NX_NAME_CONFLICT"
    assert _code(expr.create, nx.tx, "2bad", "5").field == "/name"
    assert _code(expr.create, nx.tx, "w", "5", "inch").field == "/units"
    assert _code(expr.create, nx.tx, "w", "").field == "/formula"
    err = _code(expr.create, nx.tx, "w", "invalid")
    assert err.code == "NX_INVALID_FORMULA" and err.nx_code == 1050017


def test_set_formula_value_units_and_dependents():
    nx = fake_nx()
    exp = nx.expression("p1", "10")
    assert expr.set_formula(nx.tx, exp, "20") is exp and exp.RightHandSide == "20"
    assert _code(expr.set_formula, nx.tx, exp, "invalid").code == "NX_INVALID_FORMULA"
    exp.IsRightHandSideLockedFromEdit = True
    assert _code(expr.set_formula, nx.tx, exp, "30").code == "NX_READ_ONLY"
    assert expr.value(nx.tx, exp) == 10.0
    assert expr.value(nx.tx, NS(Type="Integer", IntegerValue=3)) == 3
    assert expr.value(nx.tx, NS(Type="String")) is None
    assert expr.units(exp) == "unitless" and expr.units(NS(Units=NS(Abbreviation="mm"))) == "mm"
    assert expr.dependents(exp) == [] and expr.dependents(NS()) == []
    assert expr.find(nx.tx, "p1") is exp and expr.find(nx.tx, "P1") is None


def test_alias_matches_descriptions():
    start = NS(Name="p3", Description="Extrude(2) Start Limit")
    end = NS(Name="p4", Description="Extrude(2) End Limit")
    feature = NS(GetExpressions=lambda: [start, end])
    assert expr.alias(feature, "distance") is end
    assert expr.alias(feature, "start") is start
    err = _code(expr.alias, feature, "radius")
    assert err.code == "NX_NOT_FOUND" and [e["name"] for e in err.details["expressions"]] == [
        "p3",
        "p4",
    ]
    twin = NS(
        GetExpressions=lambda: [
            NS(Name="a", Description="Radius 1"),
            NS(Name="b", Description="Radius 2"),
        ]
    )
    assert _code(expr.alias, twin, "radius").code == "NX_AMBIGUOUS_REFERENCE"


def test_bind():
    nx = fake_nx()
    target, source = nx.expression("p9", "0"), nx.expression("width", "5")
    expr.bind(nx.tx, target, source)
    assert target.RightHandSide == "width"
    expr.bind(nx.tx, target, 2.5)
    assert target.RightHandSide == "2.5"

    def dimension_error(_exp, _formula):
        raise NXException(3270081, "Dimension error")

    nx.part.Expressions.EditExpression = dimension_error
    assert _code(expr.bind, nx.tx, target, source).code == "NX_INVALID_ARGUMENT"
    assert _code(expr.bind, nx.tx, target, True).code == "NX_INVALID_ARGUMENT"


def test_rhs_keeps_an_evaluated_formula_and_writes_numbers_exactly():
    from nx_mcp.core.types import CountFormula, Formula

    assert expr.rhs(Formula(5.0, "t/2")) == "t/2" and expr.rhs(2.5) == "2.5"
    assert expr.rhs(CountFormula(4, "n")) == "n" and expr.rhs(4, integer=True) == "4"
    target = NS(RightHandSide="")
    assert expr.drive(target, Formula(1.0, "a")) is target and target.RightHandSide == "a"
    kept = Formula(3.0, "b")
    assert expr.number(kept) is kept and type(expr.number(3)) is float


def test_evaluate_reads_names_and_needs_a_scratch_expression_for_formulas():
    from tests.kit.kernel import services

    nx = fake_nx()
    svc = services(nx)
    t = expr.create(nx.tx, "t", "2", "in")
    t.Value = 50.8  # NX's Value is in part units; GetValueUsingUnits in the expression's
    t.expression_value = 2.0
    assert expr.evaluate(svc, "t", "length", "mm") == pytest.approx(50.8)
    assert expr.evaluate(svc, "t", "length", "in") == pytest.approx(2.0)
    assert expr.evaluate(svc, "t*2", "length", "mm", scratch=True) == pytest.approx(101.6)
    assert [e.Name for e in nx.part.Expressions] == ["t"]  # the scratch expression is gone
    read_only = _code(expr.evaluate, svc, "t*2", "length", "mm", field="/tol")
    assert read_only.field == "/tol" and "expression name, not a formula" in read_only.message
    assert "no expression 'u'" in _code(expr.evaluate, svc, "u", "length", "mm").message
    assert "not an angle" in _code(expr.evaluate, svc, "t", "angle", "deg").message


def test_value_or_none_swallows_unreadable_expressions():
    nx = fake_nx()
    exp = NS(Type="Number", GetValueUsingUnits=lambda _option: 7)
    assert expr.value_or_none(nx.tx, exp) == 7.0
    assert expr.value_or_none(nx.tx, NS(Type="String")) is None

    def refuse(_option):
        raise NXException(1050017, "no value")

    assert expr.value_or_none(nx.tx, NS(Type="Number", GetValueUsingUnits=refuse)) is None


def test_units_are_the_short_names_the_tools_take():
    """NX 2406 abbreviates Degrees as a degree sign; tools say deg everywhere."""
    assert expr.units(NS(Units=NS(Name="Degrees", Abbreviation="°"))) == "deg"
    assert expr.units(NS(Units=NS(Name="Radian", Abbreviation="rad"))) == "rad"
    assert expr.units(NS(Units=NS(Name="Inch", Abbreviation="in"))) == "in"
    assert expr.units(NS(Units=NS(Name="Other", Abbreviation="°"))) == "deg"
    assert expr.units(NS(Units=NS(Name="Newton", Abbreviation="N"))) == "N"


def test_tube_diameter_aliases_match_only_a_tube():
    """NX 2406 describes a tube's outer diameter as Limit 1 and the inner as Limit 2 (live:
    OD 10, ID 4 -> p0 (Tube(2) Limit 1) = 10, p1 (Tube(2) Limit 2) = 4)."""
    outer = NS(Name="p0", Description="(Tube(2) Limit 1)")
    inner = NS(Name="p1", Description="(Tube(2) Limit 2)")
    tube = NS(GetExpressions=lambda: [outer, inner])
    assert expr.alias(tube, "outer_diameter") is outer
    assert expr.alias(tube, "inner_diameter") is inner
    other = NS(GetExpressions=lambda: [NS(Name="p5", Description="Revolve(3) Limit 1")])
    err = _code(expr.alias, other, "outer_diameter")
    assert err.code == "NX_NOT_FOUND" and err.details["expressions"][0]["name"] == "p5"
    assert {"outer_diameter", "inner_diameter", "distance"} <= set(expr.alias_names())


def test_helper_expressions_are_named_after_the_feature_and_parameter():
    assert expr.helper_name(NS(JournalIdentifier="OFFSET_SURFACE(3)"), "distance") == (
        "offset_surface3_distance"
    )
    assert expr.helper_name("Bridge(12)", "tangent magnitude 1") == "bridge12_tangent_magnitude1"
    assert expr.helper_name("3D", "law") == "x3d_law"
    nx = fake_nx()
    nx.expression("offset1_distance", "1")
    first, second, mine = (nx.expression(n, "2") for n in ("p7", "p8_x", "wall"))
    assert expr.label(nx.tx, first, "offset1_distance") == "offset1_distance_2"
    assert expr.label(nx.tx, second, "offset1_distance") == "offset1_distance_3"
    assert expr.label(nx.tx, mine, "offset1_distance") == "wall"  # named by someone: kept
    assert expr.label(nx.tx, nx.expression("p9", "3"), "bad name") == "p9"


def test_an_unknown_expression_name_suggests_the_closest_names():
    from tests.kit.kernel import services

    nx = fake_nx()
    svc = services(nx)
    expr.create(nx.tx, "Sheet_Metal_Thickness", "2", "mm")
    expr.create(nx.tx, "width", "40", "mm")
    error = _code(expr.evaluate, svc, "Sheet_Metal_Thicknes", "length", "mm", field="/t")
    assert error.hint.startswith("Did you mean Sheet_Metal_Thickness?"), error.hint
    assert error.details["closest"] == ["Sheet_Metal_Thickness"]
    plain = _code(expr.evaluate, svc, "zzz", "length", "mm")
    assert "Did you mean" not in plain.hint


def test_an_expression_name_may_be_russian():
    """Live NX 2306 creates, drives and resolves Cyrillic names like any other."""
    from nx_mcp.core.types import Formula, convert_quantity
    from tests.kit.kernel import services

    nx = fake_nx()
    svc = services(nx)
    e = expr.create(nx.tx, "Длина", "120", "mm")
    e.expression_value = 120.0
    assert expr.evaluate(svc, "Длина", "length", "mm") == pytest.approx(120.0)
    assert expr.NAME.fullmatch("Диаметр_отверстия_1") and expr.NAME.fullmatch("Приём")
    assert not expr.NAME.fullmatch("1Длина") and not expr.NAME.fullmatch("Длина плиты")
    half = convert_quantity("Длина/2", "length", "mm", evaluate=lambda *a, **k: 60.0)
    assert isinstance(half, Formula) and half.formula == "Длина/2"


def test_a_unit_is_known_by_its_journal_identifier_in_any_language():
    """Live, Russian NX 2306: Name and Abbreviation are translated, the identifier is not."""
    from types import SimpleNamespace as Unit

    for name, short, fixed, want in (
        ("Миллиметр", "мм", "MilliMeter", "mm"),
        ("Дюйм.", "дюймы", "Inch", "in"),
        ("Градусы", "°", "Degrees", "deg"),
        ("Радианы", "rad", "Radian", "rad"),
    ):
        unit = Unit(Name=name, Abbreviation=short, JournalIdentifier=fixed)
        assert expr.canonical_unit(unit) == fixed
        assert expr.units(Unit(Units=unit)) == want
    metre = Unit(Name="Метр", Abbreviation="м", JournalIdentifier="Meter")
    assert expr.unit_scale(Unit(Units=metre)) == ("length", 1000.0)
    newton = Unit(Name="Ньютон", Abbreviation="Н", JournalIdentifier="Newton")
    assert expr.canonical_unit(newton) == "Newton"


def test_localised_unit_names_are_the_same_units():
    """NX 2512 in German names units Millimeter and Grad: expressions in them bind."""
    from tests.kit.kernel import services

    assert expr.units(NS(Units=NS(Name="Millimeter", Abbreviation="mm"))) == "mm"
    assert expr.units(NS(Units=NS(Name="Grad", Abbreviation="°"))) == "deg"
    assert expr.unit_scale(NS(Units=NS(Name="Zoll", Abbreviation="in")))[0] == "length"
    assert expr.unit_scale(NS(Units=NS(Name="Unbekannt", Abbreviation="cm"))) == ("length", 10.0)
    assert expr.unit_scale(NS(Units=None)) == (None, None)
    assert expr.canonical_name("Millimeter") == "MilliMeter"
    assert expr.canonical_name("Newton") == "Newton"
    nx = fake_nx()
    svc = services(nx)
    h = expr.create(nx.tx, "h", "40", "mm")
    h.Units = NS(Name="Millimeter", Abbreviation="mm")
    h.expression_value = 40.0
    assert expr.evaluate(svc, "h", "length", "mm") == pytest.approx(40.0)
    a = expr.create(nx.tx, "a", "5", "deg")
    a.Units = NS(Name="Grad", Abbreviation="°")
    a.expression_value = 5.0
    assert expr.evaluate(svc, "a", "angle", "deg") == pytest.approx(5.0)


def test_alias_falls_back_to_the_position_in_another_language():
    """German NX: 'Extrudieren(2) Startgrenze' / 'Endgrenze'; FeatureType stays EXTRUDE."""
    start = NS(Name="p3", Description="Extrudieren(2) Startgrenze")
    end = NS(Name="p4", Description="Extrudieren(2) Endgrenze")
    feature = NS(FeatureType="EXTRUDE", GetExpressions=lambda: [start, end])
    assert expr.alias(feature, "distance") is end and expr.alias(feature, "end") is end
    assert expr.alias(feature, "start") is start
    assert _code(expr.alias, feature, "radius").code == "NX_NOT_FOUND"
    other = NS(FeatureType="SHELL", GetExpressions=lambda: [start])
    assert _code(expr.alias, other, "distance").code == "NX_NOT_FOUND"


def test_german_descriptions_match_the_english_aliases():
    """NX 2512 German: 'Quader(1) Länge (XC)', 'Schale(4) Stärke', 'Rohr(2) Grenze 1'."""
    length = NS(Name="p1", Description="Quader(1) Länge (XC)")
    width = NS(Name="p2", Description="Quader(1) Breite (YC)")
    height = NS(Name="p3", Description="Quader(1) Höhe (ZC)")
    block = NS(FeatureType="BLOCK", GetExpressions=lambda: [length, width, height])
    assert expr.description(length) == "Block(1) Length (XC)"
    assert expr.alias(block, "length") is length and expr.alias(block, "height") is height
    shell = NS(
        FeatureType="SHELL", GetExpressions=lambda: [NS(Name="p9", Description="Schale(4) Stärke")]
    )
    assert expr.alias(shell, "thickness").Name == "p9"
    outer = NS(Name="p5", Description="(Rohr(2) Grenze 1)")
    inner = NS(Name="p6", Description="(Rohr(2) Grenze 2)")
    tube = NS(FeatureType="TUBE", GetExpressions=lambda: [outer, inner])
    assert (
        expr.alias(tube, "outer_diameter") is outer and expr.alias(tube, "inner_diameter") is inner
    )
    # unknown German words: the position on a feature type NX never translates
    odd = NS(FeatureType="TUBE", GetExpressions=lambda: [NS(Name="a", Description="Rohrx(2) A"),
                                                       NS(Name="b", Description="Rohrx(2) B")])  # fmt: skip
    assert expr.alias(odd, "inner_diameter").Name == "b"


def test_german_threaded_hole_parameters_lock_like_english():
    from nx_mcp.kit import features

    major = NS(Description="(M6 x 1.0 Gewindebohrung(2) Hauptdurchmesser)")
    assert features.hole_parameter(major) == "major diameter"
