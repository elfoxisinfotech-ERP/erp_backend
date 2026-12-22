# app/config.py
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_base_config = SettingsConfigDict(
    env_file=".env",
    env_file_encoding="utf-8",
    env_ignore_empty=True,
    extra="ignore",
)


_POSTGRES_SSL_MODES = {
    "disable",
    "allow",
    "prefer",
    "require",
    "verify-ca",
    "verify-full",
}


class DatabaseSettings(BaseSettings):
    POSTGRES_SERVER: str
    POSTGRES_PORT: int
    POSTGRES_USER: str
    POSTGRES_PASSWORD: str
    POSTGRES_DB: str
    POSTGRES_ECHO: bool = False
    POSTGRES_SSL: str = "require"

    GARAGE_ENDPOINT_URL: str
    GARAGE_ACCESS_KEY: str
    GARAGE_SECRET_KEY: str
    GARAGE_BUCKET_NAME: str
    GARAGE_REGION_NAME: str

    model_config = _base_config

    @field_validator("POSTGRES_SSL")
    @classmethod
    def validate_postgres_ssl(cls, value: str) -> str:
        mode = value.strip().lower()
        if mode not in _POSTGRES_SSL_MODES:
            allowed = ", ".join(sorted(_POSTGRES_SSL_MODES))
            raise ValueError(f"POSTGRES_SSL must be one of: {allowed}")
        return mode

    @property
    def POSTGRES_URL(self) -> str:
        # asyncpg takes `ssl`, not libpq's `sslmode`.
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_SERVER}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
            f"?ssl={self.POSTGRES_SSL}"
        )




class CorsSettings(BaseSettings):
    CORS_ALLOWED_ORIGINS: str = (
        "http://localhost:5173,http://localhost:5174,http://localhost:1576,"
        "http://localhost:1577,http://localhost:4173,http://localhost:4174,"
    )

    model_config = _base_config

    @property
    def allowed_origins(self) -> list[str]:
        if not self.CORS_ALLOWED_ORIGINS:
            return []
        return [
            origin.strip()
            for origin in self.CORS_ALLOWED_ORIGINS.split(",")
            if origin.strip()
        ]


class AuthSettings(BaseSettings):
    JWT_SECRET: str = "dev-only-change-me"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    INVITE_EXPIRE_DAYS: int = 7
    PASSWORD_RESET_EXPIRE_MINUTES: int = 30
    REFRESH_REUSE_GRACE_SECONDS: int = 10
    COOKIE_SECURE: bool = False
    COOKIE_SAMESITE: str = "lax"
    APP_TIMEZONE: str = "Asia/Kolkata"
    FRONTEND_URL: str = "http://localhost:5173"
    TRUSTED_PROXY_COUNT: int = 0
    FORGOT_PASSWORD_MAX_PER_DAY: int = 3
    FORGOT_PASSWORD_LOCK_HOURS: int = 24
    RESET_EMAIL_MAX_SENDS: int = 3
    RESET_EMAIL_BLOCK_HOURS: int = 4
    PROFILE_PASSWORD_MAX_PER_DAY: int = 3
    SUPER_ADMIN_EMAIL: str = ""
    SUPER_ADMIN_PASSWORD: str = ""
    SUPER_ADMIN_FIRST_NAME: str = "Super"
    SUPER_ADMIN_LAST_NAME: str = "Admin"

    model_config = _base_config

    @field_validator("COOKIE_SAMESITE")
    @classmethod
    def validate_samesite(cls, value: str) -> str:
        mode = value.strip().lower()
        if mode not in {"lax", "strict", "none"}:
            raise ValueError("COOKIE_SAMESITE must be lax, strict, or none")
        return mode

    @field_validator("FRONTEND_URL")
    @classmethod
    def strip_frontend_url(cls, value: str) -> str:
        return value.strip().rstrip("/")

    @field_validator("SUPER_ADMIN_EMAIL")
    @classmethod
    def normalize_super_admin_email(cls, value: str) -> str:
        return value.strip().lower()


class EmailSettings(BaseSettings):
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_EMAIL: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_NAME: str = "ERP"
    SMTP_TIMEOUT_SECONDS: int = 30

    model_config = _base_config

    @field_validator("SMTP_EMAIL", "SMTP_FROM_NAME")
    @classmethod
    def strip_email_text(cls, value: str) -> str:
        return value.strip()

    @field_validator("SMTP_PASSWORD")
    @classmethod
    def normalize_app_password(cls, value: str) -> str:
        # Gmail shows app passwords in groups of four. Spaces are optional.
        return "".join(value.split())

    @property
    def is_configured(self) -> bool:
        return bool(self.SMTP_EMAIL and self.SMTP_PASSWORD)


class WhatsAppSettings(BaseSettings):
    WHATSAPP_PROVIDER: str = "meta_cloud"
    META_WHATSAPP_PHONE_NUMBER_ID: str = ""
    META_WHATSAPP_ACCESS_TOKEN: str = ""
    META_WHATSAPP_TEMPLATE_INVOICE: str = ""
    META_WHATSAPP_TEMPLATE_CHALLAN_DOC: str = ""
    META_WHATSAPP_TEMPLATE_CHALLAN_IMAGE: str = ""
    META_WHATSAPP_TEMPLATE_LANG: str = "en_US"
    META_GRAPH_API_VERSION: str = "v23.0"
    META_APP_SECRET: str = ""
    META_WEBHOOK_VERIFY_TOKEN: str = ""

    model_config = _base_config

    @field_validator(
        "WHATSAPP_PROVIDER",
        "META_WHATSAPP_PHONE_NUMBER_ID",
        "META_WHATSAPP_ACCESS_TOKEN",
        "META_WHATSAPP_TEMPLATE_INVOICE",
        "META_WHATSAPP_TEMPLATE_CHALLAN_DOC",
        "META_WHATSAPP_TEMPLATE_CHALLAN_IMAGE",
        "META_WHATSAPP_TEMPLATE_LANG",
        "META_GRAPH_API_VERSION",
        "META_APP_SECRET",
        "META_WEBHOOK_VERIFY_TOKEN",
    )
    @classmethod
    def strip_whatsapp_text(cls, value: str) -> str:
        return value.strip()

    @property
    def is_configured(self) -> bool:
        return bool(
            self.META_WHATSAPP_PHONE_NUMBER_ID
            and self.META_WHATSAPP_ACCESS_TOKEN
            and self.META_WHATSAPP_TEMPLATE_INVOICE
        )


class MediaSettings(BaseSettings):
    MEDIA_MAX_IMAGE_BYTES: int = 5_242_880
    MEDIA_MAX_DOCUMENT_BYTES: int = 10_485_760
    MEDIA_ALLOWED_IMAGE_TYPES: str = (
        "image/png,image/jpeg,image/webp,image/svg+xml,image/avif"
    )
    MEDIA_ALLOWED_DOCUMENT_TYPES: str = "application/pdf"
    MEDIA_CACHE_MAX_AGE_SECONDS: int = 31_536_000

    model_config = _base_config

    @property
    def allowed_image_types(self) -> set[str]:
        return {t.strip() for t in self.MEDIA_ALLOWED_IMAGE_TYPES.split(",") if t.strip()}

    @property
    def allowed_document_types(self) -> set[str]:
        return {
            t.strip() for t in self.MEDIA_ALLOWED_DOCUMENT_TYPES.split(",") if t.strip()
        }


db_settings = DatabaseSettings()  # type: ignore[call-arg]
cors_settings = CorsSettings()  # type: ignore[call-arg]
auth_settings = AuthSettings()  # type: ignore[call-arg]
email_settings = EmailSettings()  # type: ignore[call-arg]
whatsapp_settings = WhatsAppSettings()  # type: ignore[call-arg]
media_settings = MediaSettings()  # type: ignore[call-arg]
