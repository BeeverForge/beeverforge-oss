# Harbourline — context

What the product is, and how it runs.

- `.beeverforge/product.yaml` — the product's repositories, and its preview
- `.beeverforge/preview.compose.yml` — web, the booking service and its database
- `deploy/` — staging and production, two compose projects of this machine:

      python3 deploy/deploy.py staging --repos <the checkouts, side by side> --state <folder>

  A deploy builds each repository at one commit (its `main` unless `--commit` names another) and
  records it in `<folder>/staging.json`; `GET /version` on the web answers what is running.
