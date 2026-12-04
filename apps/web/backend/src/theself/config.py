import hashlib
import hmac
from urllib.parse import urlparse

from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_JWT_SECRET = "dev-jwt-secret-change-in-production"
DEV_SPACE_MASTER_KEY = "dev-space-master-key-change-in-production"
MIN_SECRET_LENGTH = 32


class Settings(BaseSettings):
    # Control database: users, spaces, memberships. The account needs rights on this database only.
    control_database_url: str = "mysql+pymysql://theself:theself123@localhost:20002/theselfcontrol"
    # Server-level account that creates space databases and MySQL users and grants
    # them rights. Used only for provisioning, migrations and the scheduler.
    admin_database_url: str = "mysql+pymysql://root:rootpassword@localhost:20002/"
    # Host part of the MySQL accounts created for users ('localhost' when the
    # backend and MySQL share a machine, '%' for a database in a container).
    db_user_host: str = "%"
    # Secret the per-user MySQL passwords are derived from.
    space_master_key: str = DEV_SPACE_MASTER_KEY
    # The single database of the time before spaces. On first start it becomes
    # the personal space of its user.
    legacy_database: str = "theself"

    # Auth settings
    google_client_id: str = ""
    google_client_secret: str = ""
    jwt_secret: str = DEV_JWT_SECRET
    # Emails allowed to sign up, comma-separated (ALLOWED_EMAIL in .env). People
    # invited to an organization can sign up as well. Empty: invitations only.
    allowed_email: str = ""
    cookie_domain: str = "localhost"
    frontend_url: str = "http://localhost:20000"
    # Public address of this API. The MCP server tells its clients where it lives with it.
    api_url: str = "http://localhost:20001"
    # Host headers the MCP endpoint accepts, comma-separated ("name:*" is any port). A request
    # through a reverse proxy carries the public name; anything not listed is refused (421).
    # Empty (the default): the host of API_URL and this machine (`mcp_hosts`).
    mcp_allowed_hosts: str = ""
    # Hosts whose OAuth clients may ask for access by naming their metadata document
    # (`https://<host>/...` as the client id), comma-separated. Nobody else can be a client,
    # except the ones entered by hand (`python -m theself.oauth`).
    oauth_client_hosts: str = "chatgpt.com"
    # The time zone of the calendar days ("today", "overdue") of a user who has not chosen
    # one yet. The web app sets the browser's on the first sign-in.
    default_timezone: str = "UTC"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def is_local(self) -> bool:
        return self.cookie_domain == "localhost"

    @property
    def allowed_emails(self) -> set[str]:
        return {email.strip().lower() for email in self.allowed_email.split(",") if email.strip()}

    @property
    def oauth_hosts(self) -> set[str]:
        return {host.strip().lower() for host in self.oauth_client_hosts.split(",") if host.strip()}

    @property
    def mcp_hosts(self) -> list[str]:
        """Host headers the MCP endpoint accepts ("name:*" is any port).

        MCP_ALLOWED_HOSTS when it is set; otherwise the host of API_URL (the name a
        request through the proxy carries) and this machine, under any port.
        """
        if self.mcp_allowed_hosts.strip():
            return [host.strip() for host in self.mcp_allowed_hosts.split(",") if host.strip()]
        names = [urlparse(self.api_url).hostname or "localhost", "localhost", "127.0.0.1"]
        hosts: list[str] = []
        for name in dict.fromkeys(names):
            hosts += [name, f"{name}:*"]
        return hosts

    @property
    def mcp_url(self) -> str:
        """The address of the MCP server: the resource OAuth tokens are issued for."""
        return f"{self.api_url}/mcp"

    @property
    def session_secret(self) -> str:
        """Key for the OAuth session cookie, derived so it differs from the JWT signing key."""
        return hmac.new(self.jwt_secret.encode(), b"oauth-session-cookie", hashlib.sha256).hexdigest()

    def check(self) -> None:
        """Fail fast on a configuration that would let anyone forge a login token or guess a database password."""
        if self.is_local:
            return
        for name, value, dev_value in (
            ("JWT_SECRET", self.jwt_secret, DEV_JWT_SECRET),
            ("SPACE_MASTER_KEY", self.space_master_key, DEV_SPACE_MASTER_KEY),
        ):
            # An empty value (`JWT_SECRET=` in the env file) is as forgeable as the development one
            if value == dev_value or len(value.strip()) < MIN_SECRET_LENGTH:
                raise RuntimeError(
                    f"{name} is not set, is the development value or is shorter than {MIN_SECRET_LENGTH} "
                    f"characters: refusing to start while COOKIE_DOMAIN is {self.cookie_domain!r}."
                )


settings = Settings()
settings.check()
