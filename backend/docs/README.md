# Consultant Documents

Drop project-specific documents here and the RAG enricher will index them
alongside the public Microsoft Learn web search results.

**Supported formats:** `.pdf`, `.docx`, `.xlsx`, `.csv`, `.html`, `.json`,
`.yaml`, `.txt`, `.md`.

Everything in this folder is read every time a generation run starts. Keep
the folder under a few hundred MB or the enrichment step will slow down.

**Sensitive data:** never check real customer data into the repository.
This folder is `.gitignore`-listed by default — see `../.gitignore`.

## `table_aliases.yaml` (optional)

When the source database renames tables (e.g. `ISW_VENDTRANS_STAGING` or
`PRD_VENDTRANS_HIST`), drop a `table_aliases.yaml` here to teach the
fuzzy resolver:

```yaml
VENDTRANS: ISW_VENDTRANS_STAGING
CUSTTRANS: ISW_CUSTTRANS_STAGING
```

This overrides the fuzzy matcher's automatic scoring.
