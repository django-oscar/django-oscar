from django import forms
from django.contrib.auth.models import Permission
from django.contrib.auth.password_validation import validate_password
from django.utils.translation import gettext_lazy as _
from django.utils.translation import pgettext_lazy

from oscar.core.compat import existing_user_fields, get_user_model
from oscar.core.loading import get_class, get_model

User = get_user_model()
Partner = get_model("partner", "Partner")
PartnerAddress = get_model("partner", "PartnerAddress")
EmailUserCreationForm = get_class("customer.forms", "EmailUserCreationForm")


class PartnerSearchForm(forms.Form):
    name = forms.CharField(
        required=False, label=pgettext_lazy("Partner's name", "Name")
    )


def validate_partner_name_is_unique(name, partner=None):
    """
    Raise a ValidationError if another partner already has this name
    (case-insensitive, ignoring surrounding whitespace). Blank names are not
    checked, as Partner.name is optional.
    """
    name = name.strip()
    if not name:
        return name
    others = Partner.objects.filter(name__iexact=name)
    if partner is not None and partner.pk is not None:
        others = others.exclude(pk=partner.pk)
    if others.exists():
        raise forms.ValidationError(_("A partner with this name already exists."))
    return name


class PartnerCreateForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Partner.name is optional and that is okay. But if creating through
        # the dashboard, it seems sensible to enforce as it's the only field
        # in the form.
        self.fields["name"].required = True

    def clean_name(self):
        return validate_partner_name_is_unique(self.cleaned_data["name"], self.instance)

    class Meta:
        model = Partner
        fields = ("name",)


ROLE_CHOICES = (
    ("staff", _("Full dashboard access")),
    ("limited", _("Limited dashboard access")),
)


class NewUserForm(EmailUserCreationForm):
    role = forms.ChoiceField(
        choices=ROLE_CHOICES,
        widget=forms.RadioSelect,
        label=_("User role"),
        initial="limited",
    )

    def __init__(self, partner, *args, **kwargs):
        self.partner = partner
        super().__init__(host=None, *args, **kwargs)

    def save(self):
        role = self.cleaned_data.get("role", "limited")
        user = super().save(commit=False)
        user.is_staff = role == "staff"
        user.save()
        self.partner.users.add(user)
        if role == "limited":
            dashboard_access_perm = Permission.objects.get(
                codename="dashboard_access", content_type__app_label="partner"
            )
            user.user_permissions.add(dashboard_access_perm)
        return user

    class Meta:
        model = User
        fields = existing_user_fields(["first_name", "last_name", "email"]) + [
            "password1",
            "password2",
        ]


class ExistingUserForm(forms.ModelForm):
    """
    Slightly different form that makes
    * makes saving password optional
    * doesn't regenerate username
    * doesn't allow changing email till #668 is resolved
    """

    role = forms.ChoiceField(
        choices=ROLE_CHOICES, widget=forms.RadioSelect, label=_("User role")
    )
    password1 = forms.CharField(
        label=_("Password"), widget=forms.PasswordInput, required=False
    )
    password2 = forms.CharField(
        required=False, label=_("Confirm Password"), widget=forms.PasswordInput
    )

    def clean_password2(self):
        password1 = self.cleaned_data.get("password1", "")
        password2 = self.cleaned_data.get("password2", "")

        if password1 != password2:
            raise forms.ValidationError(_("The two password fields didn't match."))
        validate_password(password2, self.instance)
        return password2

    def __init__(self, *args, **kwargs):
        user = kwargs["instance"]
        role = "staff" if user.is_staff else "limited"
        kwargs.get("initial", {}).setdefault("role", role)
        super().__init__(*args, **kwargs)

    def save(self, commit=False):
        role = self.cleaned_data.get("role", "none")
        user = super().save(commit=False)
        user.is_staff = role == "staff"
        if self.cleaned_data["password1"]:
            user.set_password(self.cleaned_data["password1"])
        user.save()

        dashboard_perm = Permission.objects.get(
            codename="dashboard_access", content_type__app_label="partner"
        )
        user_has_perm = user.user_permissions.filter(pk=dashboard_perm.pk).exists()
        if role == "limited" and not user_has_perm:
            user.user_permissions.add(dashboard_perm)
        elif role == "staff" and user_has_perm:
            user.user_permissions.remove(dashboard_perm)
        return user

    class Meta:
        model = User
        fields = existing_user_fields(["first_name", "last_name"]) + [
            "password1",
            "password2",
        ]


class UserEmailForm(forms.Form):
    # We use a CharField so that a partial email address can be entered
    email = forms.CharField(label=_("Email address"), max_length=100)


class PartnerAddressForm(forms.ModelForm):
    name = forms.CharField(
        required=False, max_length=128, label=pgettext_lazy("Partner's name", "Name")
    )

    def clean_name(self):
        # The instance is the partner's address; exclude its partner.
        partner = getattr(self.instance, "partner", None)
        name = self.cleaned_data["name"].strip()
        # Keeping the current name is not a rename, so partners that already
        # share a name can still have their address edited.
        if partner is not None and name == partner.name:
            return name
        return validate_partner_name_is_unique(name, partner)

    class Meta:
        fields = (
            "name",
            "line1",
            "line2",
            "line3",
            "line4",
            "state",
            "postcode",
            "country",
        )
        model = PartnerAddress
