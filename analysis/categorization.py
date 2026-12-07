"""Extensible letter-grade classifications for model assessments.

분석 모델의 평가 자료를 A~Z 등급으로 분류하는 확장 가능한 기반 클래스입니다.
"""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from inspect import isabstract
from math import isfinite


class Categorization(ABC):
    """Base contract shared by every model categorization.

    Subclasses implement ``classify`` and return one uppercase letter from A to Z.
    They receive assessment data plus optional keyword inputs for future rules that
    need context beyond ``assess_data``.

    모든 분류 클래스는 ``classify``를 구현해 A~Z 중 한 글자를 반환합니다.
    ``assess_data`` 외 입력이 필요한 규칙을 위해 추가 키워드 인자도 지원합니다.
    """

    LETTERS = tuple("ABCDEFGHIJKLMNOPQRSTUVWXYZ")

    def __init__(self, assess_data: Mapping | None = None, **inputs):
        self.assess_data = assess_data if isinstance(assess_data, Mapping) else {}
        self.inputs = inputs

    @abstractmethod
    def classify(self) -> str:
        """Return this categorization's letter grade."""

    def decision(self) -> str:
        grade = self.classify()
        if not isinstance(grade, str) or grade not in self.LETTERS:
            raise ValueError(
                f"{type(self).__name__} must return one uppercase letter A-Z; "
                f"got {grade!r}"
            )
        return grade

    def value(self, *path, default=None):
        """Read a nested assessment value without assuming every field exists."""
        current = self.assess_data
        for key in path:
            if not isinstance(current, Mapping) or key not in current:
                return default
            current = current[key]
        return current

    def number(self, *path) -> float | None:
        """Return a finite numeric value, or ``None`` when it is unavailable."""
        return self.as_number(self.value(*path))

    @staticmethod
    def as_number(value) -> float | None:
        """Convert a value to a finite float, or ``None`` when unavailable."""
        try:
            result = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return result if isfinite(result) else None

    @classmethod
    def subclasses(cls):
        """Return concrete subclasses in definition order, including descendants."""
        found = []

        def visit(parent):
            for subclass in parent.__subclasses__():
                if not isabstract(subclass):
                    found.append(subclass)
                visit(subclass)

        visit(cls)
        return found

    @classmethod
    def available(cls) -> list[str]:
        """Return output keys in subclass definition order."""
        return [subclass.__name__ for subclass in cls.subclasses()]

    @classmethod
    def classify_all(cls, assess_data: Mapping | None = None, **inputs) -> dict[str, str]:
        """Classify one model with every registered rule, preserving definition order."""
        results = {}
        for subclass in cls.subclasses():
            name = subclass.__name__
            if name in results:
                raise ValueError(f"Duplicate categorization class name: {name}")
            results[name] = subclass(assess_data, **inputs).decision()
        return results


class Low_PER(Categorization):
    """Legacy PER based grade, retained as one independent categorization.

    기존 저PER 분류 규칙입니다. 다른 분류 클래스와 독립적으로 평가합니다.
    """

    OPINCOME_GROWTH_THRESHOLD = 5
    OPMARGIN_THRESHOLD = 15
    PER_LOW = 8
    PER_MED = 13.5
    LIQUID_RATIO_THRESHOLD = 150
    NON_OPINCOME_RATIO_THRESHOLD = -25

    def classify(self) -> str:
        positive_ltm = self.value("opincome", "positive_ltm") is True
        higher_comparison = self.value("opincome", "higher(comp)") is True
        slope = self.number("opincome", "slope")
        basics = positive_ltm and higher_comparison and slope is not None and slope > 0

        growth = self.number("opincome", "growth(%)")
        opmargin_data = self.value("opmargin(%)", default={})
        recent_margins = list(opmargin_data.values())[-5:] if isinstance(opmargin_data, Mapping) else []
        strong_margins = len(recent_margins) == 5 and all(
            (margin := self.as_number(value)) is not None
            and margin >= self.OPMARGIN_THRESHOLD
            for value in recent_margins
        )
        growth_condition = (
            (growth is not None and growth >= self.OPINCOME_GROWTH_THRESHOLD)
            or strong_margins
        )

        liquid_ratio = self.number("soundness", "liquid_ratio(%)")
        non_opincome_ratio = self.number("soundness", "non_opincome_ratio(%)")
        soundness = (
            liquid_ratio is not None
            and non_opincome_ratio is not None
            and liquid_ratio > self.LIQUID_RATIO_THRESHOLD
            and non_opincome_ratio > self.NON_OPINCOME_RATIO_THRESHOLD
        )

        per = self.number("PER", "PER_ltm")
        if not (basics and growth_condition):
            return "D"
        if per is not None and per < self.PER_LOW:
            return "A" if soundness else "B"
        if per is not None and per < self.PER_MED:
            return "B"
        return "C"


class High_opic_growth(Categorization):
    """Grade from quarterly operating-income growth alone.

    분기 영업이익 성장률만으로 등급을 결정합니다.
    """

    A_THRESHOLD = 7
    B_THRESHOLD = 3
    C_THRESHOLD = 0

    def classify(self) -> str:
        growth = self.number("opincome", "growth(%)")
        if growth is None:
            return "D"
        if growth >= self.A_THRESHOLD:
            return "A"
        if growth >= self.B_THRESHOLD:
            return "B"
        if growth >= self.C_THRESHOLD:
            return "C"
        return "D"
