# Validation report

Validation date: 2026-06-29

## Completed checks

- 9 automated tests passed, including login, CSRF protection, security headers, quiz flow, and server-side exam timeout.
- Ruff static analysis passed.
- Bandit security analysis passed. The reported `nosec B608` notices are annotations on reviewed dynamic SQL fragments whose variable portions are generated internally, not from user input.
- Installed Python dependency consistency check passed with `pip check`.
- Both JSONL question banks passed schema and content validation.
- JSON and Compose YAML files parsed successfully.
- All deployment shell scripts passed `bash -n` syntax validation.
- A real local Uvicorn smoke test returned a healthy `/healthz` response and the expected application security headers.
- The complete 693-page source PDF was parsed into 608 normalized question records.

## Content result

- 28 original current questions: `curated`.
- 189 source questions: `candidate` and usable with an explicit unverified-source warning.
- 406 source questions: `needs_review` and excluded from normal quizzes.
- 13 source questions: `legacy` and excluded from normal quizzes.
- 296 source questions depend on an exhibit, table, screenshot, hotspot, or drag-and-drop visual and remain quarantined by default.

## Checks delegated to Jenkins

The isolated build environment used for this delivery does not provide Docker Engine and does not allow the online vulnerability database queries required by `pip-audit`. Therefore, the final OCI image build, Compose runtime test, online dependency audit, Trivy repository scan, Trivy image scan, and SBOM generation must be executed by the supplied Jenkins pipeline before production deployment. The pipeline fails closed on those checks.

## Deployment status

The code has not been deployed to `az.thefountainlaw.com`. VPS provisioning, DNS validation, registry authentication, and the first Jenkins deployment remain operator actions.
