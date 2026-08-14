"""
Module 6 — Agent Coordinator (pipeline orchestrator).

Runs the full pipeline end-to-end:

  1. DB connection       — open pyodbc connection, verify it works
  2. Schema Ingester     — discover and cache the live source schema
  3. Schema Graph + ERD  — build the FK graph
  4. Doc Ingester        — load consultant docs from docs/ folder
  5. Enricher            — RAG enrichment for each source column
  6. Object Generator    — LLM → view + procedure + registry JSON
  7. Validator           — five-stage validation (including live NOEXEC)
  8. Registry Validator  — registry/SQL alignment cross-check
  9. Persist artefacts   — write everything to output/
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import pyodbc

from ..config import settings
from ..storage import run_store
from ..utils import call_counter
from ..utils.logger import get_logger, get_run_logger
from .doc_ingester import DocIngester
from .enricher import Enricher
from .erd_builder import ERDBuilder
from .generator import GenerationResult, ObjectGenerator
from .registry_validator import RegistryReport, validate_registry
from .schema_graph import SchemaGraph
from .schema_ingester import SchemaIngester
from .validator import ValidationReport, Validator


log = get_logger("coordinator")
audit = get_logger("audit")
sql = get_logger("sql")


@dataclass
class PipelineRunResult:
    run_id: str
    module: str
    status: str           # "success" | "failure" | "partial"
    started_at: str
    finished_at: str
    duration_seconds: float
    object_name: str = ""
    procedure_name: str = ""
    artefact_paths: Dict[str, str] = field(default_factory=dict)
    validation: Optional[Dict] = None
    registry_report: Optional[Dict] = None
    error: Optional[str] = None
    steps_completed: List[str] = field(default_factory=list)


class Coordinator:

    def __init__(
        self,
        *,
        ingester: Optional[SchemaIngester] = None,
        enricher: Optional[Enricher] = None,
        generator: Optional[ObjectGenerator] = None,
        validator: Optional[Validator] = None,
        db_connection=None,
        log_callback=None,
    ) -> None:
        self._ingester_arg = ingester
        # Ingester is created lazily so shared_connection can be injected after __init__
        self.enricher = enricher or Enricher(DocIngester())
        self.generator = generator
        self.validator = validator
        self._db_connection = db_connection
        self._log_cb = log_callback

    # ------------------------------------------------------------------

    def _log(self, msg: str) -> None:
        log.info(msg)
        if self._log_cb:
            try:
                self._log_cb(msg)
            except Exception:
                pass


    def _push_step(self, run_id: str, steps: list) -> None:
        """Write steps_completed to run store immediately so frontend updates in real time."""
        try:
            run_store.update(run_id, steps_completed=list(steps))
        except Exception:
            pass

    def _begin_step(self, run_id: str, key: str, label: str, run_log=None) -> None:
        """Mark a step as currently running, for the UI progress indicator."""
        try:
            run_store.update(run_id, current_step=key)
        except Exception:
            pass
        audit.info("STEP_START | run_id=%s | step=%s", run_id, key)
        if run_log:
            run_log.info(label)
        self._log(label)

    def _end_step(self, run_id: str, key: str, steps: list, *, detail: str = "") -> None:
        """Record a completed step in the run store and the audit trail."""
        steps.append(key)
        self._push_step(run_id, steps)
        audit.info(
            "STEP_END | run_id=%s | step=%s%s",
            run_id, key, f" | {detail}" if detail else "",
        )

    def _clear_step(self, run_id: str) -> None:
        try:
            run_store.update(run_id, current_step=None)
        except Exception:
            pass

    def run(self, module: str, *, refresh_schema: bool = False, requirement: str = "", run_id: str = "") -> PipelineRunResult:
        run_id = run_id or uuid.uuid4().hex[:12]
        run_log = get_run_logger(run_id)
        call_counter.reset(run_id)
        started = datetime.now(timezone.utc)
        result = PipelineRunResult(
            run_id=run_id,
            module=module.upper(),
            status="failure",
            started_at=started.isoformat(),
            finished_at=started.isoformat(),
            duration_seconds=0.0,
        )

        # Log pipeline run start to audit log
        audit.info(f"PIPELINE_START | run_id={run_id} | module={module.upper()} | "
                   f"timestamp={started.isoformat()}")

        t0 = time.monotonic()
        conn: Optional[pyodbc.Connection] = None

        try:
            # ---- 0. Preflight: Ollama server + model availability ----
            # Runs before any DB or schema work so a missing model fails in
            # seconds rather than ~90s into the run (run_fddcbedc1cb2.log).
            self._begin_step(run_id, "llm_preflight",
                             "Step 0/7: Checking Ollama server and model...", run_log)
            try:
                from .llm_provider import verify_ollama_model_availability
                verify_ollama_model_availability()
            except Exception as llm_err:
                run_log.error("LLM preflight failed: %s", llm_err)
                self._log(f"LLM preflight failed: {llm_err}")
                audit.info("PIPELINE_ABORT | run_id=%s | reason=llm_preflight | detail=%s",
                           run_id, str(llm_err).replace("\n", " ")[:300])
                result.error = str(llm_err)
                result.finished_at = datetime.now(timezone.utc).isoformat()
                result.duration_seconds = round(time.monotonic() - t0, 3)
                self._clear_step(run_id)
                return result
            self._end_step(run_id, "llm_preflight", result.steps_completed)

            # ---- 1. Database connection ----
            self._begin_step(run_id, "db_connect",
                             "Step 1/7: Connecting to D365 database...", run_log)
            # Reuse shared connection from startup — no new connect() delay
            if self._db_connection is not None:
                conn = self._db_connection
                # Quick liveness check
                try:
                    conn.cursor().execute("SELECT 1")
                except Exception:
                    # Reconnect if stale
                    from ..db import get_connection
                    conn = get_connection()
                    self._db_connection = conn
            else:
                import pyodbc as _pyodbc
                conn = _pyodbc.connect(settings.odbc_connection_string, autocommit=True, timeout=10)
            self._end_step(run_id, "db_connect", result.steps_completed,
                           detail=f"server={settings.db_server} db={settings.db_database}")

            # ---- 2. Schema ingest ----
            self._begin_step(run_id, "schema_ingest",
                             "Step 2/7: Ingesting schema from live DB...", run_log)
            run_log.info("Schema ingest: module=%s refresh=%s", module, refresh_schema)
            # Create ingester with shared connection to avoid new DB open
            if self._ingester_arg is not None:
                ingester = self._ingester_arg
            else:
                from .schema_ingester import SchemaIngester as _SI
                ingester = _SI(shared_connection=conn)
            schema = ingester.ingest(module, refresh=refresh_schema)
            self._end_step(run_id, "schema_ingest", result.steps_completed,
                           detail=f"tables={len(schema.get('tables', {}))}")

            # ---- 3. Graph + ERD ----
            self._begin_step(run_id, "schema_graph",
                             "Step 3/7: Building schema graph and ERD...", run_log)
            graph = SchemaGraph(schema)
            erd_path = ERDBuilder(graph).save(module)
            result.artefact_paths["erd_json"] = str(erd_path)
            self._end_step(run_id, "schema_graph", result.steps_completed)

            # ---- 4. Enrichment ----
            self._begin_step(run_id, "enrichment",
                             "Step 4/7: RAG enrichment via LLM...", run_log)
            enrichment = self.enricher.enrich_module(
                schema, module, run_log=run_log, run_id=run_id,
            )
            enrichment_path = settings.output_path / f"enrichment_{module.lower()}_{run_id}.json"
            enrichment_path.write_text(self.enricher.to_json(enrichment), encoding="utf-8")
            result.artefact_paths["enrichment_json"] = str(enrichment_path)
            # Outcome logging: how many columns actually got an SLT mapping vs total.
            # Registry coverage is the primary evaluation metric, so a zero result is
            # called out loudly instead of passing silently.
            _cols = enrichment.columns
            _mapped = sum(1 for c in _cols if getattr(c, "mapping", None))
            _pct = 100 * _mapped // max(1, len(_cols))
            _msg = (f"Step 4 done: {len(_cols)} columns enriched, {_mapped} with an "
                    f"SLT/SAP mapping ({_pct}%).")
            run_log.info(_msg); self._log(_msg)
            if _mapped == 0:
                _w = "Step 4 WARNING: no SLT mappings produced — check retrieval/model output."
                run_log.warning(_w); self._log(_w)
            self._end_step(run_id, "enrichment", result.steps_completed,
                           detail=f"columns={len(_cols)} mapped={_mapped} pct={_pct}")

            # ---- 5. Generation ----
            self._begin_step(run_id, "generation",
                             "Step 5/7: Generating SQL with LLM...", run_log)
            if self.generator is None:
                self.generator = ObjectGenerator()
            gen: GenerationResult = self.generator.generate(
                module=module, schema=schema, graph=graph, enrichment=enrichment,
                requirement=requirement, run_log=run_log, run_id=run_id,
            )
            result.object_name = gen.object_name
            result.procedure_name = gen.procedure_name

            view_path = settings.output_path / f"{gen.object_name}_{run_id}.sql"
            proc_path = settings.output_path / f"{gen.procedure_name}_{run_id}.sql"
            registry_path = settings.output_path / f"registry_{gen.object_name}_{run_id}.json"

            view_path.write_text(gen.view_sql, encoding="utf-8")
            proc_path.write_text(gen.procedure_sql, encoding="utf-8")
            gen.registry["generated_at_utc"] = datetime.now(timezone.utc).isoformat()
            registry_path.write_text(json.dumps(gen.registry, indent=2), encoding="utf-8")

            result.artefact_paths.update({
                "view_sql": str(view_path),
                "procedure_sql": str(proc_path),
                "registry_json": str(registry_path),
            })
            # Outcome logging: sizes of generated artefacts so empty/short output is visible.
            _vlen = len(gen.view_sql or "")
            _plen = len(gen.procedure_sql or "")
            # NOTE: the registry key is "mappings" — the previous "column_mappings"
            # lookup silently reported 0 on every run.
            _regn = len(gen.registry.get("mappings", [])) if isinstance(gen.registry, dict) else 0
            _msg = (f"Step 5 done: view={_vlen} chars, procedure={_plen} chars, "
                    f"registry={_regn} column mappings.")
            run_log.info(_msg); self._log(_msg)
            if _vlen < 200:
                _w = "Step 5 WARNING: generated view is very short — model may have failed to produce SQL."
                run_log.warning(_w); self._log(_w)
            self._end_step(run_id, "generation", result.steps_completed,
                           detail=f"view={gen.object_name} proc={gen.procedure_name} "
                                  f"view_chars={_vlen} mappings={_regn}")

            # ---- 6. Validation ----
            self._begin_step(run_id, "validation",
                             "Step 6/7: Validating SQL (NOEXEC + lint)...", run_log)
            if self.validator is None:
                self.validator = Validator(connection=conn)
            else:
                self.validator.connection = conn

            # The required name is the one resolved from the prompt during
            # generation — the validator never looks a name up itself.
            val_report: ValidationReport = self.validator.validate(
                gen.view_sql, module=module, object_name=gen.object_name,
                required_view_name=gen.object_name,
            )
            val_path = settings.output_path / f"validation_{gen.object_name}_{run_id}.json"
            val_path.write_text(json.dumps(val_report.to_dict(), indent=2), encoding="utf-8")
            result.artefact_paths["validation_json"] = str(val_path)
            result.validation = val_report.to_dict()
            # Outcome logging: surface pass/fail, coverage, and error findings.
            _v = val_report.to_dict()
            _msg = (f"Step 6 done: validation passed={_v.get('passed')}, "
                    f"coverage={_v.get('coverage_percent')}%.")
            run_log.info(_msg); self._log(_msg)
            # NOTE: the key is "findings" — the previous "errors" lookup never
            # matched, so validation errors were silently never surfaced.
            for _f in [f for f in (_v.get("findings") or [])
                       if f.get("severity") == "error"][:5]:
                _w = (f"Step 6 validation error [{_f.get('stage')}/{_f.get('code')}]: "
                      f"{_f.get('message')}")
                run_log.warning(_w); self._log(_w)
            self._end_step(run_id, "validation", result.steps_completed,
                           detail=f"passed={_v.get('passed')} "
                                  f"coverage={_v.get('coverage_percent')}")

            # ---- 7. Registry alignment ----
            self._begin_step(run_id, "registry_alignment",
                             "Step 7/7: Registry alignment check...", run_log)
            reg_report: RegistryReport = validate_registry(gen.view_sql, gen.registry)
            result.registry_report = {
                "aligned": reg_report.aligned,
                "aliases_in_registry": reg_report.aliases_in_registry,
                "aliases_in_sql": reg_report.aliases_in_sql,
                "missing_from_sql": reg_report.missing_from_sql,
                "missing_from_registry": reg_report.missing_from_registry,
                "notes": reg_report.notes,
            }
            # Outcome logging: registry vs SQL alignment result.
            _msg = (f"Step 7 done: registry aligned={reg_report.aligned}, "
                    f"{reg_report.aliases_in_registry} registry aliases, "
                    f"{reg_report.aliases_in_sql} SQL aliases.")
            run_log.info(_msg); self._log(_msg)
            if reg_report.missing_from_sql:
                _w = (f"Step 7 WARNING: {len(reg_report.missing_from_sql)} registry "
                      f"aliases missing from SQL.")
                run_log.warning(_w); self._log(_w)
            for _n in (reg_report.notes or []):
                run_log.info("Step 7 note: %s", _n)
                self._log(f"Step 7 note: {_n}")
            self._end_step(run_id, "registry_alignment", result.steps_completed,
                           detail=f"aligned={reg_report.aligned} "
                                  f"registry_aliases={reg_report.aliases_in_registry} "
                                  f"sql_aliases={reg_report.aliases_in_sql}")

            result.status = "success" if (val_report.passed and reg_report.aligned) else "partial"

        except Exception as exc:    # noqa: BLE001
            run_log.exception("Pipeline failed: %s", exc)
            result.error = str(exc)
            result.status = "failure"

        finally:
            self._clear_step(run_id)
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass

        finished = datetime.now(timezone.utc)
        result.finished_at = finished.isoformat()
        result.duration_seconds = round(time.monotonic() - t0, 3)

        summary_path = settings.output_path / f"run_{run_id}.json"
        summary_path.write_text(
            json.dumps({
                "run_id": result.run_id,
                "module": result.module,
                "status": result.status,
                "started_at": result.started_at,
                "finished_at": result.finished_at,
                "duration_seconds": result.duration_seconds,
                "object_name": result.object_name,
                "procedure_name": result.procedure_name,
                "artefact_paths": result.artefact_paths,
                "validation": result.validation,
                "registry_report": result.registry_report,
                "error": result.error,
                "steps_completed": result.steps_completed,
            }, indent=2),
            encoding="utf-8",
        )
        result.artefact_paths["run_summary"] = str(summary_path)
        run_log.info("Run finished: status=%s, duration=%.2fs", result.status, result.duration_seconds)

        # Log pipeline run completion to audit log
        audit.info(f"PIPELINE_END | run_id={run_id} | module={result.module} | "
                   f"status={result.status} | duration_seconds={result.duration_seconds} | "
                   f"timestamp={finished.isoformat()}")

        return result