from decimal import Decimal

from django import forms
from django.core import exceptions
from django.db import transaction
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from treebeard.forms import movenodeform_factory

from oscar.core.loading import get_class, get_classes, get_model
from oscar.core.utils import slugify
from oscar.forms.widgets import DateTimePickerInput, ImageInput

Product = get_model("catalogue", "Product")
ProductClass = get_model("catalogue", "ProductClass")
ProductAttribute = get_model("catalogue", "ProductAttribute")
ProductVariantAxis = get_model("catalogue", "ProductVariantAxis")
Category = get_model("catalogue", "Category")
StockRecord = get_model("partner", "StockRecord")
Partner = get_model("partner", "Partner")
ProductCategory = get_model("catalogue", "ProductCategory")
ProductImage = get_model("catalogue", "ProductImage")
ProductRecommendation = get_model("catalogue", "ProductRecommendation")
AttributeOptionGroup = get_model("catalogue", "AttributeOptionGroup")
AttributeOption = get_model("catalogue", "AttributeOption")
Option = get_model("catalogue", "Option")
ProductSelect = get_class("dashboard.catalogue.widgets", "ProductSelect")
RelatedFieldWidgetWrapper, RelatedMultipleFieldWidgetWrapper = get_classes(
    "dashboard.widgets",
    ("RelatedFieldWidgetWrapper", "RelatedMultipleFieldWidgetWrapper"),
)


class VariantAxesWidget(forms.SelectMultiple):
    """
    A multiple select that also posts a marker. A browser posts nothing for a
    select without a selection, which is the same as a form that has no select:
    the marker tells them apart.
    """

    def marker_name(self, name):
        return "%s-submitted" % name

    def render(self, name, value, attrs=None, renderer=None):
        return format_html(
            '{}<input type="hidden" name="{}" value="1">',
            super().render(name, value, attrs, renderer),
            self.marker_name(name),
        )

    def value_omitted_from_data(self, data, files, name):
        return name not in data and self.marker_name(name) not in data


BaseCategoryForm = movenodeform_factory(
    Category,
    fields=[
        "name",
        "slug",
        "description",
        "image",
        "is_public",
        "exclude_from_menu",
        "meta_title",
        "meta_description",
    ],
    exclude=["ancestors_are_public"],
    widgets={"meta_description": forms.Textarea(attrs={"class": "no-widget-init"})},
)


class SEOFormMixin:
    seo_fields = ["meta_title", "meta_description", "slug"]

    def primary_form_fields(self):
        return [
            field
            for field in self
            if not field.is_hidden and not self.is_seo_field(field)
        ]

    def seo_form_fields(self):
        return [field for field in self if self.is_seo_field(field)]

    def is_seo_field(self, field):
        return field.name in self.seo_fields


class CategoryForm(SEOFormMixin, BaseCategoryForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "slug" in self.fields:
            self.fields["slug"].required = False
            self.fields["slug"].help_text = _(
                "Leave blank to generate from category name"
            )


class ProductClassSelectForm(forms.Form):
    """
    Form which is used before creating a product to select it's product class
    """

    product_class = forms.ModelChoiceField(
        label=_("Create a new product of type"),
        empty_label=_("-- Choose type --"),
        queryset=ProductClass.objects.all(),
    )

    def __init__(self, *args, **kwargs):
        """
        If there's only one product class, pre-select it
        """
        super().__init__(*args, **kwargs)
        qs = self.fields["product_class"].queryset
        if not kwargs.get("initial") and len(qs) == 1:
            self.fields["product_class"].initial = qs[0]


class ProductSearchForm(forms.Form):
    upc = forms.CharField(max_length=64, required=False, label=_("UPC"))
    title = forms.CharField(max_length=255, required=False, label=_("Product title"))


class StockRecordForm(forms.ModelForm):
    def __init__(self, product_class, user, *args, **kwargs):
        # The user kwarg is not used by stock StockRecordForm. We pass it
        # anyway in case one wishes to customise the partner queryset
        self.user = user
        super().__init__(*args, **kwargs)

        # Restrict accessible partners for non-staff users
        if not self.user.is_staff:
            self.fields["partner"].queryset = self.user.partners.all()

        # If not tracking stock, we hide the fields
        if not product_class.track_stock:
            for field_name in ["num_in_stock", "low_stock_threshold"]:
                if field_name in self.fields:
                    del self.fields[field_name]
        else:
            for field_name in ["price", "num_in_stock"]:
                if field_name in self.fields:
                    self.fields[field_name].required = True

    class Meta:
        model = StockRecord
        fields = [
            "partner",
            "partner_sku",
            "price_currency",
            "price",
            "num_in_stock",
            "low_stock_threshold",
        ]


def _attr_text_field(attribute):
    return forms.CharField(label=attribute.name, required=attribute.required)


def _attr_textarea_field(attribute):
    return forms.CharField(
        label=attribute.name, widget=forms.Textarea(), required=attribute.required
    )


def _attr_integer_field(attribute):
    return forms.IntegerField(label=attribute.name, required=attribute.required)


def _attr_boolean_field(attribute):
    return forms.BooleanField(label=attribute.name, required=attribute.required)


def _attr_float_field(attribute):
    return forms.FloatField(label=attribute.name, required=attribute.required)


def _attr_date_field(attribute):
    return forms.DateField(
        label=attribute.name,
        required=attribute.required,
        widget=forms.widgets.DateInput,
    )


def _attr_datetime_field(attribute):
    return forms.DateTimeField(
        label=attribute.name, required=attribute.required, widget=DateTimePickerInput()
    )


def _attr_option_queryset(attribute):
    if attribute.option_group_id is None:
        return AttributeOption.objects.none()
    return attribute.option_group.options.all()


def _attr_option_field(attribute):
    return forms.ModelChoiceField(
        label=attribute.name,
        required=attribute.required,
        queryset=_attr_option_queryset(attribute),
    )


def _attr_multi_option_field(attribute):
    return forms.ModelMultipleChoiceField(
        label=attribute.name,
        required=attribute.required,
        queryset=_attr_option_queryset(attribute),
    )


# pylint: disable=unused-argument
def _attr_entity_field(attribute):
    # Product entities don't have out-of-the-box supported in the ProductForm.
    # There is no ModelChoiceField for generic foreign keys, and there's no
    # good default behaviour anyway; offering a choice of *all* model instances
    # is hardly useful.
    return None


def _attr_numeric_field(attribute):
    return forms.FloatField(label=attribute.name, required=attribute.required)


def _attr_file_field(attribute):
    return forms.FileField(label=attribute.name, required=attribute.required)


def _attr_image_field(attribute):
    return forms.ImageField(label=attribute.name, required=attribute.required)


class ProductForm(SEOFormMixin, forms.ModelForm):
    FIELD_FACTORIES = {
        "text": _attr_text_field,
        "richtext": _attr_textarea_field,
        "integer": _attr_integer_field,
        "boolean": _attr_boolean_field,
        "float": _attr_float_field,
        "date": _attr_date_field,
        "datetime": _attr_datetime_field,
        "option": _attr_option_field,
        "multi_option": _attr_multi_option_field,
        "entity": _attr_entity_field,
        "numeric": _attr_numeric_field,
        "file": _attr_file_field,
        "image": _attr_image_field,
    }

    class Meta:
        model = Product
        fields = [
            "title",
            "upc",
            "description",
            "is_public",
            "is_discountable",
            "structure",
            "slug",
            "meta_title",
            "meta_description",
        ]
        widgets = {
            "structure": forms.HiddenInput(),
            "meta_description": forms.Textarea(attrs={"class": "no-widget-init"}),
        }

    def __init__(self, product_class, *args, data=None, parent=None, **kwargs):
        self.set_initial(product_class, parent, kwargs)
        super().__init__(data, *args, **kwargs)
        if parent:
            self.instance.parent = parent
            # We need to set the correct product structures explicitly to pass
            # attribute validation and child product validation. Note that
            # those changes are not persisted.
            self.instance.structure = Product.CHILD
            self.instance.parent.structure = Product.PARENT

            self.delete_non_child_fields()
        else:
            # Only set product class for non-child products
            self.instance.product_class = product_class
        self.add_attribute_fields(product_class, self.instance.is_parent)
        if not parent and self.instance.pk and self.instance.is_parent:
            self.add_variant_axes_field(product_class)
        self.variant_axis_attributes = []
        self.variant_parent = parent or (
            self.instance.parent
            if self.instance.pk and self.instance.is_child
            else None
        )
        if self.variant_parent is not None:
            self.mark_variant_axis_fields(self.variant_parent)

        if "slug" in self.fields:
            self.fields["slug"].required = False
            self.fields["slug"].help_text = _(
                "Leave blank to generate from product title"
            )
        if "title" in self.fields:
            self.fields["title"].widget = forms.TextInput(attrs={"autocomplete": "off"})

    def set_initial(self, product_class, parent, kwargs):
        """
        Set initial data for the form. Sets the correct product structure
        and fetches initial values for the dynamically constructed attribute
        fields.
        """
        if "initial" not in kwargs:
            kwargs["initial"] = {}
        self.set_initial_attribute_values(product_class, kwargs)
        if parent:
            kwargs["initial"]["structure"] = Product.CHILD

    def set_initial_attribute_values(self, product_class, kwargs):
        """
        Update the kwargs['initial'] value to have the initial values based on
        the product instance's attributes
        """
        instance = kwargs.get("instance")
        if instance is None:
            return
        for attribute in product_class.attributes.all():
            try:
                value = instance.attribute_values.get(attribute=attribute).value
            except exceptions.ObjectDoesNotExist:
                pass
            else:
                kwargs["initial"]["attr_%s" % attribute.code] = value

    def add_attribute_fields(self, product_class, is_parent=False):
        """
        For each attribute specified by the product class, this method
        dynamically adds form fields to the product form.
        """
        for attribute in product_class.attributes.select_related("option_group"):
            field = self.get_attribute_field(attribute)
            if field:
                self.fields["attr_%s" % attribute.code] = field
                # Attributes are not required for a parent product
                if is_parent:
                    self.fields["attr_%s" % attribute.code].required = False

    def primary_form_fields(self):
        # The variant axes are shown with the variants
        return [
            field
            for field in super().primary_form_fields()
            if field.name != "variant_axes"
        ]

    def add_variant_axes_field(self, product_class):
        """
        For a parent product, adds the field to choose the variant axes: the
        attributes that tell its children apart.
        """
        # An attribute that has no field in this form cannot be given a value to
        # tell the variants apart with. That is the case for entities, until a
        # field for them is set in ``FIELD_FACTORIES``.
        attributes = [
            attribute
            for attribute in product_class.attributes.filter(
                type__in=ProductAttribute.VARIANT_AXIS_TYPES
            )
            if "attr_%s" % attribute.code in self.fields
        ]
        if not attributes:
            return
        self.fields["variant_axes"] = forms.ModelMultipleChoiceField(
            queryset=product_class.attributes.filter(
                pk__in=[attribute.pk for attribute in attributes]
            ),
            required=False,
            widget=VariantAxesWidget,
            label=_("Variant axes"),
            help_text=_(
                "The attributes that tell the variants apart, for example colour "
                "or size. Every variant needs its own value for each of them, "
                "which you set on the variant, and no two variants can have the "
                "same values. The product page shows one selection per axis, in "
                "the order they were added. Option attributes are the best "
                "choice: their values are always spelled the same and keep the "
                "order of their option group."
            ),
        )
        self.initial["variant_axes"] = [
            axis.pk for axis in self.instance.get_variant_axis_attributes()
        ]

    def mark_variant_axis_fields(self, parent):
        """
        For a child of a parent with variant axes: require a value for every
        axis, and tell the user these values are what sets the variant apart.

        A box that is not ticked is a value of a boolean axis, so it is never
        required. A variant that has no value for an axis yet, for example
        because the axis was added later, can still be saved for other changes:
        the variants tab shows what is missing.
        """
        self.variant_axis_attributes = parent.get_variant_axis_attributes()
        has_value = set()
        if self.instance.pk:
            has_value = set(
                self.instance.attribute_values.values_list("attribute_id", flat=True)
            )
        for axis in self.variant_axis_attributes:
            field = self.fields.get("attr_%s" % axis.code)
            if field is None:
                continue
            is_new = not self.instance.pk
            field.required = axis.type != ProductAttribute.BOOLEAN and (
                is_new or axis.pk in has_value
            )
            hint = _("Tells this variant apart from the other variants of %(title)s.")
            hint = hint % {"title": parent.get_title()}
            if not is_new and axis.pk not in has_value:
                hint = "%s %s" % (
                    hint,
                    _("It has no value yet, so it cannot be told apart from them."),
                )
            field.help_text = (
                "%s %s" % (field.help_text, hint) if field.help_text else hint
            )

    def clean(self):
        cleaned_data = super().clean()
        self.clean_variant_combination()
        return cleaned_data

    def clean_variant_combination(self):
        """
        The values of a child for the variant axes of its parent must not be
        the values of another child of that parent.
        """
        parent = self.variant_parent
        if parent is None or not self.variant_axis_attributes:
            return
        keys = []
        for axis in self.variant_axis_attributes:
            key = axis.get_variant_axis_key(
                self.cleaned_data.get("attr_%s" % axis.code)
            )
            if key is None:
                # The field is required, so it reports the problem itself
                return
            keys.append(key)

        variant_axes = parent.get_variant_axes(
            children=parent.children.exclude(pk=self.instance.pk)
        )
        sibling = variant_axes.child_for(keys) if variant_axes is not None else None
        if sibling is None:
            return
        values = next(values for child, values in variant_axes.rows if child == sibling)
        message = _(
            "Another variant of %(title)s already has these values: %(values)s."
        )
        if not sibling.is_public:
            message = _(
                "Another variant of %(title)s, which is not public, already has "
                "these values: %(values)s."
            )
        raise forms.ValidationError(
            message,
            params={
                "title": parent.get_title(),
                "values": ", ".join(
                    "%s: %s" % (axis.name, value.label)
                    for axis, value in zip(self.variant_axis_attributes, values)
                ),
            },
            code="duplicate_variant_combination",
        )

    def save(self, commit=True):
        product = super().save(commit=commit)
        if commit and self.variant_axes_submitted():
            self.save_variant_axes(product)
        return product

    def variant_axes_submitted(self):
        """
        Whether the variant axes were part of the submitted form. A form without
        them, for example from a template that does not show them, leaves the
        axes of the product as they are.
        """
        if "variant_axes" not in self.fields:
            return False
        name = self.add_prefix("variant_axes")
        return not self.fields["variant_axes"].widget.value_omitted_from_data(
            self.data, self.files, name
        )

    def save_variant_axes(self, product):
        """
        Make the variant axes of the product the selected attributes. Axes
        that stay keep their position, newly selected ones come last.
        """
        with transaction.atomic():
            selected = list(self.cleaned_data["variant_axes"])
            selected_ids = {attribute.pk for attribute in selected}

            kept_ids = []
            for link in product.variant_axis_links.order_by("position", "id"):
                if link.attribute_id in selected_ids:
                    kept_ids.append(link.attribute_id)
                else:
                    link.delete()

            ordered_ids = kept_ids + [
                attribute.pk for attribute in selected if attribute.pk not in kept_ids
            ]
            for position, attribute_id in enumerate(ordered_ids):
                ProductVariantAxis.objects.update_or_create(
                    product=product,
                    attribute_id=attribute_id,
                    defaults={"position": position},
                )

    def get_attribute_field(self, attribute):
        """
        Gets the correct form field for a given attribute type.
        """
        return self.FIELD_FACTORIES[attribute.type](attribute)

    def delete_non_child_fields(self):
        """
        Deletes any fields not needed for child products. Override this if
        you want to e.g. keep the description field.
        """
        for field_name in ["description", "is_discountable"]:
            if field_name in self.fields:
                del self.fields[field_name]

    def _post_clean(self):
        """
        Set attributes before ModelForm calls the product's clean method
        (which it does in _post_clean), which in turn validates attributes.
        """
        for attribute in self.instance.attr.get_all_attributes():
            field_name = "attr_%s" % attribute.code
            # An empty text field won't show up in cleaned_data.
            if field_name in self.cleaned_data:
                value = self.cleaned_data[field_name]
                setattr(self.instance.attr, attribute.code, value)
        super()._post_clean()


class StockAlertSearchForm(forms.Form):
    status = forms.CharField(label=_("Status"))


class ProductCategoryForm(forms.ModelForm):
    class Meta:
        model = ProductCategory
        fields = ("category",)


class ProductImageForm(forms.ModelForm):
    class Meta:
        model = ProductImage
        fields = ["product", "original", "caption", "display_order"]
        # use ImageInput widget to create HTML displaying the
        # actual uploaded image and providing the upload dialog
        # when clicking on the actual image.
        widgets = {
            "original": ImageInput(),
            "display_order": forms.HiddenInput(),
        }

    def __init__(self, *args, data=None, **kwargs):
        self.prefix = kwargs.get("prefix", None)
        instance = kwargs.get("instance", None)
        if not instance:
            initial = {"display_order": self.get_display_order()}
            initial.update(kwargs.get("initial", {}))
            kwargs["initial"] = initial
        super().__init__(data, *args, **kwargs)

    def get_display_order(self):
        return int(self.prefix.split("-").pop())


class ProductRecommendationForm(forms.ModelForm):
    class Meta:
        model = ProductRecommendation
        fields = ["primary", "recommendation", "ranking"]
        widgets = {
            "recommendation": ProductSelect,
        }


class ProductClassForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # pylint: disable=no-member
        remote_field = self._meta.model._meta.get_field("options").remote_field
        self.fields["options"].widget = RelatedMultipleFieldWidgetWrapper(
            self.fields["options"].widget, remote_field
        )

    class Meta:
        model = ProductClass
        fields = ["name", "requires_shipping", "track_stock", "options"]


class ProductAttributesForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # because we'll allow submission of the form with blank
        # codes so that we can generate them.
        self.fields["code"].required = False

        self.fields["option_group"].help_text = _("Select an option group")

        # pylint: disable=no-member
        remote_field = self._meta.model._meta.get_field("option_group").remote_field
        self.fields["option_group"].widget = RelatedFieldWidgetWrapper(
            self.fields["option_group"].widget, remote_field
        )

    def clean_code(self):
        code = self.cleaned_data.get("code")
        title = self.cleaned_data.get("name")

        if not code and title:
            code = slugify(title)

        return code

    def clean(self):
        attr_type = self.cleaned_data.get("type")
        option_group = self.cleaned_data.get("option_group")
        if (
            attr_type in [ProductAttribute.OPTION, ProductAttribute.MULTI_OPTION]
            and not option_group
        ):
            self.add_error("option_group", _("An option group is required"))

    class Meta:
        model = ProductAttribute
        fields = ["name", "code", "type", "option_group", "required"]


class AttributeOptionGroupForm(forms.ModelForm):
    class Meta:
        model = AttributeOptionGroup
        fields = ["name"]


class AttributeOptionForm(forms.ModelForm):
    class Meta:
        model = AttributeOption
        fields = ["option", "display_order"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Left empty, a new option is put last, see AttributeOptionFormSet
        self.fields["display_order"].required = False
        self.fields["display_order"].widget.attrs["min"] = 0
        if not self.instance.pk:
            self.initial["display_order"] = None

    def clean_display_order(self):
        display_order = self.cleaned_data["display_order"]
        if display_order is None and self.instance.pk:
            return self.instance.display_order
        return display_order


class OptionForm(forms.ModelForm):
    class Meta:
        model = Option
        fields = ["name", "type", "required", "order", "help_text", "option_group"]


class CategorySearchForm(forms.Form):
    name = forms.CharField(max_length=255, required=False, label=_("Name"))


class ProductBulkActionForm(forms.Form):
    """
    Base form for intermediate bulk actions operating on products.

    Validates that at least one product is selected and that the selected
    PKs belong to the allowed products queryset. Pass products_queryset to
    __init__ to restrict which products are valid
    """

    selected_products = forms.ModelMultipleChoiceField(
        queryset=Product.objects.none(),
        required=False,
        error_messages={"required": _("Select at least one product.")},
    )
    # Checkboxes to select every product and variant of the initial set.
    select_all_parents = forms.BooleanField(widget=forms.HiddenInput(), required=False)
    select_all_children = forms.BooleanField(widget=forms.HiddenInput(), required=False)
    select_all_standalones = forms.BooleanField(
        widget=forms.HiddenInput(), required=False
    )

    def __init__(
        self,
        *args,
        products_queryset=None,
        user=None,
        can_display_products=True,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        # whether the products are listed one by one, or only selected by type
        self.can_display_products = can_display_products
        if products_queryset is not None:
            self.fields["selected_products"].queryset = products_queryset

    def clean(self):
        cleaned_data = super().clean()
        has_selection = (
            cleaned_data.get("select_all_parents")
            or cleaned_data.get("select_all_children")
            or cleaned_data.get("select_all_standalones")
            or cleaned_data.get("selected_products")
        )
        if not has_selection:
            self.add_error("selected_products", _("Select at least one product."))
        return cleaned_data


class SetProductPriceForm(ProductBulkActionForm):
    new_price = forms.DecimalField(
        min_value=Decimal("0"),
        decimal_places=2,
        label=_("New price"),
        required=False,
        help_text=_("Set price to a specific amount."),
    )
    increase_by_amount = forms.DecimalField(
        decimal_places=2,
        label=_("Increase by amount"),
        required=False,
        help_text=_(
            "Adds a fixed amount to each product's current price. Use a negative value to decrease. E.g. 2.00 raises €10.00 to €12.00; -3.00 lowers it to €7.00. Prices will not go below €0.00."
        ),
    )
    increase_by_percentage = forms.DecimalField(
        decimal_places=2,
        label=_("Increase by percentage"),
        required=False,
        help_text=_(
            "Adds a percentage of each product's current price. Use a negative value to decrease. E.g. 10 raises €10.00 to €11.00; -10 lowers it to €9.00. Prices will not go below €0.00."
        ),
    )

    def __init__(
        self,
        *args,
        products_queryset=None,
        user=None,
        can_display_products=True,
        **kwargs,
    ):
        super().__init__(
            *args,
            products_queryset=products_queryset,
            user=user,
            can_display_products=can_display_products,
            **kwargs,
        )
        qs = self.fields["selected_products"].queryset
        partner_qs = Partner.objects.filter(stockrecords__product__in=qs).distinct()
        if user is not None and not user.is_staff:
            partner_qs = partner_qs.filter(users__pk=user.pk)
        partner_count = partner_qs.count()
        # No real choice to make with only one partner, so don't ask non-staff
        # users to pick it; still submitted as the initial hidden value.
        single_partner_non_staff = (
            user is not None and not user.is_staff and partner_count == 1
        )
        self.fields["partners"] = forms.ModelMultipleChoiceField(
            queryset=partner_qs,
            required=True,
            label=_("Partners"),
            help_text=_(
                "Select the partners whose stockrecords should be updated. Only stockrecords belonging to the selected partners will be changed."
            ),
            widget=(
                forms.MultipleHiddenInput
                if single_partner_non_staff
                else forms.SelectMultiple
            ),
            initial=partner_qs if partner_count == 1 else None,
        )
        # a specific price can only be entered for a listed product
        price_pks = qs.values_list("pk", flat=True) if can_display_products else []
        for pk in price_pks:
            self.fields[f"price_{pk}"] = forms.DecimalField(
                min_value=0,
                decimal_places=2,
                label="",
                required=False,
            )

    def clean(self):
        cleaned_data = super().clean()
        base = cleaned_data.get("new_price")
        amount = cleaned_data.get("increase_by_amount")
        percentage = cleaned_data.get("increase_by_percentage")

        global_options = [v for v in [base, amount, percentage] if v is not None]
        if len(global_options) > 1:
            raise forms.ValidationError(
                _(
                    "Only one of new price, increase by amount, or increase by"
                    " percentage can be set at a time."
                )
            )

        has_global = bool(global_options)
        if not has_global and not self.can_display_products:
            raise forms.ValidationError(
                _(
                    "Set a new price, an amount or a percentage. Specific prices"
                    " can only be entered when the products are listed."
                )
            )
        if not has_global:
            selected = cleaned_data.get("selected_products", [])
            has_any_override = any(
                cleaned_data.get(f"price_{child.pk}") is not None for child in selected
            )
            if selected and not has_any_override:
                raise forms.ValidationError(
                    _(
                        "Enter at least one specific price, or set a base price above."
                        " Products without a specific price will be skipped."
                    )
                )
        return cleaned_data

    def get_specific_prices(self):
        """Return {child_pk: price} only for children with an explicit per-product override."""
        return {
            int(key[6:]): value
            for key, value in self.cleaned_data.items()
            if key.startswith("price_") and value is not None
        }
