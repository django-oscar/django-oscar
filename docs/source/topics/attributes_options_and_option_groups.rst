=======================================
Attributes, options and option groups
=======================================

Oscar has two kinds of extra information for a product: *attributes*, which the
shop sets, and *options*, which the customer fills in. Both can take their values
from an *attribute option group*. The three have "option" in their name, but each
does a different job.

.. list-table::
   :header-rows: 1
   :widths: 16 28 28 28

   * -
     - Attribute
     - Option
     - Attribute option group
   * - What it is
     - A fact about a product, such as its size or its number of pages.
     - A question the customer answers when adding a product to the basket,
       such as the text to engrave.
     - A list of values that attributes and options can offer.
   * - Who sets the value
     - The shop, on the product.
     - The customer, for each basket line.
     - The shop, once for the whole group.
   * - Defined on
     - The product class.
     - The product class, or a single product.
     - Nothing: attributes and options use it.
   * - Value stored on
     - The product.
     - The basket line, and the order line once the order is placed.
     - Not applicable. It only holds the possible values.
   * - Dashboard
     - *Catalogue > Product Types*
     - *Catalogue > Options*
     - *Catalogue > Attribute Option Groups*

Attributes
==========

An attribute stores structured data on a product: text, a number, a date, an
image, a file or a choice from a list. Which attributes a product has depends on
its product class, and each product has its own value for them. They are meant to
be shown, searched and filtered on, and to tell the variants of a parent product
apart (see :doc:`/howto/how_to_use_variant_axes`). See
:doc:`modelling_your_catalogue` for the types.

Attribute option groups
=======================

An attribute option group is a named list of values, its *attribute options*, for
example *Sizes* with *Small*, *Medium* and *Large*. A group has no meaning by
itself, it is a list that other things take their values from:

- An attribute of type *Option* or *Multi option* takes its values from a group.
- An option of type *Select*, *Radio*, *Multi select* or *Checkbox* offers the
  values of a group as the choices of the customer.

One group can be used by any number of attributes and options, so changing a
value changes it everywhere the group is used. The values are listed by their
``display_order``, which you can set on the option group form in the dashboard.

Options
=======

An option is something the customer fills in or chooses while adding a product to
the basket, such as the text for an engraving or the colour of the ribbon on a
gift. It has a ``type`` (text, integer, float, boolean, date, or one of the
choice types *select*, *radio*, *multi select* and *checkbox*), whether it is
``required``, a ``help_text`` and an ``order``. The choice types need an
attribute option group for their choices, and the other types must not have one.

Options belong to a product class, which makes them apply to all its products, or
to a single product. A child product uses the options of its parent's product
class and cannot have options of its own.

The add to basket form has a field for every option of the product. The values
are saved on the basket line and copied to the order line, and the same product
with different values for its options is a separate line in the basket.

An example
==========

A shop sells T-shirts that can be engraved and gift wrapped:

- *Size* is an attribute of the T-shirt product class. Every T-shirt has its own
  size, and the values come from the group *Sizes*.
- *Engraving* is an option of type *Text*. The customer types it for each shirt
  they put in the basket, so it is not part of the product.
- *Gift wrap* is an option of type *Select*, with its choices in the group
  *Wrap styles*.
