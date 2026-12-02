import re
from collections import namedtuple

from django.utils.functional import cached_property
from django.utils.translation import gettext_lazy as _


class VariantAxisValue(
    namedtuple("VariantAxisValue", ["key", "label", "sort", "source"], defaults=[None])
):
    """
    The value a child has for a variant axis.

    ``key`` identifies the value. It is stable: it does not change when the
    value is renamed or translated, so it is what forms post and what code
    compares. ``label`` is what a customer sees. ``sort`` orders the values of
    an axis; it is comparable with the ``sort`` of any other value of the same
    axis. ``source`` is the Python value the others were made from: the
    attribute option, or the entity. Use it to add what else you know about the
    value, such as the image or the colour code of an entity.
    """

    __slots__ = ()


def natural_sort_key(text):
    """
    Sort key that compares the numbers in a text by their value, so "S2" comes
    before "S10", and the rest alphabetically, ignoring case.
    """
    return tuple(
        (0, int(part)) if part.isdecimal() else (1, part.casefold())
        for part in re.split(r"(\d+)", str(text))
        if part
    )


class VariantAxes:
    """
    The variant axes of a parent product together with the value each child
    has for every axis.

    ``attributes`` is the ordered list of the ``ProductAttribute`` instances that
    are the axes, and ``rows`` a list of ``(child, values)`` tuples, where
    ``values`` holds one ``VariantAxisValue`` per axis, in axis order (``None``
    when the child has no value for the axis).
    """

    def __init__(self, attributes, rows):
        self.attributes = list(attributes)
        self.rows = [(child, tuple(values)) for child, values in rows]

    @staticmethod
    def keys(values):
        """The keys of a row of values, which tells children apart."""
        return tuple(None if value is None else value.key for value in values)

    @cached_property
    def _problems(self):
        """
        What keeps the children from being told apart, in the order of the
        children: ``("missing", child, axis names)`` for a child that has no
        value for an axis, and ``("duplicate", child, other)`` for a child that
        has the same values as ``other``, a child before it.
        """
        problems = []
        seen = {}
        for child, values in self.rows:
            missing = [
                axis.name
                for axis, value in zip(self.attributes, values)
                if value is None
            ]
            if missing:
                problems.append(("missing", child, missing))
                continue
            keys = self.keys(values)
            if keys in seen:
                problems.append(("duplicate", child, seen[keys]))
            else:
                seen[keys] = child
        return problems

    @cached_property
    def errors(self):
        """
        Reasons why the children cannot be told apart by their axis values, as
        messages. Empty when every child has a value for every axis and no two
        children share the same combination, and also when there are no
        children at all: see ``is_valid``.
        """
        errors = []
        for kind, child, detail in self._problems:
            if kind == "missing":
                errors.append(
                    _("%(child)s has no value for: %(axes)s")
                    % {"child": child.get_title(), "axes": ", ".join(detail)}
                )
            else:
                errors.append(
                    _("%(child)s and %(other)s have the same combination of values")
                    % {"child": child.get_title(), "other": detail.get_title()}
                )
        return errors

    @cached_property
    def problem_child_ids(self):
        """
        The primary keys of the children that have no value for an axis, or
        share their combination of values with another child.
        """
        ids = set()
        for kind, child, detail in self._problems:
            ids.add(child.pk)
            if kind == "duplicate":
                ids.add(detail.pk)
        return ids

    @property
    def is_valid(self):
        """
        Whether the children can be told apart by their values: there are axes
        and children, every child has a value for every axis and no two
        children share the same values.
        """
        return bool(self.attributes) and bool(self.rows) and not self.problem_child_ids

    def values_for_axis(self, index):
        """
        The distinct values of an axis as ``VariantAxisValue`` instances, in the
        order of their ``sort``.
        """
        values = {}
        for _child, child_values in self.rows:
            value = child_values[index]
            if value is not None:
                values.setdefault(value.key, value)
        try:
            return sorted(values.values(), key=lambda value: value.sort)
        except TypeError:
            # Values that cannot be compared, fall back on their labels
            return sorted(
                values.values(), key=lambda value: natural_sort_key(value.label)
            )

    @cached_property
    def _children_by_keys(self):
        children = {}
        for child, values in self.rows:
            children.setdefault(self.keys(values), child)
        return children

    def child_for(self, selection):
        """
        The child whose values have the keys in ``selection``, a sequence with
        one key per axis, or ``None``.
        """
        return self._children_by_keys.get(tuple(selection))
