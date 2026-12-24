from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from apps.accounts.models import Site, User, UserRole


class SiteSummarySerializer(serializers.ModelSerializer):
    isActive = serializers.BooleanField(source="is_active", read_only=True)

    class Meta:
        model = Site
        fields = ("id", "name", "isActive")


class ManagedUserSerializer(serializers.ModelSerializer):
    firstName = serializers.CharField(source="first_name", read_only=True)
    lastName = serializers.CharField(source="last_name", read_only=True)
    roleLabel = serializers.CharField(source="get_role_display", read_only=True)
    isActive = serializers.BooleanField(source="is_active", read_only=True)
    lastLogin = serializers.DateTimeField(source="last_login", read_only=True)
    dateJoined = serializers.DateTimeField(source="date_joined", read_only=True)
    sites = SiteSummarySerializer(many=True, read_only=True)

    class Meta:
        model = User
        fields = (
            "id",
            "username",
            "email",
            "firstName",
            "lastName",
            "role",
            "roleLabel",
            "sites",
            "isActive",
            "lastLogin",
            "dateJoined",
        )


class UserWriteSerializer(serializers.Serializer):
    username = serializers.CharField(
        max_length=150,
        validators=[UnicodeUsernameValidator()],
    )
    email = serializers.EmailField(max_length=254, allow_blank=True, required=False)
    firstName = serializers.CharField(max_length=150, required=False)
    lastName = serializers.CharField(max_length=150, required=False)
    role = serializers.ChoiceField(choices=UserRole.choices)
    siteIds = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
    )
    isActive = serializers.BooleanField(required=False)
    password = serializers.CharField(
        max_length=1024,
        required=False,
        trim_whitespace=False,
        write_only=True,
    )
    passwordConfirmation = serializers.CharField(
        max_length=1024,
        required=False,
        trim_whitespace=False,
        write_only=True,
    )

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        if self.instance is None:
            self.fields["password"].required = True
            self.fields["passwordConfirmation"].required = True

    def validate_username(self, value: str) -> str:
        users = User.objects.filter(username__iexact=value)
        if self.instance is not None:
            users = users.exclude(pk=self.instance.pk)
        if users.exists():
            raise serializers.ValidationError(
                "A user with this username already exists."
            )
        return value

    def validate_email(self, value: str) -> str:
        if value:
            users = User.objects.filter(email__iexact=value)
            if self.instance is not None:
                users = users.exclude(pk=self.instance.pk)
            if users.exists():
                raise serializers.ValidationError(
                    "A user with this email address already exists."
                )
        return value

    def validate_siteIds(self, value: list[int]) -> list[int]:
        if len(set(value)) != len(value):
            raise serializers.ValidationError("Each site may only be selected once.")
        active_site_ids = set(
            Site.objects.filter(pk__in=value, is_active=True).values_list(
                "pk", flat=True
            )
        )
        if active_site_ids != set(value):
            raise serializers.ValidationError("Select only existing, active sites.")
        return value

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        password = attrs.get("password")
        confirmation = attrs.get("passwordConfirmation")
        if password is not None:
            if password != confirmation:
                raise serializers.ValidationError(
                    {"passwordConfirmation": "The passwords do not match."}
                )
            user = self.instance or User(
                username=str(attrs.get("username", "")),
                email=str(attrs.get("email", "")),
                first_name=str(attrs.get("firstName", "")),
                last_name=str(attrs.get("lastName", "")),
            )
            try:
                validate_password(str(password), user=user)
            except DjangoValidationError as error:
                raise serializers.ValidationError(
                    {"password": error.messages}
                ) from error
        elif confirmation is not None:
            raise serializers.ValidationError(
                {"password": "Provide a new password to confirm."}
            )

        request = self.context.get("request")
        if (
            self.instance is not None
            and attrs.get("isActive") is False
            and getattr(request, "user", None) is not None
            and request.user.pk == self.instance.pk
        ):
            raise serializers.ValidationError(
                {"isActive": "You cannot deactivate your own account."}
            )
        return attrs

    def create(self, validated_data: dict[str, object]) -> User:
        validated_data = dict(validated_data)
        password = str(validated_data.pop("password"))
        validated_data.pop("passwordConfirmation")
        site_ids = validated_data.pop("siteIds", [])
        is_active = validated_data.pop("isActive", True)
        user = User.objects.create_user(
            password=password,
            username=validated_data.pop("username"),
            email=validated_data.pop("email", ""),
            first_name=validated_data.pop("firstName", ""),
            last_name=validated_data.pop("lastName", ""),
            role=validated_data.pop("role"),
            is_active=is_active,
        )
        user.sites.set(site_ids)
        return user

    def update(self, instance: User, validated_data: dict[str, object]) -> User:
        validated_data = dict(validated_data)
        password = validated_data.pop("password", None)
        validated_data.pop("passwordConfirmation", None)
        site_ids = validated_data.pop("siteIds", None)
        field_names = {
            "username": "username",
            "email": "email",
            "firstName": "first_name",
            "lastName": "last_name",
            "role": "role",
            "isActive": "is_active",
        }
        for input_name, model_name in field_names.items():
            if input_name in validated_data:
                setattr(instance, model_name, validated_data[input_name])
        if password is not None:
            instance.set_password(str(password))
        instance.save()
        if site_ids is not None:
            instance.sites.set(site_ids)
        return instance
