# ADR 007: Bicep for infrastructure as code

**Status:** accepted

**Decision.** Bicep modules per resource type, one `main.bicep` with a `deployApps` switch so the first run can
create the foundation before images exist. Parameters come from a `.bicepparam` file and environment variables;
secret values are never parameters except the PostgreSQL admin password, which comes from a GitHub secret.

**Consequences.** No Terraform state to manage; `what-if` runs on every infrastructure pull request.
