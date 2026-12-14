"""Extensible letter-grade classifications for model assessments.
"""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from inspect import isabstract


class Categorization(ABC):
    """Base contract shared by every model categorization.

    Subclasses implement ``classify`` and return one uppercase letter from A to Z.
    They always receive ``shape``, ``assess_data``, and ``assess_result`` mappings,
    plus optional keyword inputs for other model context.
    """

    LETTERS = tuple("ABCDEFGHIJKLMNOPQRSTUVWXYZ")

    def __init__(
        self,
        shape: Mapping | None = None,
        assess_data: Mapping | None = None,
        assess_result: Mapping | None = None,
        **inputs,
    ):
        self.shape = shape if isinstance(shape, Mapping) else {}
        self.assess_data = assess_data if isinstance(assess_data, Mapping) else {}
        self.assess_result = assess_result if isinstance(assess_result, Mapping) else {}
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

    def get_value(self, *path, default=None):
        """Read a raw value from one of the categorization input mappings."""
        if not path:
            return default

        root = path[0]
        if root in {"shape", "assess_data", "assess_result"}:
            current = getattr(self, root)
        elif root in self.inputs:
            current = self.inputs[root]
        else:
            return default

        for key in path[1:]:
            if not isinstance(current, Mapping) or key not in current:
                return default
            current = current[key]
        return current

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
    def classify_all(
        cls,
        shape: Mapping | None = None,
        assess_data: Mapping | None = None,
        assess_result: Mapping | None = None,
        **inputs,
    ) -> dict[str, str]:
        """Classify one model with every registered rule, preserving definition order."""
        results = {}
        for subclass in cls.subclasses():
            name = subclass.__name__
            if name in results:
                raise ValueError(f"Duplicate categorization class name: {name}")
            results[name] = subclass(
                shape=shape,
                assess_data=assess_data,
                assess_result=assess_result,
                **inputs,
            ).decision()
        return results


class Low_PER_ltm(Categorization):

    def classify(self) -> str:
        opincome_pgrowing = self.get_value("assess_result", "opincome_pgrowing")
        opincome_strong = self.get_value("assess_result", "opincome_strong")
        soundness = self.get_value("assess_result", "soundness")
        per_level_ltm = self.get_value("assess_result", "PER_level(ltm)")

        if not (opincome_pgrowing and opincome_strong):
            return "D"

        if per_level_ltm == "Low":
            if soundness:
                return "A"
            else:
                return "B"
        elif per_level_ltm == "Mid":
            return "B"
        else:
            return "C"


class High_opic_growth(Categorization):
    A_THRESHOLD = 20
    B_THRESHOLD = 10
    C_THRESHOLD = 0

    def classify(self) -> str:
        opincome_pgrowing = self.get_value("assess_result", "opincome_pgrowing")
        growth = self.get_value("assess_data", "opincome", "growth(%)")

        if not opincome_pgrowing or growth is None:
            return "D"

        if growth >= self.A_THRESHOLD:
            return "A"
        if growth >= self.B_THRESHOLD:
            return "B"
        if growth >= self.C_THRESHOLD:
            return "C"
        return "D"


class High_FH(Categorization):
    A_THRESHOLD = 40
    B_THRESHOLD = 20
    C_THRESHOLD = 10

    def classify(self) -> str:
        fh = self.get_value("assess_data", "foreign_holding", "foreign_holding(%)")

        if not fh:
            return "D"

        if fh >= self.A_THRESHOLD:
            return "A"
        if fh >= self.B_THRESHOLD:
            return "B"
        if fh >= self.C_THRESHOLD:
            return "C"
        return "D"
