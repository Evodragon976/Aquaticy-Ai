"""Sicherer Rechner fuer den Agenten.

Kleine lokale Modelle verrechnen sich zuverlaessig bei Preis-pro-Einheit,
Rabatten und Umrechnungen -- und aquaticys Kernversprechen ist, nicht zu
raten. Gerechnet wird deshalb hier, ueber einen AST mit strikter
Positivliste. Kein `eval`, keine Namen, keine Funktionsaufrufe.

Seit 20.2.4 mit Bruechen statt Gleitkomma: "0,3 - 0,1 - 0,2" ist 0 und nicht
-0,00000000000000003. Nur Wurzeln und krumme Exponenten bleiben Gleitkomma.
"""

from __future__ import annotations

import ast
import math
import operator
import re
import warnings
from collections.abc import Callable
from fractions import Fraction
from typing import Any

MAX_POWER = 1000
MAX_EXPRESSION_LENGTH = 300
#: So gross (in Bit) darf eine Potenz genau gerechnet werden, sonst Gleitkomma.
MAX_GENAU = 4096


_BINARY: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}
_UNARY: dict[type[ast.unaryop], Callable[[Any], Any]] = {
    ast.UAdd: operator.pos, ast.USub: operator.neg}


class CalcError(ValueError):
    """Der Ausdruck laesst sich nicht sicher auswerten."""


class ZuGross(CalcError):
    """Das Ergebnis waere zu gross -- Aquaticy Standard sagt das mit eigenen Worten."""


def normalize_numbers(expression: str) -> str:
    """Macht deutsche Zahlschreibweisen rechenbar.

    `1.099,99` -> `1099.99`; ein einzelnes `12,5` -> `12.5`. Punkte werden
    nur als Tausendertrenner entfernt, wenn auch ein Komma vorkommt --
    `12.5` allein bleibt englisch gelesen.

    20.2.5: Eindeutig sind auch mehrere Trenner (`1.234.567`, `1,234,567`), das Komma vor dem
    Punkt (`1,234.56`) und Leerzeichen zwischen Dreiergruppen (`1 000`) -- vorher ein Fehler.
    """
    expression = re.sub(r"(?<![\d.,])\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?!\d)",
                        lambda m: re.sub(r"\D", "", m.group(0)), expression)
    expression = re.sub(r"(?<![\d.,])\d{1,3}(?:\.\d{3}){2,}(?![\d.,])",
                        lambda m: m.group(0).replace(".", ""), expression)
    expression = re.sub(r"(?<![\d.,])\d{1,3}(?:(?:,\d{3})+\.\d+|(?:,\d{3}){2,})(?![\d.,])",
                        lambda m: m.group(0).replace(",", ""), expression)

    def _one(match: re.Match[str]) -> str:
        token = match.group(0)
        if "," in token:
            return token.replace(".", "").replace(",", ".")
        return token

    return re.sub(r"\d[\d.]*,\d+|\d[\d.,]*", _one, expression)


def _potenz(basis: Any, hoch: Any) -> Any:
    """Ganze Exponenten genau, solange das Ergebnis klein bleibt -- sonst Gleitkomma."""
    if isinstance(basis, int) and isinstance(hoch, int) and hoch >= 0:
        return basis**hoch
    if not isinstance(basis, float) and not isinstance(hoch, float):
        bruch, exponent = Fraction(basis), Fraction(hoch)
        stellen = max(bruch.numerator.bit_length(), bruch.denominator.bit_length())
        if exponent.denominator == 1 and stellen * abs(exponent) <= MAX_GENAU:
            return bruch**exponent
    return float(basis) ** float(hoch)


def _evaluate(node: ast.AST) -> Any:
    if isinstance(node, ast.Expression):
        return _evaluate(node.body)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            if isinstance(node.value, float) and (
                    node.value == 0 or 1e-30 < abs(node.value) < 1e30):
                return Fraction(repr(node.value))  # genau so, wie es da steht
            return node.value
        raise CalcError(f"Nur Zahlen sind erlaubt, nicht {node.value!r}.")
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return _UNARY[type(node.op)](_evaluate(node.operand))
    if isinstance(node, ast.BinOp) and (type(node.op) in _BINARY or isinstance(node.op, ast.Pow)):
        left, right = _evaluate(node.left), _evaluate(node.right)
        try:
            if isinstance(node.op, ast.Pow):
                # 16.4.5: Erlaubt bleibt alles wie bisher (Exponent bis 12, Basis bis 1000).
                # Dazu alles, dessen Ergebnis nicht groesser als 1000 ** 12 wird:
                # 1001 ** 2, 2 ** 13 und 1000000 ** 0.5 waren vorher "zu gross".
                bisher = abs(right) <= 12 and abs(left) <= MAX_POWER
                klein = abs(right) <= 10_000 and (left in (0, 1, -1) or abs(
                    right * math.log10(abs(left))) <= 12 * math.log10(MAX_POWER))
                if not (bisher or klein):
                    raise ZuGross("Exponent zu groß.")
                return _potenz(left, right)
            if isinstance(node.op, ast.Div) and isinstance(left, int) and isinstance(right, int):
                return Fraction(left, right)
            return _BINARY[type(node.op)](left, right)
        except ZeroDivisionError as exc:
            raise CalcError("Division durch null.") from exc
        except CalcError:
            raise
        except (OverflowError, TypeError, ValueError) as exc:
            raise CalcError("Der Ausdruck hat kein darstellbares reelles Ergebnis.") from exc
    raise CalcError(f"'{type(node).__name__}' ist in Ausdrücken nicht erlaubt.")


def calculate(expression: str) -> float:
    """Wertet einen arithmetischen Ausdruck aus.

    Erlaubt sind Zahlen, + - * / // % ** und Klammern -- sonst nichts.

    Raises:
        CalcError: Bei allem, was keine reine Arithmetik ist.
    """
    expression = (expression or "").strip()
    if not expression:
        raise CalcError("Leerer Ausdruck.")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise CalcError("Ausdruck zu lang.")
    expression = normalize_numbers(expression)
    try:
        # Ohne das schrieb Python bei Eingaben wie "1_0x" eine SyntaxWarning in die Konsole --
        # jede Nutzereingabe konnte so das Protokoll fuellen (16.4.5).
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise CalcError(f"Kein gueltiger Ausdruck: {exc.msg}.") from exc
    result = _evaluate(tree)
    if isinstance(result, Fraction):
        ganz = result.denominator == 1 and abs(result) < 2**53
        try:
            result = int(result) if ganz else float(result)
        except OverflowError as exc:
            raise CalcError("Ergebnis außerhalb des darstellbaren Bereichs.") from exc
    if isinstance(result, complex):
        raise CalcError(
            "Das Ergebnis ist keine reelle Zahl (z. B. Wurzel aus einer negativen Zahl).")
    if isinstance(result, float) and (math.isinf(result) or math.isnan(result)):
        raise CalcError("Ergebnis außerhalb des darstellbaren Bereichs.")
    return result


def calculate_pretty(expression: str) -> str:
    """Ergebnis als String, ganzzahlig ohne Nachkommastellen."""
    value = calculate(expression)
    # 19.0.1: nur bis 2**53 ganz ausschreiben -- darueber erfand int() Ziffern
    # (1000**12/1 -> 1000000000000000042420637374017961984 statt 1e+36).
    if isinstance(value, float) and value.is_integer() and abs(value) < 2 ** 53:
        return str(int(value))
    if isinstance(value, float):
        return repr(value)
    return str(value)
