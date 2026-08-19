# Infrastructure

Infrastructure definitions are separated from application source code.

- `docker/` is reserved for local container assets introduced by T005.
- `terraform/` is reserved for reviewed AWS infrastructure modules when cloud
  provisioning is activated.

Do not commit generated state, plans containing sensitive values, credentials,
or production data.
