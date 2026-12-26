# pylint: disable=attribute-defined-outside-init

from django.conf import settings
from django.contrib import messages
from django.db.models import Count, OuterRef, Prefetch, Q, Subquery
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.views import generic
from django_tables2 import SingleTableMixin, SingleTableView

from oscar.core.loading import get_class, get_classes, get_model
from oscar.views.generic import IntermediateBulkActionView, ObjectLookupView

partner_product_visibility_q = get_class(
    "dashboard.catalogue.utils", "partner_product_visibility_q"
)

(
    ProductForm,
    ProductClassSelectForm,
    ProductSearchForm,
    ProductClassForm,
    CategoryForm,
    StockAlertSearchForm,
    AttributeOptionGroupForm,
    OptionForm,
    CategorySearchForm,
    ProductBulkActionForm,
    SetProductPriceForm,
) = get_classes(
    "dashboard.catalogue.forms",
    (
        "ProductForm",
        "ProductClassSelectForm",
        "ProductSearchForm",
        "ProductClassForm",
        "CategoryForm",
        "StockAlertSearchForm",
        "AttributeOptionGroupForm",
        "OptionForm",
        "CategorySearchForm",
        "ProductBulkActionForm",
        "SetProductPriceForm",
    ),
)
(
    StockRecordFormSet,
    ProductCategoryFormSet,
    ProductImageFormSet,
    ProductRecommendationFormSet,
    ProductAttributesFormSet,
    AttributeOptionFormSet,
) = get_classes(
    "dashboard.catalogue.formsets",
    (
        "StockRecordFormSet",
        "ProductCategoryFormSet",
        "ProductImageFormSet",
        "ProductRecommendationFormSet",
        "ProductAttributesFormSet",
        "AttributeOptionFormSet",
    ),
)
ProductTable, CategoryTable, AttributeOptionGroupTable, OptionTable = get_classes(
    "dashboard.catalogue.tables",
    ("ProductTable", "CategoryTable", "AttributeOptionGroupTable", "OptionTable"),
)
PopUpWindowCreateMixin, PopUpWindowUpdateMixin, PopUpWindowDeleteMixin = get_classes(
    "dashboard.views",
    ("PopUpWindowCreateMixin", "PopUpWindowUpdateMixin", "PopUpWindowDeleteMixin"),
)
PartnerProductFilterMixin, ProductBulkActionMixin, CategoryBulkActionMixin = (
    get_classes(
        "dashboard.catalogue.mixins",
        (
            "PartnerProductFilterMixin",
            "ProductBulkActionMixin",
            "CategoryBulkActionMixin",
        ),
    )
)
Product = get_model("catalogue", "Product")
Category = get_model("catalogue", "Category")
ProductImage = get_model("catalogue", "ProductImage")
ProductCategory = get_model("catalogue", "ProductCategory")
ProductClass = get_model("catalogue", "ProductClass")
StockRecord = get_model("partner", "StockRecord")
StockAlert = get_model("partner", "StockAlert")
Partner = get_model("partner", "Partner")
AttributeOptionGroup = get_model("catalogue", "AttributeOptionGroup")
Option = get_model("catalogue", "Option")


class ReadOnlyUpdateViewMixin:
    readonly_title_prefix = _("View")
    add_permission_codename = None

    def is_creating(self):
        # self.creating is only set in get_object(), which runs after post()
        return getattr(self, "creating", False) or (
            self.add_permission_codename is not None and "pk" not in self.kwargs
        )

    def get_readonly_status(self):
        user = self.request.user
        if user.is_superuser or user.has_perm("partner.dashboard_access"):
            return False
        if self.is_creating():
            return not user.has_perm(self.add_permission_codename)
        return not user.has_perm(self.change_permission_codename)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        readonly = self.get_readonly_status()
        ctx["readonly"] = readonly
        if readonly:
            if "title" in ctx:
                ctx["title"] = f"{self.readonly_title_prefix} {ctx['title']}"

            # Handle form in context
            if "form" in ctx:
                for field in ctx["form"].fields.values():
                    field.disabled = True

            # Handle formsets if they exist in view
            if hasattr(self, "formsets"):
                for ctx_name in self.formsets:
                    if ctx_name in ctx:
                        for form in ctx[ctx_name]:
                            for field in form.fields.values():
                                field.disabled = True
        return ctx

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        if self.get_readonly_status():
            for field in form.fields.values():
                field.disabled = True
        return form

    def post(self, request, *args, **kwargs):
        if self.get_readonly_status():
            messages.error(request, _("You do not have permission to edit this."))
            return redirect(request.path)
        return super().post(request, *args, **kwargs)


class ProductListView(
    ProductBulkActionMixin, PartnerProductFilterMixin, SingleTableView
):
    """
    Dashboard view of the product list.
    Supports the permission-based dashboard.
    """

    template_name = "oscar/dashboard/catalogue/product_list.html"
    model = Product
    form_class = ProductSearchForm
    productclass_form_class = ProductClassSelectForm
    table_class = ProductTable
    context_table_name = "products"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["form"] = self.form
        ctx["productclass_form"] = self.productclass_form_class()
        ctx["has_products"] = self.get_queryset().exists()
        return ctx

    def get_description(self, form):
        if form.is_valid() and any(form.cleaned_data.values()):
            return _("Product search results")
        return _("Products")

    def get_table(self, **kwargs):
        if "recently_edited" in self.request.GET:
            kwargs.update(dict(orderable=False))

        table = super().get_table(**kwargs)
        table.caption = self.get_description(self.form)
        return table

    def get_table_pagination(self, table):
        return dict(per_page=settings.OSCAR_DASHBOARD_ITEMS_PER_PAGE)

    def get_queryset(self):
        """
        Build the queryset for this list
        """
        queryset = Product.objects.browsable_dashboard().base_queryset()
        queryset = self.filter_queryset(queryset)
        queryset = self.apply_search(queryset)
        return queryset

    def apply_search(self, queryset):
        """
        Search through the filtered queryset.

        We must make sure that we don't return search results that the user is not allowed
        to see (see filter_queryset).
        """
        self.form = self.form_class(self.request.GET)

        if not self.form.is_valid():
            return queryset

        data = self.form.cleaned_data

        upc = data.get("upc")
        if upc:
            # Filter the queryset by upc
            # For usability reasons, we first look at exact matches and only return
            # them if there are any. Otherwise we return all results
            # that contain the UPC.

            # Look up all matches (child products, products not allowed to access) ...
            matches_upc = Product.objects.filter(
                Q(upc__iexact=upc) | Q(children__upc__iexact=upc)
            )

            # ... and use that to pick all standalone or parent products that the user is
            # allowed to access.
            qs_match = queryset.filter(
                Q(id__in=matches_upc.values("id"))
                | Q(id__in=matches_upc.values("parent_id"))
            )

            if qs_match.exists():
                # If there's a direct UPC match, return just that.
                queryset = qs_match
            else:
                # No direct UPC match. Let's try the same with an icontains search.
                matches_upc = Product.objects.filter(
                    Q(upc__icontains=upc) | Q(children__upc__icontains=upc)
                )
                queryset = queryset.filter(
                    Q(id__in=matches_upc.values("id"))
                    | Q(id__in=matches_upc.values("parent_id"))
                )

        title = data.get("title")
        if title:
            queryset = queryset.filter(
                Q(title__icontains=title) | Q(children__title__icontains=title)
            )

        return queryset.distinct()


class ProductBulkActionConfirmView(IntermediateBulkActionView):
    """Confirmation view for two-step bulk actions on child products."""

    intermediate_actions = ProductBulkActionMixin.intermediate_actions

    max_displayable_products = (
        settings.OSCAR_PRODUCT_BULK_ACTION_MAX_DISPLAYABLE_PRODUCTS
    )

    def get_cancel_url(self):
        return reverse("dashboard:catalogue-product-list")

    def get_success_url(self):
        return reverse("dashboard:catalogue-product-list")

    def get_list_view_class(self):
        return get_class("dashboard.catalogue.views", "ProductListView")

    def _get_selected_pks(self):
        """The selected products as a subquery, never as a list of ids."""
        return self.get_selection_queryset().order_by().values("pk")

    def _get_action(self):
        return self.intermediate_actions.get(self._action)

    def _is_structure_supported(self, structure):
        action = self._get_action()
        return (
            action.supported_structures is None
            or structure in action.supported_structures
        )

    def get_selectable_queryset(self):
        """Products that the user can select for this action."""
        if not hasattr(self, "_selectable_qs"):
            action = self._get_action()
            selected = self._get_selected_pks()
            qs = Product.objects.filter(Q(pk__in=selected) | Q(parent_id__in=selected))
            if not self.request.user.is_staff:
                # Variants stocked by another partner must never be selectable.
                qs = qs.filter(
                    partner_product_visibility_q(self.request.user)
                ).distinct()
            if action.supported_structures is not None:
                qs = qs.filter(structure__in=action.supported_structures)
            self._selectable_qs = action.filter_products_queryset(qs)
        return self._selectable_qs

    def _annotate_stockrecords_and_cheapest_price(
        self, qs, stockrecord_relation="stockrecords"
    ):
        cheapest_sr = StockRecord.objects.filter(product=OuterRef("pk"))
        stockrecord_count_filter = Q()
        if not self.request.user.is_staff:
            cheapest_sr = cheapest_sr.filter(partner__users__pk=self.request.user.pk)
            stockrecord_count_filter = Q(
                **{
                    "%s__partner__users__pk"
                    % stockrecord_relation: self.request.user.pk
                }
            )
        cheapest_sr = cheapest_sr.order_by("price")
        return qs.annotate(
            cheapest_price=Subquery(cheapest_sr.values("price")[:1]),
            cheapest_price_currency=Subquery(cheapest_sr.values("price_currency")[:1]),
            stockrecord_count=Count(
                stockrecord_relation, filter=stockrecord_count_filter, distinct=True
            ),
        )

    def get_parent_queryset(self):
        """Parent products to show as group headers."""
        selectable_qs = self.get_selectable_queryset()
        parent_selectable = self._is_structure_supported(Product.PARENT)
        children_selectable = self._is_structure_supported(Product.CHILD)

        base = Product.objects.filter(
            pk__in=self._get_selected_pks(), structure=Product.PARENT
        )
        if not parent_selectable and not children_selectable:
            base = base.none()
        elif not parent_selectable:
            # Only show parents that have selectable children
            base = base.filter(children__in=selectable_qs)

        return self._annotate_stockrecords_and_cheapest_price(
            base, stockrecord_relation="children__stockrecords"
        ).distinct()

    def get_standalone_queryset(self):
        """Standalone products from the original selection that are selectable."""
        return self._annotate_stockrecords_and_cheapest_price(
            self.get_selectable_queryset().filter(
                pk__in=self._get_selected_pks(), structure=Product.STANDALONE
            )
        )

    def get_form_kwargs(self):
        return {
            **super().get_form_kwargs(),
            "products_queryset": self.get_selectable_queryset(),
            "user": self.request.user,
            "can_display_products": self.can_display_products(),
        }

    def get_objects(self, form):
        cd = form.cleaned_data
        qs = self.get_selectable_queryset()
        # build a filter instead of a list of ids, a type can hold any number
        selected = Q(
            pk__in=cd.get("selected_products", Product.objects.none()).values("pk")
        )
        if cd.get("select_all_parents"):
            selected |= Q(structure=Product.PARENT)
        if cd.get("select_all_children"):
            selected |= Q(structure=Product.CHILD)
        if cd.get("select_all_standalones"):
            selected |= Q(structure=Product.STANDALONE)
        return qs.filter(selected)

    def get_structure_counts(self):
        if not hasattr(self, "_structure_counts"):
            self._structure_counts = self._count_structures()
        return self._structure_counts

    def get_displayable_count(self):
        """The number of products the table would show."""
        standalone_count, parent_count, child_count = self.get_structure_counts()
        children_selectable = self._is_structure_supported(Product.CHILD)
        return (
            standalone_count
            + parent_count
            + (child_count if children_selectable else 0)
        )

    def can_display_products(self):
        """
        Whether the products are listed one by one. A larger selection only
        offers to select products by type.
        """
        return self.get_displayable_count() <= self.max_displayable_products

    def _count_structures(self):
        """
        Return (standalone_count, parent_count, child_count) for the selectable queryset.

        Counted with separate .count() calls to avoid GROUP BY miscount when the
        queryset has JOIN fan-out (e.g. filter(stockrecords__isnull=False)).
        """
        qs = self.get_selectable_queryset()
        return (
            qs.filter(structure=Product.STANDALONE).count(),
            qs.filter(structure=Product.PARENT).count(),
            qs.filter(structure=Product.CHILD).count(),
        )

    def build_display_rows(self, parent_selectable, children_selectable):
        """
        Build the list of table rows and count how many selectable products
        were included.
        """
        children_qs = self._annotate_stockrecords_and_cheapest_price(
            self.get_selectable_queryset().filter(structure=Product.CHILD)
        )
        parents = self.get_parent_queryset().prefetch_related(
            Prefetch("children", queryset=children_qs)
        )
        standalone = self.get_standalone_queryset()

        display_rows = []
        displayed = 0
        selectable_displayed = 0
        max_display = self.max_displayable_products

        for product in standalone:
            if displayed >= max_display:
                break
            display_rows.append(
                {
                    "selectable": True,
                    "product": product,
                    "is_group_header": False,
                    "indent": False,
                }
            )
            displayed += 1
            selectable_displayed += 1

        for parent in parents:
            if displayed >= max_display:
                break
            children = list(parent.children.all())
            parent_row = {
                "selectable": parent_selectable,
                "product": parent,
                "is_group_header": True,
                "children": children,
                "children_selectable": children_selectable,
                "children_shown": False,
            }
            display_rows.append(parent_row)
            displayed += 1
            if parent_selectable:
                selectable_displayed += 1
            if children_selectable:
                for child in children:
                    if displayed >= max_display:
                        break
                    display_rows.append(
                        {
                            "selectable": True,
                            "product": child,
                            "is_group_header": False,
                            "indent": True,
                        }
                    )
                    displayed += 1
                    selectable_displayed += 1
                    parent_row["children_shown"] = True

        return display_rows, selectable_displayed

    def get_context_data(self, form=None, **kwargs):
        standalone_selectable = self._is_structure_supported(Product.STANDALONE)
        parent_selectable = self._is_structure_supported(Product.PARENT)
        children_selectable = self._is_structure_supported(Product.CHILD)

        standalone_count, parent_count, child_count = self.get_structure_counts()
        total_displayable = self.get_displayable_count()

        if self.can_display_products():
            display_rows, selectable_displayed = self.build_display_rows(
                parent_selectable, children_selectable
            )
        else:
            # too many to list, the products are selected by type
            display_rows, selectable_displayed = [], 0
        hidden_count = max(0, total_displayable - selectable_displayed)

        context = super().get_context_data(
            form=form,
            display_rows=display_rows,
            standalone_selectable=standalone_selectable,
            parent_selectable=parent_selectable,
            children_selectable=children_selectable,
            standalone_count=standalone_count,
            parent_count=parent_count,
            child_count=child_count,
            hidden_count=hidden_count,
            can_display_products=self.can_display_products(),
            displayable_count=total_displayable,
            max_displayable_products=self.max_displayable_products,
            **kwargs,
        )
        context["has_extra_fields"] = any(
            not field.field.widget.is_hidden and field.name != "selected_products"
            for field in context["form"]
        )
        return context


class ProductCreateRedirectView(generic.RedirectView):
    permanent = False
    productclass_form_class = ProductClassSelectForm

    def get_product_create_url(self, product_class):
        """Allow site to provide custom URL"""
        return reverse(
            "dashboard:catalogue-product-create",
            kwargs={"product_class_slug": product_class.slug},
        )

    def get_invalid_product_class_url(self):
        messages.error(self.request, _("Please choose a product type"))
        return reverse("dashboard:catalogue-product-list")

    def get_redirect_url(self, *args, **kwargs):
        form = self.productclass_form_class(self.request.GET)
        if form.is_valid():
            product_class = form.cleaned_data["product_class"]
            return self.get_product_create_url(product_class)

        else:
            return self.get_invalid_product_class_url()


class ProductCreateUpdateView(
    ReadOnlyUpdateViewMixin, PartnerProductFilterMixin, generic.UpdateView
):
    change_permission_codename = "catalogue.change_product"
    add_permission_codename = "catalogue.add_product"
    """
    Dashboard view that is can both create and update products of all kinds.
    It can be used in three different ways, each of them with a unique URL
    pattern:
    - When creating a new standalone product, this view is called with the
      desired product class
    - When editing an existing product, this view is called with the product's
      primary key. If the product is a child product, the template considerably
      reduces the available form fields.
    - When creating a new child product, this view is called with the parent's
      primary key.

    Supports the permission-based dashboard.
    """

    template_name = "oscar/dashboard/catalogue/product_update.html"
    model = Product
    context_object_name = "product"

    form_class = ProductForm
    category_formset = ProductCategoryFormSet
    image_formset = ProductImageFormSet
    recommendations_formset = ProductRecommendationFormSet
    stockrecord_formset = StockRecordFormSet

    creating = False
    parent = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.formsets = {
            "category_formset": self.category_formset,
            "image_formset": self.image_formset,
            "recommended_formset": self.recommendations_formset,
            "stockrecord_formset": self.stockrecord_formset,
        }

    def dispatch(self, request, *args, **kwargs):
        resp = super().dispatch(request, *args, **kwargs)
        return self.check_objects_or_redirect() or resp

    def check_objects_or_redirect(self):
        """
        Allows checking the objects fetched by get_object and redirect
        if they don't satisfy our needs.
        Is used to redirect when create a new variant and the specified
        parent product can't actually be turned into a parent product.
        """
        if self.creating and self.parent is not None:
            is_valid, reason = self.parent.can_be_parent(give_reason=True)
            if not is_valid:
                messages.error(self.request, reason)
                return redirect("dashboard:catalogue-product-list")

    def get_queryset(self):
        """
        Filter products that the user doesn't have permission to update
        """
        return self.filter_queryset(Product.objects.all())

    def get_object(self, queryset=None):
        """
        This parts allows generic.UpdateView to handle creating products as
        well. The only distinction between an UpdateView and a CreateView
        is that self.object is None. We emulate this behavior.

        This method is also responsible for setting self.product_class and
        self.parent.
        """
        self.creating = "pk" not in self.kwargs
        if self.creating:
            # Specifying a parent product is only done when creating a child
            # product.
            parent_pk = self.kwargs.get("parent_pk")
            if parent_pk is None:
                self.parent = None
                # A product class needs to be specified when creating a
                # standalone product.
                product_class_slug = self.kwargs.get("product_class_slug")
                self.product_class = get_object_or_404(
                    ProductClass, slug=product_class_slug
                )
            else:
                self.parent = get_object_or_404(Product, pk=parent_pk)
                self.product_class = self.parent.product_class

            return None  # success
        else:
            product = super().get_object(queryset)
            self.product_class = product.get_product_class()
            self.parent = product.parent
            return product

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["product_class"] = self.product_class
        ctx["parent"] = self.parent
        ctx["title"] = self.get_page_title()
        if ctx.get("readonly"):
            ctx["title"] = f"{self.readonly_title_prefix} {ctx['title']}"

        for ctx_name, formset_class in self.formsets.items():
            if ctx_name not in ctx:
                ctx[ctx_name] = formset_class(
                    self.product_class, self.request.user, instance=self.object
                )
        self.add_variant_axes_context(ctx)
        return ctx

    def add_variant_axes_context(self, ctx):
        """
        Add the children of the product for the variants tab as
        ``children_with_variants``. For a parent with variant axes, also add
        the axes as ``variant_axes``, why its children cannot be told apart as
        ``variant_axes_problems``, whether the product page is affected by it as
        ``variant_axes_page_affected``, and give every child the ``variant_values``
        it has for them and a ``variant_problem`` flag.
        """
        product = self.object
        if product is None or not product.pk:
            ctx["children_with_variants"] = []
            return

        children = product.children.all()
        ctx["children_with_variants"] = children
        if not product.is_parent:
            return
        variant_axes = product.get_variant_axes(children=children)
        if variant_axes is None:
            return

        values = {child.pk: child_values for child, child_values in variant_axes.rows}
        problem_ids = variant_axes.problem_child_ids
        children = list(children)
        for child in children:
            child.variant_values = values[child.pk]
            child.variant_problem = child.pk in problem_ids
        ctx["variant_axes"] = variant_axes.attributes
        ctx["variant_axes_problems"] = variant_axes.errors
        ctx["children_with_variants"] = children
        # Only variants that are public count on the product page
        public_variant_axes = product.get_variant_axes()
        ctx["variant_axes_page_affected"] = bool(public_variant_axes.rows) and (
            not public_variant_axes.is_valid
        )

    def get_page_title(self):
        if self.creating:
            if self.parent is None:
                return _("Create new %(product_class)s product") % {
                    "product_class": self.product_class.name
                }
            else:
                return _("Create new variant of %(parent_product)s") % {
                    "parent_product": self.parent.title
                }
        else:
            if self.object.title or not self.parent:
                return self.object.title
            else:
                return _("Editing variant of %(parent_product)s") % {
                    "parent_product": self.parent.title
                }

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["product_class"] = self.product_class
        kwargs["parent"] = self.parent
        return kwargs

    def process_all_forms(self, form):
        """
        Short-circuits the regular logic to have one place to have our
        logic to check all forms
        """
        # Need to create the product here because the inline forms need it
        # can't use commit=False because ProductForm does not support it
        if self.creating and form.is_valid():
            self.object = form.save()

        formsets = {}
        for ctx_name, formset_class in self.formsets.items():
            formsets[ctx_name] = formset_class(
                self.product_class,
                self.request.user,
                self.request.POST,
                self.request.FILES,
                instance=self.object,
            )

        is_valid = form.is_valid() and all(
            [formset.is_valid() for formset in formsets.values()]
        )

        cross_form_validation_result = self.clean(form, formsets)
        if is_valid and cross_form_validation_result:
            return self.forms_valid(form, formsets)
        else:
            return self.forms_invalid(form, formsets)

    # form_valid and form_invalid are called depending on the validation result
    # of just the product form and redisplay the form respectively return a
    # redirect to the success URL. In both cases we need to check our formsets
    # as well, so both methods do the same. process_all_forms then calls
    # forms_valid or forms_invalid respectively, which do the redisplay or
    # redirect.
    form_valid = form_invalid = process_all_forms

    # pylint: disable=unused-argument
    def clean(self, form, formsets):
        """
        Perform any cross-form/formset validation. If there are errors, attach
        errors to a form or a form field so that they are displayed to the user
        and return False. If everything is valid, return True. This method will
        be called regardless of whether the individual forms are valid.
        """
        return True

    def forms_valid(self, form, formsets):
        """
        Save all changes and display a success url.
        When creating the first child product, this method also sets the new
        parent's structure accordingly.
        """
        if self.creating:
            self.handle_adding_child(self.parent)
        else:
            # a just created product was already saved in process_all_forms()
            self.object = form.save()

        # Save formsets
        for formset in formsets.values():
            formset.save()

        for idx, image in enumerate(self.object.images.all()):
            image.display_order = idx
            image.save()

        self.warn_about_variant_axes()

        return HttpResponseRedirect(self.get_success_url())

    def warn_about_variant_axes(self):
        """
        Tell the user when the children of a parent with variant axes can not
        be told apart yet, because a child has no value for an axis or two
        children have the same values. Until that is fixed, the product page
        keeps showing a single select of children.
        """
        parent = self.object if self.object.is_parent else self.object.parent
        if parent is None:
            return
        variant_axes = parent.get_variant_axes()
        if variant_axes is None or not variant_axes.errors:
            return
        messages.warning(
            self.request,
            _(
                "The child products of %(title)s cannot be told apart by their "
                "variant axes yet: %(problems)s. Until then customers see a "
                "single selection of child products."
            )
            % {
                "title": parent.get_title(),
                "problems": "; ".join(str(error) for error in variant_axes.errors[:5]),
            },
        )

    def handle_adding_child(self, parent):
        """
        When creating the first child product, the parent product needs
        to be implicitly converted from a standalone product to a
        parent product.
        """
        # ProductForm eagerly sets the future parent's structure to PARENT to
        # pass validation, but it's not persisted in the database. We ensure
        # it's persisted by calling save()
        if parent is not None:
            parent.structure = Product.PARENT
            parent.save()

    def forms_invalid(self, form, formsets):
        # delete the temporary product again
        if self.creating and self.object and self.object.pk is not None:
            self.object.delete()
            self.object = None

        messages.error(
            self.request,
            _("Your submitted data was not valid - please correct the errors below"),
        )
        ctx = self.get_context_data(form=form, **formsets)
        return self.render_to_response(ctx)

    def get_url_with_querystring(self, url):
        url_parts = [url]
        if self.request.GET.urlencode():
            url_parts += [self.request.GET.urlencode()]
        return "?".join(url_parts)

    def get_success_url(self):
        """
        Renders a success message and redirects depending on the button:
        - Standard case is pressing "Save"; redirects to the product list
        - When "Save and continue" is pressed, we stay on the same page
        - When "Create (another) child product" is pressed, it redirects
          to a new product creation page
        """
        msg = render_to_string(
            "oscar/dashboard/catalogue/messages/product_saved.html",
            {
                "product": self.object,
                "creating": self.creating,
                "request": self.request,
            },
        )
        messages.success(self.request, msg, extra_tags="safe noicon")

        action = self.request.POST.get("action")
        if action == "continue":
            url = reverse("dashboard:catalogue-product", kwargs={"pk": self.object.id})
        elif action == "create-another-child" and self.parent:
            url = reverse(
                "dashboard:catalogue-product-create-child",
                kwargs={"parent_pk": self.parent.pk},
            )
        elif action == "create-child":
            url = reverse(
                "dashboard:catalogue-product-create-child",
                kwargs={"parent_pk": self.object.pk},
            )
        else:
            url = reverse("dashboard:catalogue-product-list")
        return self.get_url_with_querystring(url)


class ProductDeleteView(PartnerProductFilterMixin, generic.DeleteView):
    """
    Dashboard view to delete a product. Has special logic for deleting the
    last child product.
    Supports the permission-based dashboard.
    """

    template_name = "oscar/dashboard/catalogue/product_delete.html"
    model = Product
    context_object_name = "product"

    def get_queryset(self):
        """
        Filter products that the user doesn't have permission to update
        """
        return self.filter_queryset(Product.objects.all())

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        if self.object.is_child:
            ctx["title"] = _("Delete product variant?")
        else:
            ctx["title"] = _("Delete product?")
        return ctx

    def post(self, request, *args, **kwargs):
        return self.delete(request, *args, **kwargs)

    def delete(self, request, *args, **kwargs):
        # We override the core delete method and don't call super in order to
        # apply more sophisticated logic around handling child products.
        # Calling super makes it difficult to test if the product being deleted
        # is the last child.

        self.object = self.get_object()

        # Before performing the delete, record whether this product is the last
        # child.
        is_last_child = False
        if self.object.is_child:
            parent = self.object.parent
            is_last_child = parent.children.count() == 1

        # This also deletes any child products.
        self.object.delete()

        # If the product being deleted is the last child, then pass control
        # to a method than can adjust the parent itself.
        if is_last_child:
            self.handle_deleting_last_child(parent)

        return HttpResponseRedirect(self.get_success_url())

    def handle_deleting_last_child(self, parent):
        # If the last child product is deleted, this view defaults to turning
        # the parent product into a standalone product. While this is
        # appropriate for many scenarios, it is intentionally easily
        # overridable and not automatically done in e.g. a Product's delete()
        # method as it is more a UX helper than hard business logic.
        parent.structure = parent.STANDALONE
        parent.save()

    def get_success_url(self):
        """
        When deleting child products, this view redirects to editing the
        parent product. When deleting any other product, it redirects to the
        product list view.
        """
        if self.object.is_child:
            msg = _("Deleted product variant '%s'") % self.object.get_title()
            messages.success(self.request, msg)
            return reverse(
                "dashboard:catalogue-product", kwargs={"pk": self.object.parent_id}
            )
        else:
            msg = _("Deleted product '%s'") % self.object.title
            messages.success(self.request, msg)
            return reverse("dashboard:catalogue-product-list")


class StockAlertListView(generic.ListView):
    template_name = "oscar/dashboard/catalogue/stockalert_list.html"
    model = StockAlert
    context_object_name = "alerts"
    paginate_by = settings.OSCAR_STOCK_ALERTS_PER_PAGE

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["form"] = self.form
        ctx["description"] = self.description
        return ctx

    def get_queryset(self):
        if "status" in self.request.GET:
            self.form = StockAlertSearchForm(self.request.GET)
            if self.form.is_valid():
                status = self.form.cleaned_data["status"]
                self.description = _('Alerts with status "%s"') % status
                return self.model.objects.filter(status=status)
        else:
            self.description = _("All alerts")
            self.form = StockAlertSearchForm()
        return self.model.objects.all()


class CategoryListView(CategoryBulkActionMixin, SingleTableView):
    template_name = "oscar/dashboard/catalogue/category_list.html"
    model = Category
    table_class = CategoryTable
    form_class = CategorySearchForm
    context_table_name = "categories"

    def get_queryset(self):
        self.form = self.form_class(self.request.GET)

        if self.form.is_valid():
            name = self.form.cleaned_data.get("name")
            if name:
                queryset = Category.objects.filter(Q(name__icontains=name))
                return queryset.distinct()

        return Category.get_root_nodes()

    def get_context_data(self, *args, **kwargs):
        ctx = super().get_context_data(*args, **kwargs)
        ctx["form"] = self.form
        ctx["child_categories"] = Category.get_root_nodes()
        return ctx


class CategoryDetailListView(
    CategoryBulkActionMixin, SingleTableMixin, generic.DetailView
):
    template_name = "oscar/dashboard/catalogue/category_list.html"
    model = Category
    context_object_name = "category"
    table_class = CategoryTable
    context_table_name = "categories"

    def get_table_data(self):
        return self.object.get_children()

    def get_context_data(self, *args, **kwargs):
        ctx = super().get_context_data(*args, **kwargs)
        ctx["form"] = CategorySearchForm()
        ctx["child_categories"] = self.object.get_children()
        ctx["ancestors"] = self.object.get_ancestors_and_self()
        return ctx


class CategoryListMixin(object):
    def get_success_url(self):
        parent = self.object.get_parent(update=True)
        if parent is None:
            return reverse("dashboard:catalogue-category-list")
        else:
            return reverse(
                "dashboard:catalogue-category-detail-list", args=(parent.pk,)
            )


class CategoryCreateView(CategoryListMixin, generic.CreateView):
    template_name = "oscar/dashboard/catalogue/category_form.html"
    model = Category
    form_class = CategoryForm

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["title"] = _("Add a new category")
        return ctx

    def get_success_url(self):
        messages.info(self.request, _("Category created successfully"))
        return super().get_success_url()

    def get_initial(self):
        # set child category if set in the URL kwargs
        initial = super().get_initial()
        if "parent" in self.kwargs:
            initial["_ref_node_id"] = self.kwargs["parent"]
        return initial


class CategoryUpdateView(
    ReadOnlyUpdateViewMixin, CategoryListMixin, generic.UpdateView
):
    change_permission_codename = "catalogue.change_category"
    template_name = "oscar/dashboard/catalogue/category_form.html"
    model = Category
    form_class = CategoryForm

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["title"] = _("Update category '%s'") % self.object.name
        if ctx.get("readonly"):
            ctx["title"] = f"{self.readonly_title_prefix} {ctx['title']}"
        return ctx

    def get_success_url(self):
        messages.info(self.request, _("Category updated successfully"))
        action = self.request.POST.get("action")
        if action == "continue":
            return reverse(
                "dashboard:catalogue-category-update", kwargs={"pk": self.object.id}
            )
        return super().get_success_url()


class CategoryDeleteView(CategoryListMixin, generic.DeleteView):
    template_name = "oscar/dashboard/catalogue/category_delete.html"
    model = Category

    def get_context_data(self, *args, **kwargs):
        ctx = super().get_context_data(*args, **kwargs)
        ctx["parent"] = self.object.get_parent()
        return ctx

    def get_success_url(self):
        messages.info(self.request, _("Category deleted successfully"))
        return super().get_success_url()


class ProductLookupView(ObjectLookupView):
    model = Product

    def get_queryset(self):
        return self.model.objects.browsable().all()

    def lookup_filter(self, qs, term):
        return qs.filter(Q(title__icontains=term) | Q(parent__title__icontains=term))


class ProductClassCreateUpdateView(generic.UpdateView):
    template_name = "oscar/dashboard/catalogue/product_class_form.html"
    model = ProductClass
    form_class = ProductClassForm
    product_attributes_formset = ProductAttributesFormSet

    def process_all_forms(self, form):
        """
        This validates both the ProductClass form and the
        ProductClassAttributes formset at once
        making it possible to display all their errors at once.
        """
        # pylint: disable=no-member
        if self.creating and form.is_valid():
            # the object will be needed by the product_attributes_formset
            self.object = form.save(commit=False)

        attributes_formset = self.product_attributes_formset(
            self.request.POST, self.request.FILES, instance=self.object
        )

        is_valid = form.is_valid() and attributes_formset.is_valid()

        if is_valid:
            return self.forms_valid(form, attributes_formset)
        else:
            return self.forms_invalid(form, attributes_formset)

    def forms_valid(self, form, attributes_formset):
        form.save()
        attributes_formset.save()

        return HttpResponseRedirect(self.get_success_url())

    def forms_invalid(self, form, attributes_formset):
        messages.error(
            self.request,
            _("Your submitted data was not valid - please correct the errors below"),
        )
        ctx = self.get_context_data(form=form, attributes_formset=attributes_formset)
        return self.render_to_response(ctx)

    # form_valid and form_invalid are called depending on the validation result
    # of just the product class form, and return a redirect to the success URL
    # or redisplay the form, respectively. In both cases we need to check our
    # formsets as well, so both methods do the same. process_all_forms then
    # calls forms_valid or forms_invalid respectively, which do the redisplay
    # or redirect.
    form_valid = form_invalid = process_all_forms

    def get_context_data(self, *args, **kwargs):
        ctx = super().get_context_data(*args, **kwargs)

        if "attributes_formset" not in ctx:
            ctx["attributes_formset"] = self.product_attributes_formset(
                instance=self.object
            )

        # pylint: disable=no-member
        ctx["title"] = self.get_title()

        return ctx


class ProductClassCreateView(ProductClassCreateUpdateView):
    creating = True

    def get_object(self, queryset=None):
        return None

    def get_title(self):
        return _("Add a new product type")

    def get_success_url(self):
        messages.info(self.request, _("Product type created successfully"))
        return reverse("dashboard:catalogue-class-list")


class ProductClassUpdateView(ReadOnlyUpdateViewMixin, ProductClassCreateUpdateView):
    change_permission_codename = "catalogue.change_productclass"
    creating = False

    def get_title(self):
        return _("Update product type '%s'") % self.object.name

    def get_success_url(self):
        messages.info(self.request, _("Product type updated successfully"))
        return reverse("dashboard:catalogue-class-list")

    def get_object(self, queryset=None):
        product_class = get_object_or_404(ProductClass, pk=self.kwargs["pk"])
        return product_class


class ProductClassListView(generic.ListView):
    template_name = "oscar/dashboard/catalogue/product_class_list.html"
    context_object_name = "classes"
    model = ProductClass

    def get_context_data(self, *args, **kwargs):
        ctx = super().get_context_data(*args, **kwargs)
        ctx["title"] = _("Product Types")
        return ctx


class ProductClassDeleteView(generic.DeleteView):
    template_name = "oscar/dashboard/catalogue/product_class_delete.html"
    model = ProductClass
    form_class = ProductClassForm

    def get_context_data(self, *args, **kwargs):
        ctx = super().get_context_data(*args, **kwargs)
        ctx["title"] = _("Delete product type '%s'") % self.object.name
        product_count = self.object.products.count()

        if product_count > 0:
            ctx["disallow"] = True
            ctx["title"] = _("Unable to delete '%s'") % self.object.name
            messages.error(
                self.request,
                _("%i products are still assigned to this type") % product_count,
            )
        return ctx

    def get_success_url(self):
        messages.info(self.request, _("Product type deleted successfully"))
        return reverse("dashboard:catalogue-class-list")


class AttributeOptionGroupCreateUpdateView(generic.UpdateView):
    template_name = "oscar/dashboard/catalogue/attribute_option_group_form.html"
    model = AttributeOptionGroup
    form_class = AttributeOptionGroupForm
    attribute_option_formset = AttributeOptionFormSet

    def process_all_forms(self, form):
        """
        This validates both the AttributeOptionGroup form and the
        AttributeOptions formset at once making it possible to display all their
        errors at once.
        """
        # pylint: disable=# pylint: disable=no-member
        if self.creating and form.is_valid():
            # the object will be needed by the attribute_option_formset
            self.object = form.save(commit=False)

        attribute_option_formset = self.attribute_option_formset(
            self.request.POST, self.request.FILES, instance=self.object
        )

        is_valid = form.is_valid() and attribute_option_formset.is_valid()

        if is_valid:
            return self.forms_valid(form, attribute_option_formset)
        else:
            return self.forms_invalid(form, attribute_option_formset)

    # pylint: disable=no-member
    def forms_valid(self, form, attribute_option_formset):
        form.save()
        attribute_option_formset.save()
        if self.is_popup:
            return self.popup_response(form.instance)
        else:
            return HttpResponseRedirect(self.get_success_url())

    def forms_invalid(self, form, attribute_option_formset):
        messages.error(
            self.request,
            _("Your submitted data was not valid - please correct the errors below"),
        )
        ctx = self.get_context_data(
            form=form, attribute_option_formset=attribute_option_formset
        )
        return self.render_to_response(ctx)

    # form_valid and form_invalid are called depending on the validation result
    # of just the attribute option group form, and return a redirect to the
    # success URL or redisplay the form, respectively. In both cases we need to
    # check our formsets as well, so both methods do the same.
    # process_all_forms then calls forms_valid or forms_invalid respectively,
    # which do the redisplay or redirect.
    form_valid = form_invalid = process_all_forms

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.setdefault(
            "attribute_option_formset",
            self.attribute_option_formset(instance=self.object),
        )
        # pylint: disable=no-member
        ctx["title"] = self.get_title()
        return ctx

    def get_url_with_querystring(self, url):
        url_parts = [url]
        if self.request.GET.urlencode():
            url_parts += [self.request.GET.urlencode()]
        return "?".join(url_parts)


class AttributeOptionGroupCreateView(
    PopUpWindowCreateMixin, AttributeOptionGroupCreateUpdateView
):
    creating = True

    def get_object(self, queryset=None):
        return None

    def get_title(self):
        return _("Add a new Attribute Option Group")

    def get_success_url(self):
        self.add_success_message(_("Attribute Option Group created successfully"))
        url = reverse("dashboard:catalogue-attribute-option-group-list")
        return self.get_url_with_querystring(url)


class AttributeOptionGroupUpdateView(
    ReadOnlyUpdateViewMixin,
    PopUpWindowUpdateMixin,
    AttributeOptionGroupCreateUpdateView,
):
    change_permission_codename = "catalogue.change_attributeoptiongroup"
    creating = False

    def get_object(self, queryset=None):
        attribute_option_group = get_object_or_404(
            AttributeOptionGroup, pk=self.kwargs["pk"]
        )
        return attribute_option_group

    def get_title(self):
        return _("Update Attribute Option Group '%s'") % self.object.name

    def get_success_url(self):
        self.add_success_message(_("Attribute Option Group updated successfully"))
        url = reverse("dashboard:catalogue-attribute-option-group-list")
        return self.get_url_with_querystring(url)


class AttributeOptionGroupListView(SingleTableView):
    template_name = "oscar/dashboard/catalogue/attribute_option_group_list.html"
    model = AttributeOptionGroup
    table_class = AttributeOptionGroupTable
    context_table_name = "attribute_option_groups"

    def get_queryset(self):
        return super().get_queryset().prefetch_related("options")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["querystring"] = self.request.GET.urlencode()
        return ctx


class AttributeOptionGroupDeleteView(PopUpWindowDeleteMixin, generic.DeleteView):
    template_name = "oscar/dashboard/catalogue/attribute_option_group_delete.html"
    model = AttributeOptionGroup
    form_class = AttributeOptionGroupForm

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)

        ctx["title"] = _("Delete Attribute Option Group '%s'") % self.object.name

        product_attribute_count = self.object.product_attributes.count()
        if product_attribute_count > 0:
            ctx["disallow"] = True
            ctx["title"] = _("Unable to delete '%s'") % self.object.name
            messages.error(
                self.request,
                _(
                    "%i product attributes are still assigned to this attribute option group"
                )
                % product_attribute_count,
            )

        ctx["http_get_params"] = self.request.GET

        return ctx

    def get_url_with_querystring(self, url):
        url_parts = [url]
        http_post_params = self.request.POST.copy()
        try:
            del http_post_params["csrfmiddlewaretoken"]
        except KeyError:
            pass
        if http_post_params.urlencode():
            url_parts += [http_post_params.urlencode()]
        return "?".join(url_parts)

    def get_success_url(self):
        self.add_success_message(_("Attribute Option Group deleted successfully"))
        url = reverse("dashboard:catalogue-attribute-option-group-list")
        return self.get_url_with_querystring(url)


class OptionListView(SingleTableView):
    template_name = "oscar/dashboard/catalogue/option_list.html"
    model = Option
    table_class = OptionTable
    context_table_name = "options"


class OptionCreateUpdateView(generic.UpdateView):
    template_name = "oscar/dashboard/catalogue/option_form.html"
    model = Option
    form_class = OptionForm

    # pylint: disable=no-member
    def form_valid(self, form):
        self.object = form.save()
        if self.is_popup:
            return self.popup_response(form.instance)
        else:
            return HttpResponseRedirect(self.get_success_url())

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        # pylint: disable=no-member
        ctx["title"] = self.get_title()
        return ctx

    def form_invalid(self, form):
        messages.error(
            self.request,
            _("Your submitted data was not valid - please correct the errors below"),
        )
        return super().form_invalid(form)


class OptionCreateView(PopUpWindowCreateMixin, OptionCreateUpdateView):
    creating = True

    def get_object(self, queryset=None):
        return None

    def get_title(self):
        return _("Add a new Option")

    def get_success_url(self):
        self.add_success_message(_("Option created successfully"))
        return reverse("dashboard:catalogue-option-list")


class OptionUpdateView(
    ReadOnlyUpdateViewMixin, PopUpWindowUpdateMixin, OptionCreateUpdateView
):
    change_permission_codename = "catalogue.change_option"
    creating = False

    def get_object(self, queryset=None):
        attribute_option_group = get_object_or_404(Option, pk=self.kwargs["pk"])
        return attribute_option_group

    def get_title(self):
        return _("Update Option '%s'") % self.object.name

    def get_success_url(self):
        self.add_success_message(_("Option updated successfully"))
        return reverse("dashboard:catalogue-option-list")


class OptionDeleteView(PopUpWindowDeleteMixin, generic.DeleteView):
    template_name = "oscar/dashboard/catalogue/option_delete.html"
    model = Option

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)

        ctx["title"] = _("Delete Option '%s'") % self.object.name

        products = self.object.product_set.count()
        product_classes = self.object.productclass_set.count()
        if any([products, product_classes]):
            ctx["disallow"] = True
            ctx["title"] = _("Unable to delete '%s'") % self.object.name
            if products:
                messages.error(
                    self.request,
                    _("%i products are still assigned to this option") % products,
                )
            if product_classes:
                messages.error(
                    self.request,
                    _("%i product classes are still assigned to this option")
                    % product_classes,
                )

        return ctx

    def get_success_url(self):
        self.add_success_message(_("Option deleted successfully"))
        return reverse("dashboard:catalogue-option-list")
