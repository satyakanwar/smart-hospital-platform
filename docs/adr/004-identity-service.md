# ADR 004: Own identity service with RS256 tokens

**Status:** accepted

**Context.** The platform must run offline, in CI and in Azure, with the same token checks everywhere.

**Decision.** The Identity Service signs RS256 JWTs with a key from Key Vault and publishes JWKS and OpenID
discovery. Services and API Management validate signature, issuer, audience and expiry. Roles and patient or
staff ids are claims.

**Consequences.** Moving to Microsoft Entra ID (staff) and Entra External ID (patients) later means changing the
issuer and JWKS URL and mapping app roles to the same role names; service code does not change.
