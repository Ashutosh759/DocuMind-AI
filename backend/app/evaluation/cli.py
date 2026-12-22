import argparse
import csv
import json
import sys
from pathlib import Path
from uuid import UUID

from app.core.config import get_settings
from app.db.database import create_database_engine, create_session_factory
from app.db.repositories.evaluations import EvaluationRepository
from app.evaluation.service import EvaluationService
from app.core.workspace import LocalWorkspaceResolver
from app.core.enums import EvaluationStatus


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run or export DocuMind evaluations")
    commands = parser.add_subparsers(dest="command", required=True)
    run_parser = commands.add_parser("run", help="Run the bundled synthetic dataset")
    run_parser.add_argument("--name", default="Synthetic evaluation")
    export_parser = commands.add_parser("export", help="Export a completed evaluation")
    export_parser.add_argument("run_id", type=UUID)
    export_parser.add_argument("--format", choices=("json", "csv"), default="json")
    export_parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)

    settings = get_settings()
    engine = create_database_engine(settings)
    factory = create_session_factory(engine)
    try:
        with factory() as session:
            scope = LocalWorkspaceResolver().resolve(session)
            session.rollback()
            if args.command == "run":
                with session.begin():
                    run = EvaluationRepository(session, scope).create_run(
                        name=args.name.strip(),
                        configuration={"dataset_version": "synthetic-v1"},
                        status=EvaluationStatus.PENDING,
                    )
                    run_id = run.id
                result = EvaluationService(session, settings=settings).run(run_id)
                print(json.dumps({"run_id": str(run_id), **result}, indent=2))
                return 0

            run, rows = EvaluationService(session, settings=settings).export(args.run_id)
            if args.format == "json":
                content = json.dumps({"run": run, "results": rows}, indent=2)
            else:
                from io import StringIO

                output = StringIO(newline="")
                if rows:
                    writer = csv.DictWriter(output, fieldnames=list(rows[0]))
                    writer.writeheader()
                    writer.writerows(rows)
                content = output.getvalue()
            if args.output:
                args.output.write_text(content, encoding="utf-8")
            else:
                sys.stdout.write(content)
                if content and not content.endswith("\n"):
                    sys.stdout.write("\n")
            return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
