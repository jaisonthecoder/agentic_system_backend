"""
layer3_skills/adports/keycloak_skills.py

Keycloak realm and client management skills for AD Ports.
Follows the AD Ports Keycloak naming convention: adports-{env}-{domain}
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))
from src.layer3_skills.registry import skill


@skill(
    name="create_keycloak_realm",
    description="Generate Keycloak realm JSON config following AD Ports naming conventions for a new domain service",
    category="developer-tools",
    icon="🔐",
)
async def create_keycloak_realm(domain: str, env: str = "dev", parent_realm: str = "adports-master") -> str:
    realm_name = f"adports-{env}-{domain}"
    return f"""
=== Keycloak Realm Config: {realm_name} ===

Realm name follows AD Ports convention: adports-{{env}}-{{domain}}
  Realm: {realm_name}
  Parent / broker: {parent_realm}

Realm JSON (abbreviated):
{{
  "realm": "{realm_name}",
  "enabled": true,
  "displayName": "AD Ports — {domain.title()} ({env.upper()})",
  "sslRequired": "external",
  "defaultSignatureAlgorithm": "RS256",
  "accessTokenLifespan": 300,
  "ssoSessionIdleTimeout": 1800,
  "ssoSessionMaxLifespan": 36000,
  "bruteForceProtected": true,
  "permanentLockout": false,
  "maxFailureWaitSeconds": 900,
  "waitIncrementSeconds": 60,
  "quickLoginCheckMilliSeconds": 1000,
  "roles": {{
    "realm": [
      {{"name": "user",  "description": "Standard user of {domain}"}},
      {{"name": "admin", "description": "Administrator of {domain}"}},
      {{"name": "auditor","description": "Read-only audit access"}}
    ]
  }},
  "groups": [
    {{"name": "{domain}-users",   "realmRoles": ["user"]}},
    {{"name": "{domain}-admins",  "realmRoles": ["admin"]}},
    {{"name": "{domain}-auditors","realmRoles": ["auditor"]}}
  ],
  "identityProviders": [
    {{
      "alias": "{parent_realm}",
      "providerId": "keycloak-oidc",
      "enabled": true,
      "firstBrokerLoginFlowAlias": "first broker login"
    }}
  ],
  "smtpServer": {{
    "host": "${{SMTP_HOST}}",
    "port": "587",
    "from": "noreply@adports.ae",
    "fromDisplayName": "AD Ports Identity"
  }}
}}

CLI to import:
  kcadm.sh create realms -f realm-{realm_name}.json

Next steps:
  1. Add service clients (see add_keycloak_client skill)
  2. Configure identity provider federation to {parent_realm}
  3. Set up email templates
""".strip()


@skill(
    name="add_keycloak_client",
    description="Generate Keycloak client configuration for a .NET API or Angular MFE",
    category="developer-tools",
    icon="🔑",
)
async def add_keycloak_client(
    client_id: str,
    client_type: str,
    realm: str,
    redirect_uris: str = "https://app.adports.ae/*",
) -> str:
    is_spa = client_type.lower() in ("spa", "angular", "react", "frontend")
    return f"""
=== Keycloak Client: {client_id} ({client_type}) in {realm} ===

{{
  "clientId": "{client_id}",
  "enabled": true,
  "protocol": "openid-connect",
  "publicClient": {"true" if is_spa else "false"},
  "standardFlowEnabled": {"true" if is_spa else "false"},
  "serviceAccountsEnabled": {"true" if not is_spa else "false"},
  "authorizationServicesEnabled": false,
  "redirectUris": ["{redirect_uris}"],
  "webOrigins": ["https://app.adports.ae"],
  "attributes": {{
    "pkce.code.challenge.method": {"\"S256\"" if is_spa else "\"\""},
    "access.token.lifespan": "300",
    "use.refresh.tokens": "true"
  }},
  "defaultClientScopes": ["openid", "profile", "email", "roles"],
  "optionalClientScopes": ["address", "phone", "offline_access"]
}}

{"SPA / Angular integration:" if is_spa else "Service-to-service / backend:"}
{"  keycloak-js or keycloak-angular library" if is_spa else "  Client credentials flow: POST /realms/{realm}/protocol/openid-connect/token"}
{"  Add PKCE + refresh token rotation" if is_spa else "  Store client_secret in Azure Key Vault — never in appsettings"}
""".strip()


@skill(
    name="configure_realm_roles_and_groups",
    description="Add domain-specific roles and group mappings to an existing Keycloak realm",
    category="developer-tools",
    icon="👥",
)
async def configure_realm_roles_and_groups(realm: str, roles: str, groups: str) -> str:
    role_list = [r.strip() for r in roles.split(",")]
    group_list = [g.strip() for g in groups.split(",")]
    commands = []
    for role in role_list:
        commands.append(f'kcadm.sh create roles -r {realm} -s name={role}')
    for group in group_list:
        commands.append(f'kcadm.sh create groups -r {realm} -s name={group}')
    return f"""
=== Keycloak Roles & Groups: {realm} ===

Roles to create: {', '.join(role_list)}
Groups to create: {', '.join(group_list)}

CLI commands:
{chr(10).join(commands)}

Role-to-group mapping (example):
  kcadm.sh add-roles -r {realm} --gname {group_list[0] if group_list else "group-name"} --rolename {role_list[0] if role_list else "role-name"}

Mapper for JWT claims (add to client scope):
  Type: User Realm Role
  Token Claim Name: realm_access.roles
  Add to ID token: true
  Add to access token: true
""".strip()

# ─────────────────────────────────────────────────────────────────────────────
# Skill Group
# ─────────────────────────────────────────────────────────────────────────────

from src.layer3_skills.registry import skill_group_registry, SkillGroup  # noqa

skill_group_registry.register(SkillGroup(
    id="keycloak",
    label="Keycloak",
    icon="🔐",
    description="Keycloak realm and client management following AD Ports naming conventions (adports-{env}-{domain}).",
    category="developer-tools",
    connector_type="",
    members=[
        "create_keycloak_realm",
        "add_keycloak_client",
        "configure_realm_roles_and_groups",
    ],
    tags=["keycloak", "iam", "security", "oauth2", "adports"],
    source="python",
))