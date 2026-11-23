"""Local CLI. Every numerical command rechecks original/snapshot hashes."""
import argparse
import json
from pathlib import Path
import sys
from zipfile import BadZipFile
from xml.etree.ElementTree import ParseError

from . import candidates, flows, history, production, review, reporting
from .workbooks import DEFAULT_STATE, ingest, opened


def parser():
    p = argparse.ArgumentParser(description='Read-only Norwegian gas review; no workbook or Shooju write operations')
    p.add_argument('--state', type=Path, default=DEFAULT_STATE, help='Local directory inside repository outputs/')
    sub = p.add_subparsers(dest='command', required=True)
    g = sub.add_parser('ingest')
    g.add_argument('--production', type=Path, default=reporting.DEFAULT_PRODUCTION)
    g.add_argument('--flows', type=Path, default=reporting.DEFAULT_FLOWS)
    g.add_argument('--force-refresh', action='store_true')
    for name in ('validate', 'analyse', 'simulate', 'export'):
        g = sub.add_parser(name)
        g.add_argument('--month', help='YYYY-MM; defaults to validated workbook reporting metadata')
        g.add_argument('--registration')
        if name == 'export':
            g.add_argument('--diagnostics', action='store_true', help='Optional full local evidence export; default is compact decision evidence')
        if name != 'validate':
            g.add_argument('--as-of', help='YYYY-MM-DD; daily observations after this date are excluded')
            g.add_argument('--live', action='store_true', help='Read-only maintenance, history, publication and price evidence')
            g.add_argument('--force-refresh', action='store_true')
            g.add_argument('--forecast-inputs', type=json.loads, help='Conditional net remaining-day production assumptions and supported incremental losses (JSON)')
        if name == 'simulate':
            g.add_argument('--controls', type=json.loads, default={}, help='Absolute scenario values, e.g. {"AA":-2}')
            for name in flows.CONTROLS:
                g.add_argument('--' + name.lower(), type=float, help=f'Absolute {name} scenario control, mcm/d')
            g.add_argument('--production-total', type=float)
            g.add_argument('--field', help='Production driver column, e.g. L; requires --manual-component')
            g.add_argument('--manual-component', type=float)
            g.add_argument('--maintenance-offset', type=float, help='Absolute manual maintenance offset for --field (net field column, e.g. BI)')
            g.add_argument('--production-changes', type=json.loads,
                           help='List of exact production driver cells and absolute manual components: [{"cell":"Production mcm_d!BJ465","after":-4.4}]')
    g = sub.add_parser('decision')
    g.add_argument('proposal_id')
    g.add_argument('--status', required=True, choices=[x for x in history.STATUSES if x not in ('proposed', 'verified', 'invalidated')])
    g.add_argument('--reason', required=True)
    g = sub.add_parser('verify')
    g.add_argument('proposal_id')
    g.add_argument('--registration')
    g.add_argument('--record', action='store_true')
    g.add_argument('--reason', default='Compared manually refreshed workbook against saved scenario')
    g = sub.add_parser('import')
    g.add_argument('file', type=Path)
    g.add_argument('--run-id', required=True)
    sub.add_parser('history')
    g=sub.add_parser('compare-fields',help='Offline all-component old/new comparison, without saving or changing historical reviews')
    g.add_argument('--output',type=Path,required=True)
    g.add_argument('--registration')
    g.add_argument('--replay',action='store_true',help='Explicit saved-snapshot replay; current files may differ')
    g=sub.add_parser('recommend-fields',help='All-field suitability ranking and exact reconciliation of recommended changes')
    g.add_argument('--output',type=Path,required=True)
    g.add_argument('--registration')
    g.add_argument('--month')
    g.add_argument('--as-of')
    g.add_argument('--refresh-maintenance',action='store_true',help='Bounded read-only field maintenance refresh before offline calculation')
    g.add_argument('--replay',action='store_true',help='Use immutable saved review evidence for this registration, without refreshing or changing its cutoff')
    return p


def main(argv=None):
    p = parser()
    args = p.parse_args(argv)
    try:
        state = args.state
        if args.command=='recommend-fields':
            from .experiments.workbench import run
            result=run(args.output,state,args.registration,args.month,args.as_of,args.refresh_maintenance,args.replay)
        elif args.command=='compare-fields':
            from .experiments.compare_cases import run
            result=run(args.output,state,args.registration,args.replay)
        elif args.command == 'ingest':
            result = ingest(args.production, args.flows, state, args.force_refresh)
            result = {k: v for k, v in result.items() if k != 'sources'} | {
                'sources': {k: {a: v for a, v in s.items() if a != 'original_path'} for k, s in result['sources'].items()}}
        elif args.command == 'history':
            result = history.history(state)
        elif args.command == 'decision':
            history.decide(state, args.proposal_id, args.status, args.reason)
            result = {'proposal_id': args.proposal_id, 'status': args.status, 'workbook_or_publication_changed': False}
        elif args.command == 'import':
            result = {'new_proposals': history.import_feedback(state, args.run_id, json.loads(args.file.read_text(encoding='utf-8-sig'))),
                      'status': 'proposed; imported suggestions require local calculation and decision'}
        elif args.command == 'verify':
            result = review.verify(state, args.proposal_id, args.registration)
            if args.record and result['matches']:
                history.decide(state, args.proposal_id, 'verified', args.reason, result)
        elif args.command == 'validate':
            with opened(state, args.registration) as (_, books):
                result = review.validate(books, args.month or reporting.discover(books)['reporting_month'])
        else:
            bundle = review.analyse(state, args.month, args.as_of, args.registration,
                                    args.live, args.force_refresh, args.forecast_inputs)
            history.save_run(state, bundle)
            if args.command == 'simulate':
                if (args.manual_component is not None or args.maintenance_offset is not None) and not args.field:
                    raise ValueError('Manual components require --field')
                if not isinstance(args.controls, dict):
                    raise ValueError('--controls must be a JSON object')
                args.controls.update({c: getattr(args, c.lower()) for c in flows.CONTROLS if getattr(args, c.lower()) is not None})
                with opened(state, bundle['registration_id']) as (_, books):
                    if args.production_changes is not None:
                        if not isinstance(args.production_changes, list) or not args.production_changes or args.field or args.controls or args.production_total is not None:
                            raise ValueError('Production changes require a nonempty list and no other scenario controls')
                        result = candidates.simulate(books['production'], bundle['validation']['production_row'],
                            args.production_changes, bundle['production']['field_registry'], bundle['maintenance']['field_maintenance'])
                    elif args.field:
                        if (args.manual_component is None) == (args.maintenance_offset is None) or args.controls or args.production_total is not None:
                            raise ValueError('Field scenarios require exactly one of --manual-component / --maintenance-offset and no flows overrides')
                        if args.maintenance_offset is not None:
                            deduction = next((d for d in bundle['maintenance']['field_maintenance'] if d['column'] == args.field), None)
                            if deduction is None:
                                raise ValueError('No mapped maintenance deduction for this field')
                            result = candidates.simulate(books['production'], bundle['validation']['production_row'],
                                [{'cell': deduction['deduction_cell'], 'after': args.maintenance_offset}],
                                bundle['production']['field_registry'], bundle['maintenance']['field_maintenance'])
                        else:
                            result = production.simulate(books['production'], bundle['validation']['production_row'],
                                                         args.field, args.manual_component)
                    else:
                        result = flows.simulate(books['flows'], bundle['validation']['flows_row'],
                                                args.controls, args.production_total)
                        result.update(kind='flows')
                from . import review_methods
                result['field_method']=review_methods.identity(bundle)
                result.update(proposal_id=history.propose(state, bundle['run_id'], result), run_id=bundle['run_id'])
            elif args.command == 'export':
                result = {'run_id': bundle['run_id'], 'path': str(review.export(state, bundle, diagnostics=args.diagnostics))}
            else:
                result = bundle
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
        return 0
    except (OSError, ValueError, TypeError, KeyError, BadZipFile, ParseError) as exc:
        print(f'Review unavailable: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
