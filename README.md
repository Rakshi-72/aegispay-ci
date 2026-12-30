# aegispay-ci
Shared CI/CD for the AegisPay services.

| Path | Purpose |
|---|---|
| `.github/workflows/service.yml` | security, tests, Sonar, image, deploy PR |
| `.github/workflows/pr-checks.yml` | PR title/description and YAML checks |
| `actions/` | Java setup, coverage report, Sonar gate |

Callers pin `@v1`. Release a change with `git tag -f v1 && git push -f origin v1`.

Each service needs the `SONAR_TOKEN` and `DEPLOY_TOKEN` secrets. `aegispay-deploy` needs **Allow auto-merge** enabled.
