=========================
How to use variant axes
=========================

A parent product groups its variants. *Variant axes* are the attributes that
tell the variants apart, for example colour and size. When a parent has them,
its product page shows a selection for each axis instead of one list of
variants.

Variant axes are product attributes, not product options. See
:doc:`/topics/attributes_options_and_option_groups` for the difference.

Setting it up
=============

#. Give the product class an attribute for each axis, such as *Colour* and
   *Size*. Option attributes suit values that have a fixed order, like sizes:
   the order is the display order of the options. Attributes of type text,
   integer, float, boolean, date, datetime and entity can be axes too.

#. In the dashboard, open the parent product and choose its *Variant axes* on
   the *Variants* tab.

#. Give every variant a value for each axis, on its attributes tab. The
   dashboard requires a value for each axis and refuses a variant that has the
   values of another variant.

The *Variants* tab lists the values of each variant, and marks the variants that
cannot be told apart.

In code, an axis is a ``ProductVariantAxis``. ``get_variant_axes()`` checks a
parent:

.. code-block:: python

    ProductVariantAxis.objects.create(product=parent, attribute=colour, position=0)

    variant_axes = parent.get_variant_axes()
    variant_axes.is_valid  # False when the variants cannot be told apart
    variant_axes.errors    # Why not, as a list of messages

On the product page
===================

The ``AddToBasketForm`` of a parent with variant axes has a field for each axis
instead of the ``child_id`` select. ``child_id`` is still accepted when no axis
values are posted.

The form keeps the ``child_id`` select when the variants cannot be told apart,
or when the parent has more public variants than
:ref:`OSCAR_VARIANT_AXES_MAX_CHILDREN`.

A JavaScript module that the form loads makes the fields depend on each other:
a field only offers what is available given the choices before it. It triggers
a ``variant-axes:change`` event on the form, with the chosen variant:

.. code-block:: javascript

    form.addEventListener("variant-axes:change", (event) => {
        const { child, selection } = event.detail;
    });

Add data about the variants to ``child``, such as a price, by overriding
``get_variant_child_extra_data`` in the form:

.. code-block:: python

    from oscar.apps.basket.forms import AddToBasketForm as CoreAddToBasketForm


    class AddToBasketForm(CoreAddToBasketForm):
        def get_variant_child_extra_data(self, child, info):
            data = super().get_variant_child_extra_data(child, info)
            if info.price.exists and info.price.is_tax_known:
                data["price"] = info.price.incl_tax
            return data

For a form that is added to the page later, call ``init(element)`` of
``oscar/js/oscar/variant_axes.js``.

.. _variant_axes_entities:

Entities as variant axes
========================

An entity attribute can be an axis when its values have data of their own, such
as a colour code or an image. Oscar's dashboard has no form field for entities,
so add one to the product form. An entity attribute is offered as an axis once
the form has a field for it:

.. code-block:: python

    from django import forms
    from oscar.apps.dashboard.catalogue.forms import ProductForm as CoreProductForm

    from myshop.models import Colour


    def colour_field(attribute):
        return forms.ModelChoiceField(Colour.objects.all(), label=attribute.name)


    class ProductForm(CoreProductForm):
        FIELD_FACTORIES = {**CoreProductForm.FIELD_FACTORIES, "entity": colour_field}

To use the data on the product page, return it from
``get_variant_axis_value_extra_data``, where ``value.source`` is the entity. Use
``get_variant_axis_widget`` to render the choices as you like, for example as
radio buttons:

.. code-block:: python

    class AddToBasketForm(CoreAddToBasketForm):
        def get_variant_axis_widget(self, axis, disabled_values):
            if axis.type == axis.ENTITY:
                return forms.RadioSelect()
            return super().get_variant_axis_widget(axis, disabled_values)

        def get_variant_axis_value_extra_data(self, axis, value):
            return {"hex": value.source.hex} if axis.type == axis.ENTITY else {}

.. _variant_axes_dashboard_templates:

Templates that override the variants tab
========================================

A project that overrides the ``child_products_content`` block of
``oscar/dashboard/catalogue/product_update.html`` does not get the variant
axes, but a form that is posted without them leaves the axes as they are.
Include the partials in the block, and loop over ``children_with_variants`` from
the context:

.. code-block:: html+django

    {% include "oscar/dashboard/catalogue/partials/variant_axes.html" %}

    <td>{% include "oscar/dashboard/catalogue/partials/variant_axes_cell.html" %}</td>
